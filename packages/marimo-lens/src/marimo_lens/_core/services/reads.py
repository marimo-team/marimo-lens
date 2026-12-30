"""Read a session's open requests, notebook and record under the runtime lock."""

from __future__ import annotations

import pathlib
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from functools import partial

from ..checks import check_marks, check_selections
from ..context.brief import idle_brief, render_brief
from ..context.build import (
    OpenRequests,
    earlier_requests,
    history_rows,
    target_cell_ids,
)
from ..context.calls import LIVE_READER
from ..context.cut import BriefRequest, evidence_row, gather, traced_cells
from ..context.dataflow import render_dataflow
from ..context.policy import Policy
from ..context.text import standalone_text
from ..errors import (
    LensError,
    Rejection,
    lens_closed,
    runtime_unavailable,
)
from ..notebook.document import Document
from ..notebook.snapshot import RuntimeSnapshot, listed_cells
from ..ports import IntentSource, JournalFull
from ..record.lines import RecordActor
from ..request import Marks, Request, Requests
from ..schema.selection import Selection
from ..selection.state import SelectionState
from ..types import (
    Cut,
    CutReader,
    Diagnostic,
    RecordedEdit,
    RecordedEvidence,
    RecordedRequest,
)
from .evidence import Evidence
from .recording import asking
from .runtime import LensRuntime
from .updates import Updates


class SessionReads:
    """The reads shared by live, file and headless sessions."""

    __slots__ = (
        "_analyst",
        "_closed",
        "_evidence",
        "_notebook",
        "_policy",
        "_recording",
        "_runtime",
        "_state",
        "_updates",
    )

    def __init__(
        self,
        updates: Updates,
        *,
        analyst: RecordActor,
        intent: Sequence[IntentSource],
        policy: Policy | None,
    ) -> None:
        self._updates = updates
        self._runtime = updates.runtime
        self._notebook = updates.notebook
        self._recording = updates.recording
        self._analyst = analyst
        self._policy = Policy() if policy is None else policy
        self._evidence = Evidence(intent)
        self._state = SelectionState()
        self._closed = False

    @property
    def runtime(self) -> LensRuntime:
        return self._runtime

    @property
    def state(self) -> SelectionState:
        return self._state

    @property
    def record(self) -> pathlib.Path | None:
        return self._runtime.store.journal.path

    def use_policy(self, policy: Policy) -> None:
        """Brief by `policy` from the next brief on."""

        with self._locked():
            self._policy = policy

    @property
    def analyst(self) -> RecordActor:
        """The person who selects in this Lens, as the record names them."""

        return self._analyst

    def image(self, sha256: str) -> bytes:
        """Return an annotated PNG by digest: an open selection's, or one the record keeps."""

        with self._locked():
            for record in self._state.records:
                if record.image is not None and record.image.sha256 == sha256:
                    return record.image.data
            data = self._recording.image(sha256)
            if data is None:
                raise Rejection(
                    "image_not_found",
                    "Neither an open selection nor this Lens's record holds this image.",
                )
            return data

    def requests(self) -> Requests:
        with self._locked():
            return self._open_requests().requests()

    def brief(
        self, reference: Request | str | None, *, reader: CutReader = LIVE_READER
    ) -> str:
        """Render the brief for an open request, or the current one for None.

        The brief names the calls `reader` makes to fetch more.
        """

        cut = self.cut(reference, reader=reader, briefing=reader["kind"] == "lens")
        if cut is None:
            return idle_brief(reader=reader, budget=self._policy.budget)
        return render_brief(cut, self._policy)

    def dataflow(self, reference: Request | str | None) -> str:
        return render_dataflow(self.cut(reference, evidence=False))

    def briefed(self, request_id: str) -> Request | None:
        """The open request as its brief was last read, or None when none was."""

        with self._runtime.locked():
            opened = self._runtime.requests.get(request_id)
            return None if opened is None else opened.briefed

    def cut(
        self,
        reference: Request | str | None,
        *,
        reader: CutReader = LIVE_READER,
        evidence: bool = True,
        briefing: bool = False,
    ) -> Cut | None:
        """Gather the cut for an open request, or the current one for None.

        One notebook snapshot serves the intent sources and the cut. With no
        request to describe, the cut is None before any notebook read.
        """

        with self._locked():
            requests = self._open_requests()
            request = self._brief_request(requests, reference)
            if request is None:
                return None
            snapshot = self._notebook.notebook(requests.cell_ids())
            if briefing:
                self._start_work(requests.requests()[request.id], snapshot)
            earlier, coverage = earlier_requests(
                self._recording.view(snapshot), request.cell_ids or None
            )
            build = partial(
                gather,
                request,
                snapshot,
                reader=reader,
                others=requests.others(request),
                earlier=earlier,
                coverage=coverage,
                marks=requests.agent_marks(),
                checks=check_selections(
                    [] if request.selection is None else [request.selection],
                    _baselines(requests),
                    snapshot,
                ),
            )
        # An external read may outlive a change of focus. Attach its evidence
        # to the request and notebook revision that supplied its cells.
        found = self._evidence.read(snapshot, request.cell_ids) if evidence else ()
        return build(evidence=found)

    def history(
        self, cell_ids: Sequence[str] | None, *, named: bool = False
    ) -> list[RecordedRequest | RecordedEdit]:
        """The recorded requests and edits on `cell_ids` and upstream, or all of them.

        With `named` the caller named each cell, so each must be in the
        notebook. The cells of a request or a mark may be gone.
        """

        with self._locked():
            snapshot = self._notebook.notebook(cell_ids or ())
            if named and snapshot.available:
                self._require_cells(cell_ids or (), snapshot)
            return history_rows(self._recording.view(snapshot), cell_ids)

    def request_cells(self, name: str) -> tuple[str, ...] | None:
        """The cells of the open or recorded request with the label or ID `name`.

        None when the notebook holds a cell by that ID, or no request has
        the name. Of several recorded requests with one label, the newest
        counts.
        """

        with self._locked():
            snapshot = self._notebook.notebook()
            if snapshot.holds(name):
                return None
            opened = self._open_requests().requests()
            if name in opened:
                return opened[name].cells
            rows = history_rows(self._recording.view(snapshot), None)
        return next(
            (
                tuple(row["cellIds"])
                for row in reversed(rows)
                if row["channel"] != "edit" and name in (row["label"], row["id"])
            ),
            None,
        )

    def evidence_history(
        self,
        cell_ids: Sequence[str] | None,
        rows: Sequence[RecordedRequest | RecordedEdit],
    ) -> list[RecordedRequest | RecordedEdit | RecordedEvidence]:
        """`rows` with the intent sources' items on the cells, in time order."""

        evidence = self._evidence.read(self._notebook.notebook(), cell_ids or ())
        with self._locked():
            asked = set(cell_ids) if cell_ids else None
            timed: list[
                tuple[datetime, RecordedRequest | RecordedEdit | RecordedEvidence]
            ] = [
                *((_row_time(row), row) for row in rows),
                *(
                    (datetime.fromisoformat(item.at), evidence_row(item))
                    for item in evidence
                    if asked is None or item.cell_id in asked
                ),
            ]
            return [row for _at, row in sorted(timed, key=lambda pair: pair[0])]

    def text(self) -> str:
        with self._locked():
            requests = self._open_requests()
            current = requests.current_selection_id
            snapshot = self._notebook.snapshot(
                target_cell_ids(requests.selections, current)
            )
            return standalone_text(snapshot, requests.selections, current)

    def marks(self) -> Marks:
        with self._locked():
            return self._open_requests().marks()

    def _open_requests(self) -> OpenRequests:
        state = self._state
        cells: dict[str, str] | None = None

        def code(cell_id: str) -> str | None:
            # Read the notebook once, and only when a code mark asks.
            nonlocal cells
            if cells is None:
                cells = {cell.id: cell.code for cell in self._notebook.notebook().cells}
            return cells.get(cell_id)

        return OpenRequests(
            state=state,
            chats=self._runtime.requests.chats(),
            opened=self._updates.selection_requests(state),
            order=self._runtime.requests.order(),
            code=code,
            analyst=self._analyst,
        )

    def _brief_request(
        self, requests: OpenRequests, reference: Request | str | None
    ) -> BriefRequest | None:
        request_id = reference.id if isinstance(reference, Request) else reference
        request = requests.brief_request(request_id)
        if isinstance(reference, Request):
            opened = self._runtime.requests.get(reference.id)
            if opened is None or opened.opening != reference.opening:
                request = None
        if request_id is not None and request is None:
            raise LensError(
                "request_not_found",
                f"Lens has no open request {request_id!r}.",
                revision=self._state.revision,
            )
        return request

    def check(self) -> list[Diagnostic]:
        with self._locked():
            requests = self._open_requests()
            selections = requests.selections
            snapshot = self._notebook.notebook(
                target_cell_ids(selections, requests.current_selection_id)
            )
            diagnostics = check_selections(selections, _baselines(requests), snapshot)
            diagnostics.extend(check_marks(requests.agent_marks()))
            diagnostics.extend(self._recording.diagnostics(snapshot, asking(requests)))
        return sorted(diagnostics, key=lambda item: item["severity"] != "warning")

    def attention_cells(self, cell_id: str) -> tuple[str, ...]:
        """Return the cell attention points at, once the runtime can resolve it."""

        self.require_cell(cell_id)
        return (cell_id,)

    def require_cell(self, cell_id: str) -> None:
        """Raise unless marimo's graph holds `cell_id`."""

        with self._runtime.locked():
            status = self._notebook.cell_status(cell_id)
            if status == "unavailable":
                raise runtime_unavailable(self._state.revision)
            if status == "missing":
                self._require_cells([cell_id], self._notebook.notebook())
                raise LensError(
                    "cell_not_found",
                    f"marimo has not compiled cell {cell_id!r}, as when its code "
                    "does not parse. Fix it and run it first.",
                    revision=self._state.revision,
                )

    def _require_cells(
        self, cell_ids: Sequence[str], snapshot: RuntimeSnapshot
    ) -> None:
        """Raise unless the notebook holds each of `cell_ids`, and say what to pass instead."""

        for cell_id in cell_ids:
            if snapshot.holds(cell_id):
                continue
            opened = self._open_requests()
            for lookup, items in (
                ("requests", opened.requests()),
                ("marks", opened.marks()),
            ):
                if cell_id in items:
                    instead = (
                        f"A string names a cell here. Pass lens.{lookup}[{cell_id!r}]."
                    )
                    break
            else:
                instead = f"Its cells are {listed_cells(snapshot)}."
            raise LensError(
                "cell_not_found",
                f"The notebook has no cell {cell_id!r}. {instead}",
                revision=self._state.revision,
            )

    def attention_selection(self, selection_id: str) -> Selection:
        """Return the open selection attention points at."""

        state = self._state
        record = state.record(selection_id)
        if record is None:
            raise LensError(
                "selection_not_found",
                "The Lens selection does not exist.",
                revision=state.revision,
            )
        return record.selection

    def _start_work(self, request: Request, snapshot: RuntimeSnapshot) -> None:
        """Keep that an agent read the brief of `request`, and show the work."""

        if request.mark is not None:
            request = replace(request, mark=replace(request.mark, image=None))
        self._runtime.requests.read(
            request.id, request, traced_cells(snapshot, request.cells)
        )
        self._updates.send_work(request.opening, request)

    @contextmanager
    def _locked(self) -> Generator[None, None, None]:
        with self._runtime.locked():
            self._require_open()
            try:
                yield
            except JournalFull as error:
                raise LensError(
                    "record_full", str(error), revision=self._state.revision
                ) from error

    def _require_open(self) -> None:
        if self._closed:
            raise lens_closed(self._state.revision)


def _baselines(requests: OpenRequests) -> dict[str, Document | None]:
    return {
        selection_id: request.baseline
        for selection_id, request in requests.opened.items()
    }


def _row_time(row: RecordedRequest | RecordedEdit) -> datetime:
    if row["channel"] == "edit":
        return datetime.fromisoformat(row["at"])
    return datetime.fromisoformat(row["resolvedAt"])
