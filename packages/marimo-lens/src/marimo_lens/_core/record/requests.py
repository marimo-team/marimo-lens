"""Track open requests and turn them into record requests and chat references."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from ..notebook.document import Document
from .build import OpenRequest
from .lines import OpenedLine, RecordActor, event_id

if TYPE_CHECKING:
    from ..ports import Cause, Ids
    from ..request import Request


def etags(
    request: OpenRequest, cell_ids: Iterable[str] | None = None
) -> dict[str, str]:
    """Return the host `etag` each cell had when the request opened."""

    if request.baseline is None:
        return {}
    cells = request.baseline.cells
    return {
        cell_id: cell.etag
        for cell_id in (request.cell_ids if cell_ids is None else cell_ids)
        if (cell := cells.get(cell_id)) is not None and cell.etag is not None
    }


class RequestLedger:
    """Hold the runtime's open requests in opening order under its lock."""

    __slots__ = ("_ids", "_on_release", "_open")

    def __init__(
        self,
        *,
        ids: Ids,
        on_release: Callable[[Sequence[OpenRequest]], None] = lambda _requests: None,
    ) -> None:
        self._ids = ids
        self._open: dict[str, OpenRequest] = {}
        # Hears the requests that close without resolving.
        self._on_release = on_release

    def get(self, request_id: str) -> OpenRequest | None:
        return self._open.get(request_id)

    def __getitem__(self, request_id: str) -> OpenRequest:
        return self._open[request_id]

    def source_bytes(self, owners: Iterable[str]) -> int:
        """Count source strings held by these owners' baselines once per object."""

        retained = set(owners)
        seen: set[int] = set()
        total = 0
        for request in self._open.values():
            if request.owner not in retained or request.baseline is None:
                continue
            for cell in request.baseline.cells.values():
                identity = id(cell.code)
                if identity not in seen:
                    seen.add(identity)
                    total += sys.getsizeof(cell.code)
        return total

    def open(self) -> tuple[OpenRequest, ...]:
        return tuple(self._open.values())

    def chats(self) -> tuple[OpenRequest, ...]:
        return tuple(
            request for request in self._open.values() if request.channel == "chat"
        )

    def add(self, request: OpenRequest) -> OpenRequest:
        """Open `request`, concurrent with every open request the record keeps."""

        request = replace(
            request,
            concurrent=frozenset(
                other.id for other in self._open.values() if other.recorded is not None
            ),
        )
        self._open[request.id] = request
        return request

    def record(self, request_id: str, line: OpenedLine) -> None:
        """Note that `line` keeps the request, which names it concurrent with the others."""

        for other in self.open():
            if other.id != request_id:
                self._open[other.id] = replace(
                    other, concurrent=other.concurrent | {request_id}
                )
        self._open[request_id] = replace(self._open[request_id], recorded=line)

    def read(
        self, request_id: str, briefed: Request, traced: frozenset[str] | None
    ) -> None:
        """Note that an agent read the request's brief, which starts its work on it."""

        self._open[request_id] = replace(
            self._open[request_id], briefed=briefed, traced=traced
        )

    def serving(self, cause: Cause, cell_id: str) -> tuple[OpenRequest, ...]:
        """The open requests a change to `cell_id` with `cause` counts for.

        A change marimo read from the notebook file counts for none. A change
        that arrived in a code run counts for each request whose brief was
        read and traced the cell. When none traced it, such as a new cell, the
        change counts for each request whose brief was read, since the host
        does not say which agent's run it was. Any other change, and a run's
        while no brief was read, counts for every request.
        """

        if cause.from_file:
            return ()
        opened = self.open()
        briefed = tuple(request for request in opened if request.briefed is not None)
        if cause.run is None or not briefed:
            return opened
        if not any(cell_id in (request.traced or ()) for request in briefed):
            return briefed
        return tuple(
            request
            for request in briefed
            if request.traced is None or cell_id in request.traced
        )

    def exclude(self, request_id: str, codes: Mapping[str, str | None]) -> None:
        """Start the request's changes to these cells from `codes`, which it did not write."""

        request = self._open[request_id]
        self._open[request_id] = replace(
            request,
            excluded={**request.excluded, **codes},
            covered={
                cell_id: code
                for cell_id, code in request.covered.items()
                if cell_id not in codes
            },
        )

    def cover(self, request_id: str, codes: Mapping[str, str | None]) -> None:
        """Note that a resolution beside the request recorded `codes` in these cells."""

        request = self._open[request_id]
        self._open[request_id] = replace(request, covered={**request.covered, **codes})

    def close(self, request_ids: Sequence[str]) -> dict[str, OpenRequest]:
        """Close resolved requests."""

        closed = {
            request_id: request
            for request_id in request_ids
            if (request := self._open.pop(request_id, None)) is not None
        }
        return closed

    def order(self) -> dict[str, int]:
        """Return each open request's position in the order requests opened."""

        return {request_id: index for index, request_id in enumerate(self._open)}

    def unopened(self, request_ids: Iterable[str]) -> tuple[str, ...]:
        return tuple(
            request_id for request_id in request_ids if request_id not in self._open
        )

    def sync_selections(
        self,
        owner: str,
        authors: Mapping[str, RecordActor],
        *,
        opened_at: Mapping[str, str],
        baseline: Document | None,
        unfollowed: str | None,
    ) -> list[OpenRequest]:
        """Open requests for an owner's new selections and release removed ones, which it returns.

        `authors` maps each open selection to the person who made it, and
        `opened_at` to when it was made.
        `baseline` is the document a new or reopened selection opens on.
        """

        selection_ids = tuple(authors)
        released = self.release(owner, keep=set(selection_ids))
        for request_id in self.unopened(selection_ids):
            self.add(
                OpenRequest(
                    id=request_id,
                    channel="selection",
                    opened_at=opened_at[request_id],
                    baseline=baseline,
                    opening=event_id(self._ids),
                    unfollowed=unfollowed,
                    owner=owner,
                    author=authors[request_id],
                )
            )
        return released

    def release(self, owner: str, *, keep: set[str] | None = None) -> list[OpenRequest]:
        """Close an owner's requests outside `keep` without resolving them, and return them."""

        released = [
            self._open.pop(request_id)
            for request_id, request in tuple(self._open.items())
            if request.owner == owner and request_id not in (keep or ())
        ]
        if released:
            self._on_release(released)
        return released
