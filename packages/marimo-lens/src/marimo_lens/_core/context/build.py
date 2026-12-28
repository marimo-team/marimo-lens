"""Project the open requests, the record, and a runtime snapshot into what agents read."""

from __future__ import annotations

import copy
import pathlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..notebook.code_lines import follow_lines
from ..png import PngBytes
from ..record.build import OpenRequest
from ..record.lines import RecordActor
from ..record.requests import etags
from ..record.status.rows import MAX_HISTORY_ROWS, RecordStatus
from ..request import Author, Comment, Mark, Marks, Request, Requests
from ..selection.state import SelectionState
from ..types import Coverage, RecordedEdit, RecordedRequest
from .cut import BriefRequest


@dataclass(frozen=True, slots=True)
class RecordView:
    """One read of the record judged against a snapshot.

    `coverage` is `partial` when older lines lie beyond what the read
    covers, and `unreadable` when the stored lines could not be read.
    """

    status: RecordStatus
    image_path: Callable[[str], pathlib.Path | None]
    coverage: Coverage = "complete"


@dataclass(frozen=True, slots=True)
class OpenRequests:
    """The open marks and chat requests of one Lens, read under one lock.

    A selection is a request when a person made it. An agent's marks ask
    nothing, so they stay out of the requests, the brief's open requests,
    the checks, and the standalone text. `opened` holds the ledger's
    request for each open selection request, `order` each open request's
    position in the order requests opened, and `code` reads a cell's code
    now, or None for a cell that is gone, which follows code marks' lines.
    """

    state: SelectionState
    chats: tuple[OpenRequest, ...]
    opened: Mapping[str, OpenRequest]
    order: Mapping[str, int]
    code: Callable[[str], str | None] = lambda _cell_id: None
    analyst: RecordActor | None = None

    @property
    def selections(self) -> list[dict[str, Any]]:
        """The selection requests: the selections a person made."""

        return [record.payload for record in self.state.request_records()]

    @property
    def current_selection_id(self) -> str | None:
        """The current selection request. An agent's mark never becomes current."""

        return self.state.current_selection_id

    def cell_ids(self) -> tuple[str, ...]:
        """Every producing cell and chat cell, the current selection's first."""

        return tuple(
            dict.fromkeys(
                [
                    *target_cell_ids(self.selections, self.current_selection_id),
                    *(cell_id for chat in self.chats for cell_id in chat.cell_ids),
                ]
            )
        )

    def marks(self) -> Marks:
        images = self.state.images()
        return Marks(
            _mark(record.payload, images.get(record.id), self.code)
            for record in self.state.records
        )

    def requests(self) -> Requests:
        found = [
            *(
                _selection_request(mark, self)
                for mark in self.marks()
                if mark.author.kind == "person"
            ),
            *(_chat_request(chat) for chat in self.chats),
        ]
        found.sort(key=lambda request: self.order.get(request.id, len(self.order)))
        return Requests(found, current=self._current_id())

    def brief_request(self, request_id: str | None) -> BriefRequest | None:
        """The open request `request_id` names, or the current one for None."""

        if request_id is None:
            request_id = self._current_id()
        for selection in self.selections:
            if selection["id"] == request_id:
                return BriefRequest(
                    id=selection["id"],
                    channel="selection",
                    note=selection["note"],
                    cell_ids=tuple(selection["target"]["cellIds"]),
                    label=selection["label"],
                    selection=selection,
                    author=self.opened[selection["id"]].author or self.analyst,
                )
        for chat in self.chats:
            if chat.id == request_id:
                return BriefRequest(
                    id=chat.id,
                    channel="chat",
                    note=chat.note,
                    cell_ids=chat.cell_ids,
                    author=chat.author or self.analyst,
                )
        return None

    def _current_id(self) -> str | None:
        """The newest chat request when it opened after the current selection, else that selection.

        Timestamps cannot order requests opened within one clock tick, so the
        ledger's order does.
        """

        selection = self.current_selection_id
        if not self.chats:
            return selection
        chat = self.chats[-1].id
        if selection is None or self.order[chat] > self.order[selection]:
            return chat
        return selection

    def others(self, current: BriefRequest) -> list[BriefRequest]:
        """Every other open request, the selections first."""

        ids = (*(each["id"] for each in self.selections), *(c.id for c in self.chats))
        return [
            request
            for request_id in ids
            if request_id != current.id
            and (request := self.brief_request(request_id)) is not None
        ]

    def agent_marks(self) -> list[dict[str, Any]]:
        """The marks agents made, oldest first."""

        return [
            record.payload
            for record in self.state.records
            if record.selection.author.kind == "agent"
        ]


def target_cell_ids(
    selections: Sequence[Mapping[str, Any]],
    current_selection_id: str | None,
) -> tuple[str, ...]:
    """Return unique producer IDs with the current selection first."""

    prioritized = sorted(
        selections,
        key=lambda selection: selection.get("id") != current_selection_id,
    )
    return tuple(
        dict.fromkeys(
            str(cell_id)
            for selection in prioritized
            for cell_id in selection["target"]["cellIds"]
        )
    )


def history_rows(
    record: RecordView, cell_ids: Sequence[str] | None
) -> list[RecordedRequest | RecordedEdit]:
    """The recorded requests and edits on `cell_ids` and upstream, each image with its file."""

    return [
        copy.deepcopy(row) if row["channel"] == "edit" else _located(record, row)
        for row in record.status.history(cell_ids)
    ]


def earlier_requests(
    record: RecordView, cell_ids: Sequence[str] | None
) -> tuple[list[RecordedRequest], Coverage]:
    """The recorded requests on `cell_ids` and upstream, and how much of the record they cover."""

    rows = [
        _located(record, row)
        for row in record.status.history(cell_ids, edits=False)
        if row["channel"] != "edit"
    ]
    # History keeps the newest rows, so a full list may leave older ones out.
    full = len(rows) == MAX_HISTORY_ROWS and record.coverage == "complete"
    return rows, "partial" if full else record.coverage


def _located(record: RecordView, cached: RecordedRequest) -> RecordedRequest:
    """A detached copy of a row the status caches for every reader, its image with its file."""

    row = copy.deepcopy(cached)
    image = row["image"]
    if image is not None:
        path = record.image_path(image["sha256"])
        image["path"] = None if path is None else str(path)
    return row


def author(payload: Mapping[str, Any]) -> Author:
    """The public `Author` of a wire author."""

    return Author(payload["name"], color=payload["color"], kind=payload["kind"])


def _mark(
    selection: Mapping[str, Any],
    image: bytes | None,
    code: Callable[[str], str | None],
) -> Mark:
    lines, gone = _lines(selection["target"], code)
    return Mark(
        id=selection["id"],
        label=selection["label"],
        author=author(selection["author"]),
        note=selection["note"],
        comments=tuple(
            Comment(
                id=comment["id"],
                author=author(comment["author"]),
                text=comment["text"],
                created_at=comment["createdAt"],
            )
            for comment in selection["comments"]
        ),
        cells=tuple(selection["target"]["cellIds"]),
        text=selection["target"].get("text"),
        target=copy.deepcopy(selection["target"]),
        lines=lines,
        at=_at(selection["anchor"]),
        output=selection.get("output"),
        part=selection.get("part"),
        dom_hint=copy.deepcopy(selection.get("domHint")),
        description=copy.deepcopy(selection["description"]),
        image=image
        if image is None or isinstance(image, PngBytes)
        else PngBytes(image),
        unavailable=gone
        or (
            selection["snapshot"].get("error") or "The browser could not capture it."
            if selection["snapshot"]["status"] == "failed"
            else None
        ),
        acknowledged_at=selection.get("acknowledgedAt"),
        created_at=selection["createdAt"],
    )


def _lines(
    target: Mapping[str, Any], code: Callable[[str], str | None]
) -> tuple[tuple[int, int] | None, str | None]:
    """Where a code target's lines are now, and why it is unavailable when they are gone."""

    if target["kind"] != "code":
        return None, None
    current = code(target["cellIds"][0])
    if current is None:
        return None, "Its cell is gone."
    lines = target.get("lines")
    if lines is None:
        return (1, current.count("\n") + 1), None
    found = follow_lines(current, lines)
    return found, None if found else "The selected lines are gone from the cell's code."


def _at(
    anchor: Mapping[str, Any],
) -> tuple[float, float] | tuple[float, float, float, float]:
    if anchor["kind"] == "point":
        return (anchor["x"], anchor["y"])
    return (anchor["x"], anchor["y"], anchor["width"], anchor["height"])


def _selection_request(mark: Mark, requests: OpenRequests) -> Request:
    opened = requests.opened[mark.id]
    return Request(
        id=mark.id,
        channel="selection",
        label=mark.label,
        note=mark.note,
        author=mark.author,
        cells=mark.cells,
        etags=etags(opened, mark.cells),
        opened_at=opened.opened_at,
        opening=opened.opening,
        mark=mark,
    )


def _chat_request(chat: OpenRequest) -> Request:
    return Request(
        id=chat.id,
        channel="chat",
        label=None,
        note=chat.note,
        author=None if chat.author is None else Author(chat.author.name, kind="person"),
        cells=chat.cell_ids,
        etags=etags(chat),
        opened_at=chat.opened_at,
        opening=chat.opening,
    )
