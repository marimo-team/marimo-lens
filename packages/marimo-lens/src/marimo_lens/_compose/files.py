"""Serve Lens on notebook files, with no kernel or browser.

A notebook file is a host with no runtime. `NotebookFile` serves the
session's notebook reads and a `FileJournal` keeps the record, so the
`LensSession` that the widget builds labels selections, opens and resolves
requests, and renders the brief as a Lens on a kernel started from the file
does. Each call starts a new kernel, so the record follows cells from earlier
calls by their code.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import re
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import TypeAdapter, ValidationError

from .._adapters.files.journal import FileJournal
from .._adapters.files.notebook_file import NotebookFile
from .._adapters.git.history import GitHistory
from .._adapters.identity.person import analyst
from .._adapters.ids import random_ids
from .._adapters.marimo_kernel.kernel import record_path_for
from .._arguments import (
    mark_anchor,
    recorded_resolver,
    request_cells,
    request_note,
    requester,
    resolution_summary,
)
from .._core.bounds import SELECTION_ID_ADAPTER, TimestampText, parse_timestamp, utcnow
from .._core.context.calls import FILE_READER
from .._core.notebook.snapshot import RuntimeSnapshot, listed_cells
from .._core.ports import UNKNOWN_CAUSE, DocumentChanged, Journal, Reset
from .._core.record.lines import Entry
from .._core.record.read import RecordHealth
from .._core.request import Author
from .._core.schema.selection import DomHint, SelectionInput
from .._core.selection.images import validate_png
from .._core.services.runtime import LensRuntime
from .._core.services.session import LensSession
from .._core.types import CutReader, Diagnostic
from .._facade import LensReads

_DOM_HINT_KEYS = frozenset(
    field.alias or name for name, field in DomHint.model_fields.items()
)
_LABEL = re.compile(r"S[0-9]+")
_TIMESTAMP = TypeAdapter(TimestampText)

ImageSource = bytes | str | os.PathLike[str]


@dataclass(frozen=True, slots=True)
class Selection:
    """A selection on one cell's output, as an analyst makes it in the browser.

    Pass it to `files.read()` or `files.resolve()`. Lens labels it and keeps
    its mark, note, DOM hint, and image as the widget does for a notebook
    target, and describes the output by its cell's name, else its ID.

    Examples:
        ```python
        files.Selection(
            cell="revenue_chart",
            note="Central looks off",
            at=(0.42, 0.31),
            dom_hint={"tag": "path", "ariaLabel": "region: Central"},
            image="pointed.png",
        )
        ```

    Args:
        cell: The target cell's name, or its ID as a kernel started on the file
            assigns it.
        note: The analyst's note.
        at: Where the analyst pointed, in fractions of the output with `(0, 0)`
            at its top-left corner: `(x, y)` for a point or
            `(x, y, width, height)` for a region. None marks all of it.
        output: The stable ID of the cell's logical output the analyst pointed
            at, shared across renderings.
        part: The stable ID of the selected part within that output, shared
            across renderings.
        dom_hint: The element under the mark, with `tag` and optional `role`,
            `ariaLabel`, `title`, `text`, `context`, `column`, `path`, and
            `bounds`. Name the pointed data here, for example in the
            `ariaLabel` a chart gives the element.
        image: The PNG the analyst saw, as bytes or a file path. Without one,
            the selection image is pending.
        id: The selection's ID, which the record keeps as the request ID.
            `read()` numbers selections without one by position, and
            `resolve()` gives each a random ID.
    """

    cell: str
    note: str = ""
    at: tuple[float, float] | tuple[float, float, float, float] | None = None
    output: str | None = None
    part: str | None = None
    dom_hint: Mapping[str, Any] | None = None
    image: ImageSource | None = None
    id: str | None = None


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """A request an analyst made in chat, as `lens.open_request()` opens it.

    Pass it to `files.read()` or `files.resolve()`.

    Examples:
        ```python
        files.ChatRequest("Why is Central so low?", cells=("revenue_chart",))
        ```

    Args:
        note: The analyst's message, quoted.
        cells: The cells the message is about, each by name or ID.
        id: The request's ID, which the record keeps. Lens gives a request
            without one a new `chat-` ID.
        requester: The person who asked, by name or as a `person` `Author`. The
            analyst by default.
    """

    note: str
    cells: Sequence[str] = ()
    id: str | None = None
    requester: Author | str | None = None


FileRequest = Selection | ChatRequest | Mapping[str, Any]


class FileLens(LensReads):
    """A read-only Lens on a notebook file, which `files.read()` returns.

    It shares its reads with `Lens`: `requests`, `current`,
    `brief()`, `dataflow()`, `text()`, `history()`, and `check()`.
    """

    def __init__(
        self, session: LensSession, *, reader: CutReader = FILE_READER
    ) -> None:
        self._session = session
        self._reader = reader
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        return f"FileLens({self.requests!r})"


def read(
    notebook: str | os.PathLike[str],
    *requests: FileRequest,
    images: Mapping[str, ImageSource] | None = None,
    record: str | os.PathLike[str] | None = None,
) -> FileLens:
    """Return a read-only Lens on a notebook file, with `requests` open.

    Lens loads the file as a new kernel would, without running it, and opens
    the requests in order. The last request is current. The brief names the
    cells and their lines in the file. Reading it leaves the requests unchanged.
    `text()` includes the code of the relevant cells. Current control values
    stay in the kernel.

    marimo saves run results in `__marimo__/session/` beside the notebook.
    When the saved run matches the file, the brief shows each cell that
    raised as failed and each successful cell as idle. An enabled cell with
    valid code and no matching result reads as `not run`.

    Examples:
        ```python
        lens = files.read(
            "sales.py",
            files.Selection(cell="revenue_chart", note="Central looks off"),
        )
        print(lens.brief())
        ```

    Args:
        notebook: The marimo notebook file.
        *requests: Each a `Selection`, a `ChatRequest`, or a selection mapping
            as the widget sends it. Lens keeps a mapping as given, apart from
            the label, which it assigns as a live Lens does.
        images: The PNG of each selection mapping whose `snapshot` is
            `available`, keyed by selection ID, as bytes or a file path. It
            must match the `sha256`, `width`, and `height` of the snapshot.
        record: The record file to read, or None for the one a Lens keeps beside
            the notebook, which may not exist yet.

    Raises:
        ValueError: marimo cannot load the notebook, or the record file does not exist.
        ValueError: A request is invalid, repeats an ID, or names a cell the file lacks.
        ValueError: An image is missing, unused, or does not match its selection.
        TypeError: A chat request's note or cells have the wrong type.
        LensError: `request_limit_reached`: more than 16 chat requests.
        OSError: An image file cannot be read.
    """

    return FileLens(notebook_session(notebook, *requests, images=images, record=record))


def notebook_session(
    notebook: str | os.PathLike[str],
    *requests: FileRequest,
    images: Mapping[str, ImageSource] | None = None,
    record: str | os.PathLike[str] | None = None,
) -> LensSession:
    """Open `requests` on a notebook file, as `read()` describes."""

    path = _path(notebook)
    location = record_path_for(path) if record is None else _path(record)
    if record is not None and not location.is_file():
        raise ValueError(
            f"No record file at {location}. Leave record out to read the one "
            "beside the notebook."
        )
    file = NotebookFile(path)
    session = _session(file, _Reading(lambda: location))
    created_at = utcnow()
    pending = dict(images or {})
    given = [
        _prepared(
            request, file.contents, pending, created_at=created_at, suffix=str(index)
        )
        for index, request in enumerate(requests, start=1)
    ]
    _require_used(pending)
    ids = [_id(request) for request in given]
    shared = next((item for item in ids if ids.count(item) > 1), None)
    if shared is not None:
        raise ValueError(f"Two requests share the id {shared!r}. Give each its own id.")
    for request in given:
        _open(session, request)
    return session


def resolve(
    before: str | os.PathLike[str],
    after: str | os.PathLike[str],
    request: Selection | ChatRequest,
    *,
    record: str | os.PathLike[str] | None = None,
    resolved_at: str,
    summary: str,
    opened_at: str | None = None,
    author: Author | str | None = None,
) -> str:
    """Resolve one request between two notebook files, and write it to a record.

    Lens opens the request on the `before` file, as a Lens on a kernel started
    from it would, then reloads the notebook from the `after` file and
    resolves the request the way `lens.resolve()` does. marimo matches the
    cells of the two files by their code, as its editor does when a notebook
    changes on disk, so an edited cell stays one cell and an added cell is
    new. The record gains the line a live Lens writes. It returns the request
    ID, which that line keeps.

    `resolve()` and `read()` both default to the record a mounted Lens keeps
    beside the notebook, so each reads what the other wrote. Resolve requests
    oldest first. `history()` then reports whether each change is still
    present in the code and which request removed or rewrote it.

    Examples:
        ```python
        files.resolve(
            "states/r1-before.py",
            "wars.py",
            files.Selection(cell="region_chart", note="Leave the wars out"),
            summary="Filtered the cross-regional wars out of the charts.",
            resolved_at="2026-09-02T10:12:00Z",
        )
        files.read("wars.py").history()
        ```

    Args:
        before: The notebook file when the request opened.
        after: The notebook file when the request resolved.
        request: The `Selection` or `ChatRequest`, naming the cells of
            `before`.
        record: The record file to append to, or None for the one a mounted Lens
            keeps beside the `after` notebook. Lens creates the file and its
            folder when needed.
        resolved_at: When the request resolved, as an ISO 8601 time with a UTC
            offset, such as `2026-09-02T10:12:00Z`.
        summary: The resolution summary the analyst sees, 1 to 240 characters.
        opened_at: When the request opened, or None for `resolved_at`.
        author: Who resolved it: an `Author`, an agent's name, or None for
            `"Agent"`. `Author("Arianna", kind="person")` names a person who
            resolved it.

    Raises:
        ValueError: marimo cannot load a notebook file, or the request is invalid.
        ValueError: A time is invalid, or `opened_at` comes after `resolved_at`.
        ValueError: The record already holds the request resolved at that time.
        ValueError: The summary is blank or too long.
        TypeError: The request or the summary has the wrong type.
        OSError: An image cannot be read, or the record cannot be written.
    """

    if not isinstance(request, (Selection, ChatRequest)):
        raise TypeError(
            f"resolve() takes a Selection or a ChatRequest. Got {request!r}."
        )
    summary = resolution_summary(summary)
    resolved_by = recorded_resolver(author)
    resolved = _timestamp(resolved_at, "resolved_at")
    opened = resolved if opened_at is None else _timestamp(opened_at, "opened_at")
    if parse_timestamp(opened) > parse_timestamp(resolved):
        raise ValueError(f"opened_at {opened} comes after resolved_at {resolved}.")
    after_path = _path(after)
    location = record_path_for(after_path) if record is None else _path(record)
    # Record lines keep code, so the saved run's cell states go unread.
    file = NotebookFile(_path(before), last_run=False)
    now = opened
    journal = FileJournal(lambda: location)
    session = _session(file, journal, clock=lambda: now)
    given = _prepared(
        request,
        file.contents,
        {},
        created_at=opened,
        suffix=uuid.uuid4().hex[:12],
    )
    request_id = _id(given)
    # A request resolves once at each time.
    if any(
        line.request == request_id
        and parse_timestamp(line.at) == parse_timestamp(resolved)
        for line in journal.read().resolved
    ):
        raise ValueError(
            f"{location} already holds request {request_id!r} resolved at "
            f"{resolved}. Resolve each request once."
        )
    _open(session, given)
    file.reload(after_path)
    now = resolved
    session.runtime.take(DocumentChanged(file.document(), UNKNOWN_CAUSE, resolved))
    session.resolve(
        (request_id,),
        expected_revision=session.state.revision,
        summary=summary,
        resolved_by=resolved_by,
    )
    # A live Lens retries an unwritten line on its next call. This session ends here.
    health = journal.read().health
    if health.status == "failed":
        raise OSError(f"Lens could not write the record at {location}: {health.reason}")
    return request_id


def check_notebook(notebook: str | os.PathLike[str]) -> list[Diagnostic]:
    """Run the record rules on a notebook file and the record beside it.

    Raises:
        ValueError: marimo cannot load the file as a notebook.
    """

    path = _path(notebook)
    record = record_path_for(path)
    return _session(
        NotebookFile(path, last_run=False), FileJournal(lambda: record)
    ).check()


class _Reading(FileJournal):
    """A record `read()` sees in full and leaves as it found it.

    A notebook-file Lens opens its requests only to describe them, so the
    lines its session would write stay out of the record.
    """

    def accept(
        self,
        lines: Sequence[Entry],
        *,
        images: Mapping[str, bytes] | None = None,
        codes: Mapping[str, str] | None = None,
    ) -> RecordHealth:
        return self.read().health


def _session(
    file: NotebookFile,
    journal: Journal,
    *,
    clock: Callable[[], str] | None = None,
) -> LensSession:
    folder = pathlib.Path(file.contents.filename).parent
    runtime = LensRuntime(analyst=analyst(folder), ids=random_ids, journal=journal)
    # The file is the notebook's document, read once.
    runtime.take(Reset(file.document(), (clock or utcnow)()))
    return LensSession(
        runtime,
        file,
        owner="notebook-file",
        publish=_ignore,
        publish_requests=_ignore,
        analyst=runtime.analyst,
        clock=clock,
        intent=(GitHistory(lambda: pathlib.Path(file.contents.filename)),),
    )


def _ignore(_value: object) -> None:
    pass


def _path(value: str | os.PathLike[str]) -> pathlib.Path:
    # marimo names a notebook by its normalized absolute path.
    return pathlib.Path(os.path.abspath(value))


def _request_id(value: str) -> str:
    try:
        request_id = SELECTION_ID_ADAPTER.validate_python(value)
    except ValidationError:
        raise ValueError(
            f"A request id must be a nonblank string of at most 128 characters. "
            f"Got {value!r}."
        ) from None
    # `lens.requests[key]` finds a request by ID or label, and Lens labels
    # selections S1, S2, and so on.
    if _LABEL.fullmatch(request_id):
        raise ValueError(
            f"A request id must differ from a selection label such as S1. Got {value!r}."
        )
    return request_id


def _timestamp(value: str, name: str) -> str:
    try:
        return _TIMESTAMP.validate_python(value)
    except ValidationError:
        raise ValueError(
            f"{name} must be an ISO 8601 time with a UTC offset, such as "
            f"2026-09-02T10:12:00Z. Got {value!r}."
        ) from None


_Prepared = tuple[SelectionInput, bytes | None] | ChatRequest


def _prepared(
    request: FileRequest,
    contents: RuntimeSnapshot,
    images: dict[str, ImageSource],
    *,
    created_at: str,
    suffix: str,
) -> _Prepared:
    """Return the selection the widget would send and its PNG, or the chat request.

    A chat request comes back with its cells as IDs. A request without an ID
    takes `selection-` or `chat-` and `suffix`. A mapping takes its PNG
    out of `images`.
    """

    if isinstance(request, ChatRequest):
        cells = request.cells
        if not isinstance(cells, Sequence) or isinstance(cells, str):
            raise TypeError("ChatRequest cells must be a sequence of cell names.")
        return ChatRequest(
            note=request_note(request.note),
            cells=request_cells([_cell(contents, cell)[0] for cell in cells]),
            id=f"chat-{suffix}" if request.id is None else _request_id(request.id),
            requester=requester(request.requester),
        )
    selection = request
    if not isinstance(selection, Selection):
        given = _validated(selection, "A selection mapping")
        cells = contents.notebook_cells()
        for cell_id in given.target.cell_ids:
            if cell_id not in cells:
                raise ValueError(
                    f"Selection {given.id!r} names cell {cell_id!r}, which "
                    f"{pathlib.Path(contents.filename).name} does not hold. "
                    f"Its cells are {listed_cells(contents)}."
                )
        source = images.pop(given.id, None)
        return given, None if source is None else _read(source)

    selection_id = (
        f"selection-{suffix}" if selection.id is None else _request_id(selection.id)
    )
    cell_id, name = _cell(contents, selection.cell)
    image = None if selection.image is None else _read(selection.image)
    if image is None:
        image_state: dict[str, Any] = {"status": "pending"}
    else:
        width, height = validate_png(image)
        image_state = {
            "status": "available",
            "id": f"image:{selection_id}",
            "mediaType": "image/png",
            "width": width,
            "height": height,
            "sha256": hashlib.sha256(image).hexdigest(),
            "capturedAt": created_at,
        }
    payload: dict[str, Any] = {
        "id": selection_id,
        # A placeholder. The session gives a new selection the next label.
        "label": "S1",
        "note": selection.note,
        "target": {"kind": "notebook", "cellIds": [cell_id]},
        "createdAt": created_at,
        "anchor": mark_anchor(selection.at),
        # The widget labels a plain output by its cell's name, else its ID.
        "description": {"label": name or f"Cell {cell_id}"},
        "snapshot": image_state,
    }
    if selection.output is not None:
        payload["output"] = selection.output
    if selection.part is not None:
        payload["part"] = selection.part
    if selection.dom_hint is not None:
        if not isinstance(selection.dom_hint, Mapping):
            raise ValueError(
                f"dom_hint must be a mapping such as {{'tag': 'path'}}. "
                f"Got {selection.dom_hint!r}."
            )
        unknown = set(selection.dom_hint) - _DOM_HINT_KEYS
        if unknown:
            raise ValueError(
                f"A DOM hint has no {', '.join(map(repr, sorted(map(str, unknown))))}. "
                f"Its keys are {', '.join(sorted(_DOM_HINT_KEYS))}."
            )
        payload["domHint"] = dict(selection.dom_hint)
    return _validated(payload, f"The selection on {selection.cell!r}"), image


def _require_used(images: Mapping[str, ImageSource]) -> None:
    if images:
        raise ValueError(
            f"images names {', '.join(map(repr, images))}, which no selection "
            "mapping has as its id. Key each image by its selection's id."
        )


def _id(request: _Prepared) -> str:
    if isinstance(request, ChatRequest):
        assert request.id is not None
        return request.id
    return request[0].id


def _open(session: LensSession, request: _Prepared) -> None:
    """Open one request as the widget or `mounted.open_request()` does."""

    if isinstance(request, ChatRequest):
        session.open_request(
            request.note,
            tuple(request.cells),
            request_id=request.id,
            requester=requester(request.requester),
        )
        return
    selection, image = request
    status = selection.snapshot.status
    if status == "outdated":
        raise ValueError(
            f"Selection {selection.id!r} has an outdated image. Set its snapshot "
            "status to 'available' to give Lens that PNG."
        )
    if status == "available" and image is None:
        raise ValueError(
            f"Selection {selection.id!r} names a captured image. Pass its PNG "
            "in images, or set its snapshot to {'status': 'pending'}."
        )
    if status != "available" and image is not None:
        raise ValueError(
            f"Selection {selection.id!r} has an image, so its snapshot needs "
            "status 'available' with the PNG's sha256, width, and height."
        )
    session.put_selection(
        selection,
        image_action="clear" if image is None else "replace",
        expected_revision=session.state.revision,
        image=image,
        commit=True,
    )


def _cell(snapshot: RuntimeSnapshot, cell: str) -> tuple[str, str | None]:
    """Find a cell by ID, then by name."""

    if not isinstance(cell, str):
        raise TypeError(f"Name a cell by its name or ID as a string. Got {cell!r}.")
    cells = snapshot.notebook_cells()
    if cell in cells:
        return cell, cells[cell].name
    named = [found for found in cells.values() if found.name == cell]
    if len(named) == 1:
        return named[0].id, cell
    if named:
        raise ValueError(
            f"{len(named)} cells are named {cell!r}. Name the cell by its ID: "
            f"{listed_cells(snapshot)}."
        )
    raise ValueError(
        f"{pathlib.Path(snapshot.filename).name} has no cell named {cell!r} or "
        f"with that ID. Its cells are {listed_cells(snapshot)}."
    )


def _validated(payload: Mapping[str, Any], name: str) -> SelectionInput:
    try:
        return SelectionInput.model_validate(payload)
    except ValidationError as error:
        detail = error.errors(
            include_url=False, include_context=False, include_input=False
        )[0]
        where = ".".join(str(part) for part in detail["loc"])
        raise ValueError(
            f"{name} is no valid Lens selection: {where or 'value'}: {detail['msg']}."
        ) from None


def _read(source: ImageSource) -> bytes:
    if isinstance(source, bytes):
        return source
    return pathlib.Path(source).read_bytes()
