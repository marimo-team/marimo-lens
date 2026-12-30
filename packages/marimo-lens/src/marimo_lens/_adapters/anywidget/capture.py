"""Single-slot browser output capture for agent consumers.

Each capture names one ready browser view before it starts: the only one, the
one a `view=` name picks, or the one a selection was made in. The command
addresses that view and the slot accepts only its reply, so another view that
renders the same cell neither captures nor answers. An agent's mark picks its
view by the same rules, and `pinned()` returns the view it then belongs to.

A capture expires at a deadline that the next poll or browser reply checks.
Nothing runs in the background, so the slot works where threads cannot start,
such as marimo's Pyodide runtime.

A page that reloads, crashes, or closes may take its goodbye with it, so a
ready view can be gone. The slot asks every view to announce itself when a view
appears beside others, as a reload does, and when it refuses an ambiguous
choice. A view that leaves the question or a capture unanswered yields to the
views that answer. While none answers, every ready view still counts, so a
question on its way costs no view its place. Any later message from a view, a
late reply or a new ready, restores it. A reply that reports a failure, such as
the page's own timeout, comes from a live view and keeps it.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from time import monotonic
from typing import Any, NoReturn, TypeAlias
from uuid import uuid4

from ..._core.errors import LensError, LensErrorCode, Rejection, lens_closed
from ..._core.record.resolved import document_shows
from ..._core.schema.model import dump_model
from ..._core.selection.images import validate_output_png
from .protocol.codec import (
    BrowserView,
    ProtocolError,
    capture_command,
    parse_capture_response,
    request_id_from,
)
from .protocol.messages import CaptureAnnounceEvent

CAPTURE_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True, slots=True)
class NamedView:
    """The open view whose `viewKey` or `documentId` is `name`."""

    name: str


@dataclass(frozen=True, slots=True)
class OriginView:
    """The view that shows the selection `label` on `target`.

    The browser document the target was made in, or reopened in, comes first,
    whatever page path its app shows now. Otherwise it is the one view whose
    document shows the target, as a reload of the page does. A host that
    remounts the Lens in the same document under other keys no longer shows
    the target there.
    """

    label: str
    target: Mapping[str, Any]


ViewChoice: TypeAlias = NamedView | OriginView | None
"""Which view captures. None picks the only ready view."""


@dataclass(slots=True)
class _Capture:
    request_id: str
    cell_id: str
    choice: ViewChoice
    view: BrowserView
    deadline: float
    image: bytes | None = None
    error_code: LensErrorCode | None = None
    error: str | None = None
    heard: bool = False
    """Whether `view` sent anything since this capture started."""


class OutputCaptureSlot:
    """Return one browser-rendered PNG across consecutive kernel calls."""

    __slots__ = (
        "_closed",
        "_lock",
        "_ready_views",
        "_record",
        "_require_cell",
        "_revision",
        "_send",
        "_unanswered",
    )

    def __init__(
        self,
        *,
        lock: threading.RLock,
        send: Callable[[dict[str, Any]], None],
        revision: Callable[[], int],
        require_cell: Callable[[str], None],
    ) -> None:
        self._lock = lock
        self._send = send
        self._revision = revision
        self._require_cell = require_cell
        self._record: _Capture | None = None
        self._ready_views: dict[str, BrowserView] = {}
        self._unanswered: set[str] = set()
        self._closed = False

    def image(self, cell_id: str, choice: ViewChoice = None) -> bytes:
        """Return captured bytes, or start the capture and raise `capture_pending`.

        A call with the pending capture's cell and view choice polls it, so
        the view is chosen once, when the capture starts.
        """

        with self._lock:
            self._require_open()
            revision = self._revision()
            record = self._record
            if record is not None:
                self._expire(record)
                if record.cell_id == cell_id and record.choice == choice:
                    return self._read(record)
                if _capture_pending(record):
                    self._raise_busy(record)
            self._release_record()
            self._require_cell(cell_id)
            view = self._choose(choice, revision=revision)

            request_id = str(uuid4())
            command = capture_command(
                request_id=request_id,
                cell_id=cell_id,
                view_id=view.view_id,
            )
            self._record = _Capture(
                request_id=request_id,
                cell_id=cell_id,
                choice=choice,
                view=view,
                deadline=monotonic() + CAPTURE_TIMEOUT_SECONDS,
            )
            try:
                self._send(command)
            except Exception:  # noqa: BLE001 - transport callbacks are untrusted
                self._release_record()
                raise LensError(
                    "capture_failed",
                    "Lens could not send the capture request to the browser.",
                    revision=revision,
                ) from None
            self._raise_pending(cell_id, choice)

    def pinned(self, choice: ViewChoice, *, placed: bool) -> BrowserView | None:
        """Return the view a new agent mark belongs to, or None for every view.

        `choice` picks the view as `image()` does. Without one, the mark
        shows in every view that renders its cell, unless it is `placed` at
        a point or region, which reads one view's layout. While several
        documents are ready, such a mark belongs to the one that answers, and
        several that answer make the choice `view_ambiguous`.
        """

        with self._lock:
            self._require_open()
            if choice is not None:
                return self._choose(choice, revision=self._revision())
            if not placed or len(_documents(self._ready_views.values())) < 2:
                return None
            views = self._answering()
            if len(_documents(views)) == 1:
                return views[-1]
            self._raise_ambiguous(
                f"Lens shows in {len(views)} browser views: {_listing(views)}. "
                "A place read off cell_image() belongs to one view's layout, "
                "so pass view= with the view whose image you read it from, "
                "or with the request the mark answers.",
                revision=self._revision(),
            )

    def view_ready(self, view: BrowserView) -> bool:
        """Track a view that can capture, and report whether it is the first."""
        with self._lock:
            if self._closed:
                return False
            first = not self._ready_views
            appeared = view.view_id not in self._ready_views
            self._ready_views[view.view_id] = view
            self._heard(view.view_id)
            if appeared and not first:
                self._ask()
            return first

    def view_released(self, view_id: str) -> None:
        """Forget a view, and fail the capture it was making."""
        with self._lock:
            if self._closed:
                return
            self._ready_views.pop(view_id, None)
            self._unanswered.discard(view_id)
            record = self._record
            if record is None or record.view.view_id != view_id:
                return
            self._expire(record)
            if _capture_pending(record):
                _fail_capture(
                    record,
                    code="browser_unavailable",
                    message=(
                        f"The browser view capturing cell {record.cell_id!r} "
                        "closed. Call again to capture in an open view."
                    ),
                )

    def accept_response(
        self,
        content: Mapping[str, Any],
        buffers: Sequence[bytes | bytearray | memoryview],
    ) -> None:
        request_id = request_id_from(content)
        payload = content.get("payload")
        view_id = payload.get("viewId") if isinstance(payload, Mapping) else None
        if request_id is None or not isinstance(view_id, str):
            return
        with self._lock:
            if self._closed:
                return
            record = self._record
            if record is not None:
                self._expire(record)
            self._heard(view_id)
            # Only the addressed view answers. A reply from another view, or
            # to an earlier request, leaves the capture as it is.
            if (
                record is None
                or record.request_id != request_id
                or record.view.view_id != view_id
                or not _capture_pending(record)
            ):
                return
            try:
                response = parse_capture_response(content, buffers)
                if response.cell_id != record.cell_id:
                    raise ProtocolError(
                        "invalid_response",
                        "Cell capture response does not identify its request cell.",
                    )
                if response.image is None:
                    _fail_capture(
                        record,
                        code=_capture_error_code(response.error_code),
                        message=response.error or "Cell output capture failed.",
                    )
                    return
                record.image = validate_output_png(
                    request_id,
                    response.image,
                    buffers[0],
                )
            except (ProtocolError, Rejection) as error:
                _fail_capture(record, code="capture_failed", message=str(error))
            except Exception:  # noqa: BLE001 - isolate malformed browser replies
                _fail_capture(
                    record,
                    code="capture_failed",
                    message="Lens could not store the captured cell output.",
                )

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._release_record()
            self._ready_views.clear()
            self._unanswered.clear()

    def _ask(self) -> None:
        """Ask every view to announce itself, so a view that is gone falls behind."""

        self._unanswered.update(self._ready_views)
        # Views a failed question never reached stay equal, all unanswered.
        with contextlib.suppress(Exception):
            self._send(dump_model(CaptureAnnounceEvent()))

    def _heard(self, view_id: str) -> None:
        """Note that a ready view is live, as any message from it shows."""

        if view_id not in self._ready_views:
            return
        self._unanswered.discard(view_id)
        record = self._record
        if record is not None and record.view.view_id == view_id:
            record.heard = True

    def _expire(self, record: _Capture) -> None:
        if not _capture_pending(record) or monotonic() < record.deadline:
            return
        _fail_capture(
            record,
            code="capture_timeout",
            message="The browser did not finish the cell capture in time.",
        )
        if not record.heard and record.view.view_id in self._ready_views:
            self._unanswered.add(record.view.view_id)

    def _answering(self) -> tuple[BrowserView, ...]:
        """The ready views that left nothing unanswered, or every one when none did."""

        views = tuple(self._ready_views.values())
        return (
            tuple(view for view in views if view.view_id not in self._unanswered)
            or views
        )

    def _choose(self, choice: ViewChoice, *, revision: int) -> BrowserView:
        views = self._answering()
        if not views:
            raise LensError(
                "browser_unavailable",
                "No browser view shows the Lens. Show the Lens in a browser, "
                "then call again.",
                revision=revision,
            )
        matches = _matching(choice, views)
        if len(matches) == 1:
            return matches[0]
        if choice is None:
            self._raise_ambiguous(
                f"Lens shows in {len(matches)} browser views: {_listing(matches)}. "
                "Pass view= with one of these names, or with the request whose "
                "view to capture.",
                revision=revision,
            )
        if not matches:
            raise LensError(
                "view_unavailable",
                f"{_missing(choice, views)} Pass view= with an open view: "
                f"{_listing(views)}.",
                revision=revision,
            )
        self._raise_ambiguous(
            f"{len(matches)} open browser views match. Pass view= with one "
            f"document: {_listing(matches, by_document=True)}.",
            revision=revision,
        )

    def _raise_ambiguous(self, message: str, *, revision: int) -> NoReturn:
        """Refuse a choice between views, and ask which of them are still open."""

        self._ask()
        raise LensError(
            "view_ambiguous",
            f"{message} A view that closed drops out of the next call.",
            revision=revision,
        )

    def _read(self, record: _Capture) -> bytes:
        if record.error_code is not None:
            self._release_record()
            raise LensError(
                record.error_code,
                record.error or "Cell output capture failed.",
                revision=self._revision(),
            )
        if record.image is None:
            self._raise_pending(record.cell_id, record.choice)
        image = record.image
        self._release_record()
        return image

    def _release_record(self) -> None:
        self._record = None

    def _require_open(self) -> None:
        if self._closed:
            raise lens_closed(self._revision())

    def _raise_pending(self, cell_id: str, choice: ViewChoice) -> NoReturn:
        # marimo hands the browser's reply to the kernel only between calls,
        # so the agent must end this call before the image can arrive.
        call = f"lens.cell_image({cell_id!r}{_view_argument(choice)})"
        raise LensError(
            "capture_pending",
            (
                f"The analyst's browser is capturing cell {cell_id!r}. End this "
                f"call, then call {call} again. In marimo's chat, make it the "
                "call's last line, since a call shows you only the image it "
                "ends with. Elsewhere, write the bytes to a file."
            ),
            revision=self._revision(),
        )

    def _raise_busy(self, record: _Capture) -> NoReturn:
        raise LensError(
            "capture_busy",
            (
                f"Lens is already capturing output for cell {record.cell_id!r} "
                f"in {_describe(record.view)}. Poll it with "
                f"lens.cell_image({record.cell_id!r}{_view_argument(record.choice)}) "
                "before requesting another capture."
            ),
            revision=self._revision(),
        )


_BROWSER_CAPTURE_ERRORS: Mapping[str, LensErrorCode] = {
    "browser_unavailable": "browser_unavailable",
    "capture_timeout": "capture_timeout",
    "output_unavailable": "output_unavailable",
}


def _capture_error_code(value: str | None) -> LensErrorCode:
    return _BROWSER_CAPTURE_ERRORS.get(value or "", "capture_failed")


def _capture_pending(record: _Capture) -> bool:
    return record.image is None and record.error_code is None


def _fail_capture(record: _Capture, *, code: LensErrorCode, message: str) -> None:
    record.image = None
    record.error_code = code
    record.error = message


def _matching(
    choice: ViewChoice, views: tuple[BrowserView, ...]
) -> tuple[BrowserView, ...]:
    """The views among `views` that `choice` takes, before ambiguity."""

    if choice is None:
        return views
    if isinstance(choice, NamedView):
        return tuple(
            view
            for view in views
            if choice.name
            in (view.document.get("viewKey"), view.document["documentId"])
        )
    # The kernel holds the path a page had when it announced itself, so the
    # target's own document matches by its ID and keys.
    made_in = _made_in(choice.target)
    return tuple(view for view in views if _made_in(view.document) == made_in) or tuple(
        view for view in views if document_shows(view.document, choice.target)
    )


def _made_in(named: Mapping[str, Any]) -> tuple[str | None, ...]:
    return tuple(named.get(key) for key in ("documentId", "viewKey", "sourceKey"))


def _documents(views: Iterable[BrowserView]) -> set[str]:
    return {view.document["documentId"] for view in views}


def _missing(choice: NamedView | OriginView, views: tuple[BrowserView, ...]) -> str:
    """Say why no open view matches `choice`."""

    if isinstance(choice, NamedView):
        return f"No open browser view is named {choice.name!r}."
    document_id = choice.target.get("documentId")
    if document_id is None:
        return f"No open browser view shows the view and source {choice.label} names."
    if document_id in _documents(views):
        return (
            f"The browser document {choice.label} was made in now shows "
            "another view or source, and no open view shows the one "
            f"{choice.label} was made in."
        )
    return (
        f"The browser document {choice.label} was made in is closed, "
        "and no open view shows its view and source."
    )


def _describe(view: BrowserView, *, by_document: bool = False) -> str:
    """Name a view as `view=` takes it, with the page path it renders."""

    document = view.document
    name = document["documentId"]
    if not by_document:
        name = document.get("viewKey", name)
    return f"{name!r} at {document['documentPath']}"


def _listing(views: tuple[BrowserView, ...], *, by_document: bool = False) -> str:
    ordered = sorted(
        views,
        key=lambda view: (
            view.document.get("viewKey", ""),
            view.document["documentId"],
        ),
    )
    return ", ".join(_describe(view, by_document=by_document) for view in ordered)


def _view_argument(choice: ViewChoice) -> str:
    if isinstance(choice, NamedView):
        return f", view={choice.name!r}"
    if isinstance(choice, OriginView):
        return f", view=lens.marks[{choice.label!r}]"
    return ""
