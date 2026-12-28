"""Write replies, reads and standings and restore selections under the runtime lock."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..bounds import parse_timestamp
from ..checks import check_record
from ..context.build import OpenRequests, RecordView
from ..errors import LensError, Rejection, revision_conflict
from ..identity import agent
from ..notebook.document import Document
from ..notebook.snapshot import RuntimeSnapshot
from ..ports import Ids, NotebookReads, has_image
from ..record import standing as standings
from ..record.build import OpenRequest, build_resolved
from ..record.lines import (
    READ_SCHEMA,
    ProposalLine,
    ReadLine,
    RecordActor,
    ResolvedLine,
    Standing,
    StandingLine,
    Undone,
    event_id,
)
from ..record.read import RecordRead, interrupted
from ..record.resolved import (
    AskingDocument,
    reopened_selection,
    request_rows,
    resumed_selection,
)
from ..record.rule import Asking, settle
from ..schema.selection import Author, Selection
from ..selection.state import SelectionRecord, SelectionState, resolve_selections
from ..types import Diagnostic
from .store import RecordStore


@dataclass(frozen=True, slots=True)
class Resolving:
    """One opening a resolution closes, with its selection when a person made one."""

    request: OpenRequest
    selection: SelectionRecord | None
    undoes: tuple[Undone, ...] = ()


@dataclass(frozen=True, slots=True)
class Followed:
    """The notebook as the runtime follows it when a resolution is written."""

    document: Document | None
    unfollowed: str | None
    kernel: str


@dataclass(frozen=True, slots=True)
class Resolved:
    """What one resolution says about each request it closes."""

    at: str
    by: RecordActor | None
    revision: int
    summary: str | None


class Recording:
    """What one Lens writes to and reads from the runtime's record.

    `images` keeps the annotated PNG of each selection it resolves from now on.
    """

    __slots__ = ("_ids", "images", "store")

    def __init__(self, store: RecordStore, *, ids: Ids, images: bool) -> None:
        self.store = store
        self.images = images
        self._ids = ids

    def read_reply(self, opening: str, *, by: RecordActor, at: str) -> None:
        read = self.store.journal.read()
        line = _resolution(read.resolved, opening)
        if line is None:
            raise Rejection(
                "resolution_not_found", "The record holds no such resolution."
            )
        if mark := self._read_line(line, read, by, at):
            self._keep(mark)

    def _read_line(
        self, line: ResolvedLine, read: RecordRead, by: RecordActor, at: str
    ) -> ReadLine | None:
        if any(
            prev.request == line.request and prev.resolution == line.id
            for prev in read.reads
        ):
            return None
        return ReadLine.model_validate(
            {
                "schema": READ_SCHEMA,
                "id": event_id(self._ids),
                "subject": "reply",
                "request": line.request,
                "resolution": line.id,
                "by": by,
                "at": at,
            }
        )

    def propose_standing(
        self,
        request: str,
        standing: Standing,
        *,
        by: RecordActor,
        quote: str,
        at: str,
    ) -> None:
        self._keep(
            standings.propose(
                self.store.journal.read(),
                request,
                standing,
                by=by,
                quote=quote,
                at=at,
                event=event_id(self._ids),
            )
        )

    def set_standing(
        self,
        request_id: str,
        opening: str,
        standing: Standing | None,
        *,
        by: RecordActor,
        at: str,
    ) -> None:
        read = self.store.journal.read()
        answer = standings.stand(
            read, request_id, standing, by=by, at=at, event=event_id(self._ids)
        )
        # Match the sheet's resolution order, including equal timestamps.
        line = max(
            (item for item in reversed(read.resolved) if item.request == request_id),
            key=lambda item: parse_timestamp(item.at),
        )
        if line.opening != opening:
            raise Rejection(
                "resolution_not_found",
                "The reply changed. Read the latest reply before answering.",
            )
        mark = self._read_line(line, read, by, at)
        self.store.journal.accept([answer, mark] if mark else [answer])

    def acknowledge_mark(
        self, mark: SelectionRecord, *, by: RecordActor, at: str
    ) -> None:
        selection = mark.selection
        self._keep(
            ReadLine.model_validate(
                {
                    "schema": READ_SCHEMA,
                    "id": event_id(self._ids),
                    "subject": "mark",
                    "request": selection.id,
                    "label": selection.label,
                    "note": selection.note or None,
                    "author": agent(selection.author.name),
                    "cells": tuple(selection.target.cell_ids),
                    "by": by,
                    "at": at,
                }
            )
        )

    def reopen(
        self,
        request_id: str,
        opening: str,
        notebook: NotebookReads,
        *,
        opened_at: str,
        author: Author,
        document: AskingDocument,
    ) -> Selection:
        read = self.store.journal.read()
        line = _resolution(read.resolved, opening)
        if (
            line is not None
            and line.request == request_id
            and line.channel == "selection"
        ):
            snapshot = notebook.notebook([cell.cell_id for cell in line.trace.cells])
            return reopened_selection(
                line,
                self.store.status(read, snapshot).trace(line),
                opened_at=opened_at,
                author=author,
                document=document,
            )
        for held in interrupted(read):
            if (
                held.opening == opening
                and held.request == request_id
                and held.channel == "selection"
            ):
                return resumed_selection(
                    held,
                    frozenset(cell.id for cell in notebook.notebook().cells),
                    opened_at=opened_at,
                    author=author,
                    document=document,
                )
        raise Rejection(
            "resolution_not_found", "The record holds no such selection opening."
        )

    def image(self, sha256: str) -> bytes | None:
        return self.store.journal.image(sha256)

    def prepare_resolution(
        self,
        opened: OpenRequests,
        request_ids: Sequence[str],
        *,
        notebook: NotebookReads,
        expected_revision: int,
        undoes: Sequence[str],
    ) -> tuple[SelectionState, list[Resolving]]:
        """Check the opening and reversal rules before changing any live state."""

        current = opened.state
        chats = {chat.id: chat for chat in opened.chats}
        selected = [key for key in request_ids if key not in chats]
        for key in selected:
            if key not in opened.opened:
                raise LensError(
                    "request_not_found",
                    f"Lens has no open request {key!r}.",
                    revision=current.revision,
                )
        if selected and current.revision != expected_revision:
            raise revision_conflict(expected_revision, current.revision)
        status = self.view(notebook.notebook(opened.cell_ids())).status
        settlement = settle(
            [row for _line, row in status.requests()],
            status.cells,
            [item for item in asking(opened) if item.id in request_ids],
            undoes,
        )
        if refusal := settlement.refusal:
            raise LensError(refusal.code, refusal.message, revision=current.revision)
        undone = dict(settlement.undone)
        state, removed = (
            resolve_selections(current, selected) if selected else (current, ())
        )
        return state, [
            *(
                Resolving(opened.opened[record.id], record, undone.get(record.id, ()))
                for record in removed
            ),
            *(
                Resolving(chats[key], None, undone.get(key, ()))
                for key in request_ids
                if key in chats
            ),
        ]

    def resolve(
        self,
        resolving: Sequence[Resolving],
        *,
        followed: Followed,
        resolved: Resolved,
    ) -> None:
        """Write one line per request, as a unit, before any of them closes.

        Raises:
            JournalFull: The journal refused the lines, and kept none.
        """

        images = self.images
        written = [
            build_resolved(
                replace(item.request, baseline=item.request.start),
                followed.document,
                unfollowed=followed.unfollowed,
                selection=None if item.selection is None else item.selection.payload,
                image=item.selection.image
                if images and item.selection is not None
                else None,
                kernel=followed.kernel,
                resolved_at=resolved.at,
                resolved_by=resolved.by,
                revision=resolved.revision,
                summary=resolved.summary,
                undoes=item.undoes,
                shape=self.store.shape,
                ids=self._ids,
            )
            for item in resolving
        ]
        self.store.journal.accept(
            [line for item in written for line in item.lines],
            codes={
                address: text
                for item in written
                for address, text in item.codes.items()
            },
            images={
                item.selection.image.sha256: item.selection.image.data
                for item in resolving
                if images
                and item.selection is not None
                and item.selection.image is not None
            },
        )

    def view(self, snapshot: RuntimeSnapshot) -> RecordView:
        read = self.store.journal.read()
        return RecordView(
            status=self.store.status(read, snapshot),
            image_path=self.store.journal.image_path,
            coverage="unreadable"
            if read.error is not None
            else "partial"
            if read.truncated
            else "complete",
        )

    def requests(
        self, notebook: NotebookReads, *, kernel: str, opened: Sequence[OpenRequest]
    ) -> list[dict[str, Any]]:
        read = self.store.journal.read()
        snapshot = notebook.notebook()
        return request_rows(
            self.store.status(read, snapshot),
            read,
            kernel=kernel,
            notebook=snapshot,
            opened=opened,
        )

    def diagnostics(
        self, snapshot: RuntimeSnapshot, asking: Sequence[Asking] = ()
    ) -> list[Diagnostic]:
        journal = self.store.journal
        read = journal.read()
        return check_record(
            read,
            self.store.status(read, snapshot),
            has_image=lambda sha256: has_image(journal, sha256),
            asking=asking,
        )

    def _keep(self, line: StandingLine | ProposalLine | ReadLine) -> None:
        self.store.journal.accept([line])


def _resolution(lines: Sequence[ResolvedLine], opening: str) -> ResolvedLine | None:
    """The resolution of `opening`, which names one receipt."""

    return next((line for line in lines if line.opening == opening), None)


def asking(requests: OpenRequests) -> list[Asking]:
    """Each open request as the rule for acting reads it."""

    opened = [
        *requests.chats,
        *(
            requests.opened[selection["id"]]
            for selection in requests.selections
            if selection["id"] in requests.opened
        ),
    ]
    found: list[Asking] = []
    for request in opened:
        brief = requests.brief_request(request.id)
        if brief is None:
            continue
        found.append(
            Asking(
                id=request.id,
                title=brief.label or brief.id,
                requester=brief.author,
                baseline=None
                if request.baseline is None
                else {
                    cell_id: cell.code
                    for cell_id, cell in request.baseline.cells.items()
                },
            )
        )
    return found
