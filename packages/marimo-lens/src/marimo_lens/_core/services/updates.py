"""Publish committed state and work to the browser, and queue requests for agents."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from ..notebook.snapshot import cell_names
from ..ports import NotebookReads
from ..record.build import OpenRequest
from ..request import Request
from ..schema.selection import Selection
from ..selection.state import SelectionState
from .outbox import Outgoing
from .recording import Recording
from .runtime import LensRuntime

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class Updates:
    """Send each change after it commits. A later send repairs a failed publication."""

    runtime: LensRuntime
    notebook: NotebookReads
    recording: Recording
    publish: Callable[[dict[str, Any]], None]
    publish_requests: Callable[[list[dict[str, Any]]], None]
    publish_cell_names: Callable[[dict[str, str | None]], None]
    publish_work: Callable[[str, Request | None], None]
    publish_record: Callable[[], None]
    _selection_name_ids: set[str] = field(default_factory=set, init=False)
    _request_name_ids: set[str] = field(default_factory=set, init=False)

    def payload(self, state: SelectionState) -> dict[str, Any]:
        return state.payload(
            {
                request_id: request.opening
                for request_id, request in self.selection_requests(state).items()
            }
        )

    def send(self, state: SelectionState) -> None:
        try:
            self.publish(self.payload(state))
        except Exception:
            _LOGGER.exception("Lens could not publish its selection state")
        ids = {
            cell_ids[0]
            for record in state.records
            if record.selection.acknowledged_at is None
            and (cell_ids := record.selection.target.cell_ids)
        }
        if ids != self._selection_name_ids:
            self._selection_name_ids = ids
            self._send_cell_names()

    def send_projections(self) -> None:
        try:
            self.publish_record()
        except Exception:
            _LOGGER.exception("Lens could not publish the record location")
        try:
            rows = self.recording.requests(
                self.notebook,
                kernel=self.runtime.kernel,
                opened=self.runtime.requests.open(),
            )
            self.publish_requests(rows)
            self._request_name_ids = {
                ids[0]
                for row in rows
                if (ids := row.get("selection", {}).get("target", {}).get("cellIds"))
            } | {cell for row in rows if (cell := row.get("receipt", {}).get("cellId"))}
        except Exception:
            _LOGGER.exception("Lens could not publish requests")
        self._send_cell_names()

    def _send_cell_names(self) -> None:
        # The sheet shows the first cell of each target. Its bounded rows
        # determine the trait size regardless of the notebook's cell count.
        ids = self._selection_name_ids | self._request_name_ids
        try:
            document = self.runtime.document
            if not ids:
                names: dict[str, str | None] = {}
            elif document is not None:
                names = cell_names(
                    cell
                    for cell_id in sorted(ids)
                    if (cell := document.cells.get(cell_id))
                )
            else:
                names = cell_names(
                    cell
                    for cell in self.notebook.notebook(sorted(ids)).cells
                    if cell.id in ids
                )
        except Exception:
            _LOGGER.exception("Lens could not read the notebook's cell names")
            return
        try:
            self.publish_cell_names(names)
        except Exception:
            _LOGGER.exception("Lens could not publish the notebook's cell names")

    def selection_requests(self, state: SelectionState) -> dict[str, OpenRequest]:
        return {
            record.id: request
            for record in state.records
            if (request := self.runtime.requests.get(record.id)) is not None
        }

    def end_work(self, closed: Iterable[OpenRequest]) -> None:
        for request in closed:
            if request.briefed is not None:
                self.send_work(request.opening, None)

    def send_work(self, opening: str, request: Request | None) -> None:
        try:
            self.publish_work(opening, request)
        except Exception:
            _LOGGER.exception("Lens could not show an agent's work")

    def send_to_agent(self, message: Outgoing | None, *, again: bool) -> None:
        """Hand a committed selection request to the runtime's outbox, outside the lock."""

        outbox = self.runtime.outbox
        if outbox is None or message is None:
            return
        try:
            outbox.commit(message, again=again)
        except Exception:
            _LOGGER.exception("Lens could not queue a request for an agent")

    def outgoing(self, selection: Selection) -> Outgoing | None:
        """Snapshot the note and its opening together while the caller holds the lock."""

        opened = self.runtime.requests.get(selection.id)
        if opened is None or self.runtime.outbox is None:
            return None
        document = self.runtime.document
        cells = tuple(
            (
                cell_id,
                cell.name
                if document and (cell := document.cells.get(cell_id))
                else None,
            )
            for cell_id in selection.target.cell_ids
        )
        return Outgoing(
            selection.id, selection.label, selection.note, opened.opening, cells=cells
        )
