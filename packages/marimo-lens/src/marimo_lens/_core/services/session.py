"""Apply changes under the runtime lock, then publish the committed state.

Opening or resolving a request first catches up with the host outside the lock.
A failed publication leaves the committed state in place.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any

from ..bounds import MAX_CHAT_REQUESTS, utcnow
from ..context.policy import Policy
from ..errors import (
    LensError,
    Rejection,
    runtime_unavailable,
)
from ..identity import named_person
from ..ports import IntentSource, NotebookReads
from ..record.build import OpenRequest
from ..record.lines import RecordActor, Standing, event_id
from ..record.resolved import AskingDocument
from ..request import Mark, Request
from ..schema.selection import (
    ANALYST,
    Author,
    Comment,
    ImageAction,
    Selection,
    SelectionInput,
)
from ..selection.state import (
    SelectionState,
    acknowledge_mark,
    activate_selection,
    add_mark,
    comment_selection,
    put_selection,
    remove_selection,
    reopen_selection,
)
from .reads import SessionReads
from .recording import Followed, Recording, Resolved
from .runtime import LensRuntime
from .updates import Updates

MAX_REQUEST_CELLS = 16


@dataclass(frozen=True, slots=True)
class Resolution:
    """What one resolve() closed. `selections` feed the receipt event."""

    revision: int
    resolved_at: str
    summary: str
    selections: tuple[Selection, ...]
    chats: tuple[str, ...]


class LensSession(SessionReads):
    """One Lens's selections and requests in its notebook runtime.

    The resolved requests follow the record and the notebook, so the session
    publishes them when a view prepares, when a request resolves, when a
    receipt is marked read, when a person's standing changes, and on refresh.
    `publish_work` takes an opening and its request when an agent reads the
    request's brief, and None in place of the request once that opening
    closes. `clock` stamps the times requests open and resolve.
    """

    __slots__ = ("__weakref__", "_author", "_clock", "_owner", "_unwatch")

    def __init__(
        self,
        runtime: LensRuntime,
        notebook: NotebookReads,
        *,
        owner: str,
        publish: Callable[[dict[str, Any]], None],
        publish_requests: Callable[[list[dict[str, Any]]], None],
        publish_cell_names: Callable[[dict[str, str | None]], None] = lambda _names: (
            None
        ),
        publish_work: Callable[
            [str, Request | None], None
        ] = lambda _opening, _request: None,
        publish_record: Callable[[], None] = lambda: None,
        analyst: RecordActor,
        clock: Callable[[], str] | None = None,
        intent: Sequence[IntentSource] = (),
        policy: Policy | None = None,
        record_images: bool = True,
    ) -> None:
        updates = Updates(
            runtime,
            notebook,
            Recording(runtime.store, ids=runtime.ids, images=record_images),
            publish=publish,
            publish_requests=publish_requests,
            publish_cell_names=publish_cell_names,
            publish_work=publish_work,
            publish_record=publish_record,
        )
        super().__init__(updates, analyst=analyst, intent=intent, policy=policy)
        self._author = ANALYST.model_copy(update={"name": analyst.name})
        self._clock = utcnow if clock is None else clock
        self._owner = owner
        # The record and the notebook change without this Lens, so the
        # resolved requests and receipts follow each change the runtime settles.
        settled = weakref.WeakMethod(self._settled)

        def on_settle() -> None:
            method = settled()
            if method is not None:
                method()

        self._unwatch = runtime.watch(on_settle)

    def _settled(self) -> None:
        with self._runtime.locked():
            if not self._closed:
                self._updates.send_projections()

    def record_images(self, keep: bool) -> None:
        """Keep the PNG of each selection resolved from now on in the record, or none."""

        with self._locked():
            self._recording.images = keep

    def stop_writing(self) -> None:
        """Write nothing more to disk in this runtime, and keep every line in memory."""

        self._require_open()
        self._runtime.stop_writing()
        with self._runtime.locked():
            self._updates.send_projections()

    def prepare(self) -> None:
        with self._locked():
            next_label = self._runtime.next_label()
            if next_label != self._state.next_label:
                self._state = replace(self._state, next_label=next_label)
                self._updates.send(self._state)
            self._updates.send_projections()

    def read_reply(self, opening: str) -> None:
        """Record that the analyst read the receipt of `opening`'s resolution."""

        with self._locked():
            self._recording.read_reply(
                opening,
                by=self._analyst,
                at=self._clock(),
            )
            self._updates.send_projections()

    def propose_standing(
        self,
        request: str,
        standing: Standing,
        *,
        by: RecordActor,
        quote: str,
    ) -> None:
        """Keep an agent's proposal of a recorded request's standing for the analyst.

        `request` is the recorded request's ID or label.
        """

        with self._agent_change():
            self._recording.propose_standing(
                request,
                standing,
                by=by,
                quote=quote,
                at=self._clock(),
            )
            # A proposal keeps its request in the analyst's Now tab.
            self._updates.send_projections()

    def set_standing(
        self, request_id: str, opening: str, standing: Standing | None
    ) -> None:
        """Record the analyst's word on whether they still want a resolved request."""

        with self._locked():
            self._recording.set_standing(
                request_id,
                opening,
                standing,
                by=self._analyst,
                at=self._clock(),
            )
            self._updates.send_projections()

    def put_selection(
        self,
        selection: SelectionInput,
        *,
        image_action: ImageAction,
        expected_revision: int,
        image: bytes | bytearray | memoryview | None,
        commit: bool = False,
    ) -> tuple[SelectionState, Selection]:
        """Create or change a selection, and with `commit` record its request and send it to an agent.

        The analyst commits a selection request when they save its note. Until
        then the selection is a drawing that no record keeps.
        """

        if self._runtime.requests.get(selection.id) is None:
            # A new selection opens a request, whose baseline must hold an
            # agent's change that is still on its way back on the stream.
            self._runtime.catch_up()
        with self._locked():
            upcoming = self._runtime.next_label()
            recorded = self._runtime.recorded_label(selection.id)
            next_state, committed = put_selection(
                replace(self._state, next_label=recorded or upcoming),
                selection,
                image_action=image_action,
                expected_revision=expected_revision,
                image=image,
                author=self._author,
            )
            # A selection the record opened keeps its label, and the next
            # label still follows every label given out.
            next_state = replace(
                next_state, next_label=max(next_state.next_label, upcoming)
            )
            self._commit(next_state)
            self._keep(committed.id, saved=commit)
        if commit:
            self._send_to_agent(committed.id, again=False)
        return next_state, committed

    def activate_selection(
        self, selection_id: str, *, expected_revision: int
    ) -> SelectionState:
        with self._locked():
            next_state = activate_selection(
                self._state, selection_id, expected_revision=expected_revision
            )
            self._commit(next_state)
            return next_state

    def delete_selection(
        self, selection_id: str, *, expected_revision: int
    ) -> SelectionState:
        with self._locked():
            next_state, _removed = remove_selection(
                self._state, selection_id, expected_revision=expected_revision
            )
            self._commit(next_state)
            return next_state

    def acknowledge_mark(
        self, selection_id: str, *, expected_revision: int
    ) -> SelectionState:
        with self._locked():
            acknowledged_at = self._clock()
            next_state = acknowledge_mark(
                self._state,
                selection_id,
                expected_revision=expected_revision,
                acknowledged_at=acknowledged_at,
            )
            mark = next_state.record(selection_id)
            if next_state is not self._state and mark:
                self._recording.acknowledge_mark(
                    mark,
                    by=self._analyst,
                    at=acknowledged_at,
                )
            self._commit(next_state)
            return next_state

    def reopen_selection(
        self,
        selection_id: str,
        *,
        opening: str,
        document: AskingDocument,
        expected_revision: int,
    ) -> SelectionState:
        """Reopen the resolved or interrupted selection identified by `opening`."""

        self._runtime.catch_up()
        with self._locked():
            holder = self._runtime.requests.get(selection_id)
            if holder is not None and holder.owner != self._owner:
                raise Rejection(
                    "selection_already_open",
                    "Another Lens holds this selection open.",
                )
            try:
                selection = self._recording.reopen(
                    selection_id,
                    opening,
                    self._notebook,
                    opened_at=self._clock(),
                    author=self._author,
                    document=document,
                )
            except ValueError as error:
                raise Rejection("resolution_not_found", str(error)) from error
            next_state = reopen_selection(
                self._state, selection, expected_revision=expected_revision
            )
            self._commit(next_state)
            self._keep(selection_id, saved=True)
        self._send_to_agent(selection_id, again=True)
        return next_state

    def _send_to_agent(self, selection_id: str, *, again: bool) -> None:
        # A watcher can change or close the request while the runtime writes.
        with self._runtime.locked():
            record = self._state.record(selection_id)
            if record is None or record.selection.author.kind != "person":
                return
            message = self._updates.outgoing(record.selection)
        self._updates.send_to_agent(message, again=again)

    def choose_agent(self, agent_id: str | None) -> None:
        """Send committed requests to `agent_id` while it is connected, or let Lens pick."""

        self._require_open()
        outbox = self._runtime.outbox
        if outbox is None:
            raise Rejection(
                "agents_unavailable", "This Lens cannot send requests to agents."
            )
        outbox.choose(agent_id)

    def add_mark(
        self,
        cell_id: str,
        note: str,
        *,
        anchor: dict[str, Any],
        author: Author,
        text: str | None = None,
        document: AskingDocument | None = None,
    ) -> Mark:
        """Add an agent's mark on a cell's output, or the element showing `text`, and return it.

        The mark belongs to the view `document` shows. With None it names
        no browser document, so every view that renders the cell shows it. The
        first document to capture it settles it.
        """

        with self._agent_change():
            self.require_cell(cell_id)
            cell = self._notebook.notebook([cell_id]).notebook_cells().get(cell_id)
            mark = Selection.model_validate(
                {
                    "id": f"mark-{self._runtime.ids(12)}",
                    # A placeholder. The state gives a new mark the next label.
                    "label": "S1",
                    "note": note,
                    "target": {"kind": "notebook", "cellIds": [cell_id]}
                    | ({} if text is None else {"text": text})
                    | ({} if document is None else document),
                    "createdAt": self._clock(),
                    "anchor": anchor,
                    # The widget labels a plain output by its cell's name, else its ID.
                    "description": {
                        "label": text
                        or (cell.name if cell is not None else None)
                        or f"Cell {cell_id}"
                    },
                    "snapshot": {"status": "pending"},
                    "author": author.model_dump(by_alias=True),
                }
            )
            # Labels are unique across every Lens of the runtime.
            labeled = replace(self._state, next_label=self._runtime.next_label())
            self._commit(add_mark(labeled, mark))
            return self._open_requests().marks()[mark.id]

    def comment(self, selection_id: str, text: str, *, author: Author) -> Mark:
        """Add a comment to an open mark and return the mark."""

        with self._agent_change():
            comment = Comment(
                id=f"comment-{self._runtime.ids(12)}",
                author=author,
                text=text,
                created_at=self._clock(),
            )
            self._commit(comment_selection(self._state, selection_id, comment))
            return self._open_requests().marks()[selection_id]

    def remove_mark(self, selection_id: str) -> None:
        """Remove an agent's mark. The analyst's marks close by resolving."""

        with self._locked():
            record = self._state.record(selection_id)
            if record is None:
                raise LensError(
                    "mark_not_found",
                    "The mark is no longer open. Read lens.marks again.",
                    revision=self._state.revision,
                )
            if record.selection.author.kind != "agent":
                raise LensError(
                    "mark_is_request",
                    f"{record.selection.label} is the analyst's selection. "
                    "Resolve it with lens.resolve() instead.",
                    revision=self._state.revision,
                )
            state, _removed = remove_selection(
                self._state, selection_id, expected_revision=self._state.revision
            )
            self._commit(state)

    @contextmanager
    def _agent_change(self) -> Generator[None, None, None]:
        """Agent calls surface the same refusal as a browser command, through LensError."""

        with self._locked():
            try:
                yield
            except Rejection as error:
                raise LensError(
                    error.code, str(error), revision=self._state.revision
                ) from None

    def open_request(
        self,
        note: str,
        cell_ids: tuple[str, ...],
        *,
        request_id: str | None = None,
        requester: str | None = None,
    ) -> str:
        """Open a chat request, with a new `chat-` ID unless `request_id` names one.

        `requester` is the name of the person who asked, the analyst by default.
        """

        # Changes made before the request opened are none of its own.
        self._runtime.catch_up()
        with self._locked():
            revision = self._state.revision
            notebook = self._notebook.notebook(cell_ids)
            if cell_ids and not notebook.available:
                raise runtime_unavailable(revision)
            self._require_cells(cell_ids, notebook)
            requests = self._runtime.requests
            open_chats = requests.chats()
            if len(open_chats) >= MAX_CHAT_REQUESTS:
                raise LensError(
                    "request_limit_reached",
                    f"Lens keeps up to {MAX_CHAT_REQUESTS} open chat requests. "
                    "Resolve one before opening another.",
                    revision=revision,
                )
            self._runtime.settle()
            request = OpenRequest(
                id=f"chat-{self._runtime.ids(12)}"
                if request_id is None
                else request_id,
                channel="chat",
                opened_at=self._clock(),
                baseline=self._runtime.document,
                opening=event_id(self._runtime.ids),
                unfollowed=self._runtime.unfollowed,
                note=note,
                cell_ids=cell_ids,
                author=self._analyst
                if requester is None
                else named_person(requester, analyst=self._analyst),
            )
            requests.add(request)
            self._runtime.keep(request.id, at=request.opened_at)
            self._start_work(self._open_requests().requests()[request.id], notebook)
            return request.id

    def resolve(
        self,
        request_ids: tuple[str, ...],
        *,
        expected_revision: int,
        summary: str,
        resolved_by: RecordActor,
        undoes: tuple[str, ...] = (),
    ) -> Resolution:
        """Record the reply before closing any of its requests.

        `undoes` names the reversals the requester agreed to. The record
        checks them against the rule for acting before accepting the reply.
        """

        # An agent's edit moments ago may not be back on the stream yet.
        self._runtime.catch_up()
        with self._locked():
            # Edits made before the resolution are no edits of what it changed.
            self._runtime.settle()
            next_state, resolving = self._recording.prepare_resolution(
                self._open_requests(),
                request_ids,
                notebook=self._notebook,
                expected_revision=expected_revision,
                undoes=undoes,
            )
            resolved_at = self._clock()
            self._recording.resolve(
                resolving,
                followed=Followed(
                    self._runtime.document,
                    self._runtime.unfollowed,
                    self._runtime.kernel,
                ),
                resolved=Resolved(
                    resolved_at, resolved_by, next_state.revision, summary
                ),
            )
            self._runtime.cover([item.request for item in resolving])
            self._updates.end_work(self._runtime.requests.close(request_ids).values())
            if next_state is not self._state:
                self._commit(next_state)
            self._updates.send_projections()
            return Resolution(
                revision=next_state.revision,
                resolved_at=resolved_at,
                summary=summary,
                selections=tuple(
                    item.selection.selection for item in resolving if item.selection
                ),
                chats=tuple(
                    item.request.id for item in resolving if item.selection is None
                ),
            )

    def close(self) -> None:
        with self._runtime.locked():
            if self._closed:
                return
            self._closed = True
            self._unwatch()
            self._runtime.requests.release(self._owner)
            self._state = SelectionState(
                revision=self._state.revision, next_label=self._state.next_label
            )

    def _commit(self, state: SelectionState) -> None:
        """Make `state` authoritative, keep requests in step, then publish it.

        The baseline of a new or reopened selection is read before anything
        changes.
        """

        requests = self._runtime.requests
        opening = requests.unopened(record.id for record in state.request_records())
        if opening:
            # Changes made before a request opened are none of its own.
            self._runtime.settle()
        self._state = state
        self._runtime.take_labels(state.next_label)
        released = requests.sync_selections(
            self._owner,
            {record.id: self._analyst for record in state.request_records()},
            opened_at={
                record.id: record.selection.created_at
                for record in state.request_records()
            },
            baseline=self._runtime.document,
            unfollowed=self._runtime.unfollowed,
        )
        self._updates.end_work(released)
        self._updates.send(state)

    def _keep(self, selection_id: str, *, saved: bool) -> None:
        """Record a selection request as it is now, once the analyst has `saved` it."""

        request = self._runtime.requests.get(selection_id)
        record = self._state.record(selection_id)
        if request is None or record is None:
            return
        if saved or request.recorded is not None:
            self._runtime.keep(selection_id, at=self._clock(), selection=record.payload)

    def payload(self) -> dict[str, Any]:
        """Return the browser state, each request's selection with the ID of its opening."""

        return self._updates.payload(self._state)
