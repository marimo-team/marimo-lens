"""The `Lens` widget's browser side: its traits, commands, and attention.

`LensWidget` is the AnyWidget half of `Lens`. It publishes Lens state as
synced traits, dispatches browser commands to the session, captures outputs
for agents, and shows an agent's work and reveals in the browser. The `Lens`
composition root sets `_session`, `_runtime`, `_notebook`, and the
trait owners before it binds the comm.
"""

from __future__ import annotations

import logging
import pathlib
import uuid
import weakref
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from typing import Any, Protocol, cast

import anywidget
import traitlets

from ... import _arguments as arguments
from ..._core.bounds import MAX_ATTENTION_DURATION_MS, SELECTION_ID_ADAPTER
from ..._core.errors import LensError, Rejection
from ..._core.png import PngBytes
from ..._core.record.resolved import AskingDocument
from ..._core.request import Cell, Mark, Request, RevealStep, cell_id_of
from ..._core.schema.model import dump_model
from ..._core.services.runtime import LensRuntime
from ..._facade import LensWrites
from . import attention
from .capture import (
    NamedView,
    OriginView,
    OutputCaptureSlot,
    ViewChoice,
)
from .commands import execute
from .protocol.codec import (
    ProtocolError,
    error_response,
    is_response_envelope,
    parse_capture_browser_event,
    parse_command,
    request_id_from,
)
from .protocol.messages import (
    AttentionActivityStartEvent,
    AttentionActivityStartPayload,
    AttentionActivityStopEvent,
    AttentionActivityStopPayload,
    AttentionAddress,
    AttentionRevealEvent,
    AttentionTrailStopEvent,
    CellAttentionAddress,
    SelectionAttentionAddress,
    Trail,
    TrailStep,
    TrailStopPayload,
)

_LOGGER = logging.getLogger(__name__)

_STATIC = pathlib.Path(__file__).parents[2] / "static"

# Each synced trait and the attribute that holds its Python-owned value. A
# browser write that differs is replaced.
_TRAIT_OWNERS = {
    "_state": "_session",
    "_requests": "_requests_state",
    "_cell_names": "_cell_names_state",
    "_agents": "_agents_state",
    "_selector": "_dom_selector",
    "_display": "_display_state",
    "_record": "_record_state",
}

DISPLAY_SCHEMA = "marimo-lens.display/1"
"""Marks the widget model of a Lens, for a host that mounts it from the model."""


def display_state(lens: str, editor_visible: bool) -> dict[str, Any]:
    """What a host reads to mount the Lens: its identity, and whether the editor may show it."""

    return {"schema": DISPLAY_SCHEMA, "lens": lens, "editorVisible": editor_visible}


class TrailWatch:
    """The trail a Lens shows and the release of the cell watcher behind it.

    It holds no reference to its Lens, so the Lens's teardown releases the
    watcher when it runs after the Lens is collected.
    """

    __slots__ = ("_release", "id")

    def __init__(self) -> None:
        self.id: str | None = None
        self._release: Callable[[], None] | None = None

    def show(self, trail_id: str, release: Callable[[], None] | None) -> None:
        self.clear()
        self.id, self._release = trail_id, release

    def clear(self) -> None:
        release = self._release
        self.id = self._release = None
        if release is not None:
            release()


class WatchedCells(Protocol):
    """The kernel read a reveal needs: when a cell's output ends."""

    def observe_cells(
        self, cell_ids: Sequence[str], on_change: Callable[[], None]
    ) -> Callable[[], None] | None: ...


class LensWidget(LensWrites, anywidget.AnyWidget):
    """Publish a Lens to its browser views and carry their commands."""

    _notebook: WatchedCells
    _runtime: LensRuntime
    _output_capture: OutputCaptureSlot
    # What the Lens holds and gives back when it closes, each cleanup
    # registered where it was acquired. A cleanup reaches the Lens only
    # weakly, so the stack also runs when the Lens is collected.
    _teardown: ExitStack
    _trail: TrailWatch

    # As text, since AnyWidget connects each instance to a path's class-level
    # change signal, which would keep every closed Lens alive.
    _esm = (_STATIC / "widget.js").read_text(encoding="utf-8")
    _css = (_STATIC / "widget.css").read_text(encoding="utf-8")

    _state = traitlets.Dict(
        default_value={
            "revision": 0,
            "nextLabel": "S1",
            "currentSelectionId": None,
            "selections": [],
        }
    ).tag(sync=True)
    # Open selections live in _state. Every other request has one row here.
    _requests = traitlets.List().tag(sync=True)
    # Cell names used by the requests sheet.
    _cell_names = traitlets.Dict().tag(sync=True)
    # The agents connected to the notebook and where each committed request stands.
    _agents = traitlets.Dict(
        default_value={
            "messaging": False,
            "agents": [],
            "recipient": None,
            "chosen": None,
            "deliveries": {},
            "pair": None,
        }
    ).tag(sync=True)
    _selector = traitlets.Unicode(default_value=None, allow_none=True).tag(sync=True)
    # What tells a host that this model is the runtime's Lens. Browser views of
    # one Lens share its `lens`, so a document can tell a second view of its
    # owning Lens from another Lens. `editorVisible` is the `editor.visible`
    # setting, which only marimo's editor follows.
    _display = traitlets.Dict().tag(sync=True)
    # Where the record lives, and its file when it has one.
    _record = traitlets.Dict().tag(sync=True)

    def reveal(
        self,
        target: Request | Mark | Cell | Sequence[Request | Mark | Cell | RevealStep],
        *,
        duration_ms: int | None = 4_000,
        label: str | None = None,
        message: str | None = None,
    ) -> None:
        """Reveal a selection request, a mark, a cell, or a Trail of 1 to 16 steps.

        A reveal replaces the working state that reading a brief shows. Call it
        before `resolve()` in one kernel call.

        Examples:
            ```python
            lens.reveal(lens.requests["S1"], message="Refunds are out.")
            lens.reveal(
                [
                    {"target": "Hbol", "label": "Inputs", "message": "Sales by region."},
                    {"target": ctx.cells["lEQa"], "label": "Revenue"},
                ],
                duration_ms=None,
            )
            ```

        Args:
            target: A request, a mark, or a cell, or a sequence of them or of
                `RevealStep` dictionaries for a Trail. A string is always a cell
                ID.
            duration_ms: How long the whole reveal shows, from 1 to 300,000
                milliseconds, or None to show it until dismissal.
            label: A short title, at most 40 characters. A Trail carries it on
                each step.
            message: The explanation, at most 1,000 characters. A Trail carries it
                on each step.

        Raises:
            LensError: `cell_not_found`: the notebook has no cell by that ID.
            LensError: `revision_conflict`: a selection changed since you read it.
            LensError: `selection_not_found`: a request is no longer open.
            LensError: `mark_not_found`: a mark is no longer open.
            LensError: `mark_unavailable`: an agent's mark on a revealed cell cannot show.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: An argument has the wrong type.
            ValueError: An argument is outside its range, or a step is a chat request.
        """
        duration = (
            attention.validated_duration_ms(duration_ms)
            if duration_ms is not None
            else None
        )
        with self._lock:
            self._require_open()
            normalized = attention.reveal_steps(
                self._fresh(target), label=label, message=message
            )
            trail_steps = []
            cell_ids = []
            for found, step_label, step_message in normalized:
                address, cells = self._locate(found)
                cell_ids.extend(cells)
                trail_steps.append(
                    TrailStep(address=address, label=step_label, message=step_message)
                )
            # A reveal shows the analyst the marks on these cells, so a mark
            # the browser could not place is the agent's to fix first.
            hidden = [
                mark
                for mark in self._session.marks()
                if mark.author.kind == "agent"
                and mark.unavailable is not None
                and set(mark.cells) & set(cell_ids)
            ]
            if hidden:
                raise LensError(
                    "mark_unavailable",
                    " ".join(
                        f"{mark.label} cannot show: {mark.unavailable}"
                        for mark in hidden
                    )
                    + " Unmark it, or mark again as the reason says, before revealing.",
                    revision=self._session.state.revision,
                )
            trail = Trail(id=uuid.uuid4().hex, steps=trail_steps, duration_ms=duration)
            owner = weakref.ref(self)

            def invalidate() -> None:
                lens = owner()
                if lens is not None:
                    with lens._lock:
                        if lens._trail.id == trail.id:
                            lens._trail.clear()
                            try:
                                lens.send(
                                    dump_model(
                                        AttentionTrailStopEvent(
                                            payload=TrailStopPayload(trail_id=trail.id)
                                        )
                                    )
                                )
                            except Exception:
                                _LOGGER.exception("Lens could not stop its trail")

            release = (
                self._notebook.observe_cells(cell_ids, invalidate) if cell_ids else None
            )
            self._trail.show(trail.id, release)
            try:
                self.send(dump_model(AttentionRevealEvent(payload=trail)))
            except Exception:
                _LOGGER.exception("Lens could not send its trail")
                self._trail.clear()

    def _publish_work(self, opening: str, request: Request | None) -> None:
        """Show that an agent works on `request`, or stop once its `opening` closed.

        The page shows one target at a time, for at most five minutes, and
        ignores a stop for work it no longer shows. A request with no target shows work in its row.
        """

        if request is None:
            stop = AttentionActivityStopPayload(activity_id=opening)
            self.send(dump_model(AttentionActivityStopEvent(payload=stop)))
            return
        found = attention.work_address(request)
        address = None
        if found is not None:
            try:
                address, _cells = self._locate(found)
            except LensError:
                # The chat's cell may have disappeared. Its row still shows the work.
                pass
        start = AttentionActivityStartPayload(
            activity_id=opening, address=address, duration_ms=MAX_ATTENTION_DURATION_MS
        )
        self.send(dump_model(AttentionActivityStartEvent(payload=start)))

    def _locate(
        self, found: CellAttentionAddress | str
    ) -> tuple[AttentionAddress, tuple[str, ...]]:
        """The address the browser reveals, with the cells it points at."""

        if isinstance(found, CellAttentionAddress):
            return found, self._session.attention_cells(found.cell_id)
        selection = self._session.attention_selection(found)
        address = SelectionAttentionAddress(
            kind="selection",
            selection_id=selection.id,
            revision=self._session.state.revision,
            label=selection.label,
            target=selection.target,
        )
        return address, tuple(selection.target.cell_ids)

    def _set_requests(self, rows: list[dict[str, Any]]) -> None:
        self._requests_state = rows
        self.set_trait("_requests", rows)

    def _set_display(self, display: dict[str, Any]) -> None:
        self._display_state = display
        self.set_trait("_display", display)

    def _set_record(self, record: dict[str, Any]) -> None:
        self._record_state = record
        self.set_trait("_record", record)

    def _set_agents(self, agents: dict[str, Any]) -> None:
        self._agents_state = agents
        self.set_trait("_agents", agents)

    def _set_cell_names(self, names: dict[str, str | None]) -> None:
        self._cell_names_state = names
        self.set_trait("_cell_names", names)

    def cell_image(
        self, cell: Cell, *, view: str | Request | Mark | None = None
    ) -> bytes:
        """Return a fresh PNG of a cell's output as the analyst sees it, across two kernel calls.

        The image draws the open marks on the output in their authors' colors,
        and a ruler in fractions of the output along its top and left edges: read
        `mark(at=...)` off the ruler. The first call asks one browser view for the
        image and raises `capture_pending`. End the kernel call so the browser can
        respond, then call again with the same cell and `view`. That call returns
        and consumes the PNG bytes, which marimo displays as the image.
        `ctx.screenshot()` captures in a headless browser instead, in one call.

        Args:
            cell: The cell whose output to capture, by ID or `ctx.cells[...]`.
            view: The browser view that captures it. None takes the only view that
                shows the Lens. A string names a view by the key its host gave it
                or by its document ID. A request or a mark, its label, or its ID
                takes the view it was made in, or the one `mark(view=...)` gave an
                agent's mark.

        Raises:
            LensError: `capture_pending`: call again in the next kernel call.
            LensError: `capture_busy`: another capture is pending.
            LensError: `capture_timeout`: the browser did not answer in time.
            LensError: `capture_failed`: the browser could not draw the output.
            LensError: `output_unavailable`: the view shows no output for the cell.
            LensError: `cell_not_found`: the notebook has no cell by that ID.
            LensError: `view_ambiguous`: `view` matches several open views.
            LensError: `view_unavailable`: `view` matches no open view.
            LensError: `browser_unavailable`: no browser view shows the Lens.
            LensError: `lens_closed`: the Lens is closed.
            TypeError: An argument has the wrong type.
            ValueError: The cell ID or `view` is blank or too long.
            ValueError: `view` is a request or a mark that names no browser view.
        """

        return PngBytes(
            self._output_capture.image(cell_id_of(cell), self._view_choice(view))
        )

    def _view_choice(self, view: object) -> ViewChoice:
        """The view `view=` names: a request's or a mark's by any of its names, or a view's key."""

        if view is None:
            return None
        if not isinstance(view, str):
            return _origin(view)
        name = arguments.validated_identifier(SELECTION_ID_ADAPTER, view, name="view")
        with self._lock:
            self._require_open()
            made_in = self._session.requests().get(name) or self._session.marks().get(
                name
            )
        return NamedView(name) if made_in is None else _origin(made_in)

    def _mark_document(self, view: object, *, placed: bool) -> AskingDocument | None:
        pinned = self._output_capture.pinned(self._view_choice(view), placed=placed)
        return None if pinned is None else pinned.document

    def _bind_comm_close(self) -> None:
        """Route direct comm disposal through the widget close lifecycle."""

        comm = self.comm
        if comm is None:
            return
        comm_type = type(comm)
        # The wrapper forwards the host comm's positional and keyword arguments unchanged.
        original_close = cast(Callable[..., None], comm_type.close)
        lens_ref = weakref.ref(self)
        comm_ref = weakref.ref(comm)
        pending_close: tuple[tuple[object, ...], dict[str, object]] | None = None

        def close_comm(*args: object, **kwargs: object) -> None:
            nonlocal pending_close
            lens = lens_ref()
            bound_comm = comm_ref()
            if bound_comm is None:
                return None
            if lens is not None:
                with lens._lock:
                    if not lens._lens_closed:
                        pending_close = (args, dict(kwargs))
                        try:
                            lens.close()
                        finally:
                            pending_close = None
                        return None
                    if pending_close is not None:
                        forwarded_args, forwarded_kwargs = pending_close
                        pending_close = None
                        return original_close(
                            bound_comm,
                            *forwarded_args,
                            **forwarded_kwargs,
                        )
            return original_close(bound_comm, *args, **kwargs)

        comm.close = close_comm

    @traitlets.observe(*_TRAIT_OWNERS)
    def _keep_traits_authoritative(self, change: traitlets.Bunch) -> None:
        name = change["name"]
        owner = _TRAIT_OWNERS[name]
        # Traits change while __init__ runs, before their owner exists.
        if not hasattr(self, owner):
            return
        if name != "_state":
            # Chat changes publish here while the runtime lock is held, so
            # taking the Lens lock could deadlock against another Lens.
            if change.get("new") != getattr(self, owner):
                self.set_trait(name, getattr(self, owner))
            return
        with self._lock:
            canonical = self._session.payload()
            if change.get("new") != canonical:
                self.set_trait(name, canonical)

    def _handle_lens_message(
        self,
        _widget: object,
        content: object,
        buffers: Sequence[bytes | bytearray | memoryview],
    ) -> None:
        try:
            capture_event = parse_capture_browser_event(content, buffers)
        except ProtocolError:
            return
        if capture_event is not None:
            with self._lock:
                if capture_event.view is None:
                    self._output_capture.view_released(capture_event.view_id)
                    return
                first = self._output_capture.view_ready(capture_event.view)
                if first and not self._lens_closed:
                    self._session.prepare()
            return
        if is_response_envelope(content):
            if isinstance(content, Mapping):
                self._output_capture.accept_response(
                    cast(Mapping[str, Any], content),
                    buffers,
                )
            return

        try:
            command = parse_command(content, buffers)
        except ProtocolError as error:
            request_id = request_id_from(content)
            if request_id is None:
                _LOGGER.warning(
                    "Lens ignored a command without a request ID: %s", error
                )
                return
            self.send(
                error_response(
                    request_id=request_id,
                    revision=self._session.state.revision,
                    code=error.code,
                    message=str(error),
                )
            )
            return
        if command is None:
            return

        response_buffers: tuple[bytes, ...] = ()
        try:
            with self._lock:
                self._require_protocol_open()
                response, response_buffers = execute(self._session, command, buffers)
        except (Rejection, LensError, ProtocolError) as error:
            response = error_response(
                request_id=command.request_id,
                revision=self._session.state.revision,
                code=error.code,
                message=str(error),
            )
        except Exception:
            _LOGGER.exception("Lens command failed")
            response = error_response(
                request_id=command.request_id,
                revision=self._session.state.revision,
                code="internal_error",
                message="Lens could not apply this command.",
            )
        # marimo's comm hands bytes subclasses such as the stored PngBytes to
        # msgspec, which encodes only plain bytes as binary.
        self.send(response, buffers=[bytes(buffer) for buffer in response_buffers])

    def _publish_state(self, payload: dict[str, Any]) -> None:
        self.set_trait("_state", payload)

    def _require_protocol_open(self) -> None:
        if self._lens_closed:
            raise ProtocolError("lens_closed", "Lens is closed.")


def _origin(view: object) -> OriginView:
    """The view a `Request` or a `Mark` was made in."""

    if isinstance(view, Request):
        if view.mark is None:
            raise ValueError(
                f"view must name a browser view. Chat request {view.id!r} was "
                "made in none, so pass view= with a view name."
            )
        view = view.mark
    if not isinstance(view, Mark):
        raise TypeError(
            "view must be a view name, or a Request or Mark, its label, or its ID."
        )
    target = view.target
    if not {"documentId", "viewKey", "sourceKey"} & target.keys():
        raise ValueError(
            f"view must name a browser view. {view.label} names none, as it "
            "shows in every view that renders its cell, so pass view= with a "
            "view name."
        )
    return OriginView(label=view.label, target=dict(target))
