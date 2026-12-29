"""Hold what a notebook runtime keeps beside its Lens.

A notebook runtime is one marimo kernel. It holds the open requests, the
label sequence, the record, and the host document Lens follows, and one lock
orders every operation that reads and changes them together.

The runtime learns each change to the document as it happens, and
`RequestLedger.serving()` says from its `Cause` and its cell which open
requests it counts for. The resolution of each of those records it, and the requests open beside
them stop counting it on cells they had not changed themselves. A change that
counts for no request, because the notebook file made it or none is open,
waits as an edit. Edits wait until a moment that means something: a run
completes, a request opens or resolves, or following ends. A save is no such
moment, since marimo's autosave saves about once a second while someone types.

Then the record takes one edit line per code run, and one for the file, with
the edits to cells that hold a recorded change or that its code moved into.
Every other edit is dropped, since it can alter nothing the record says. While
no recorded change exists, no edit waits at all.

No network or journal IO runs under the lock on the follower's behalf.
`catch_up()` reads the host before it takes the lock, and the edits a
settling moment takes wait in `_pending` until the outermost `locked()`
block ends. One writer then reads the record, appends the edits it needs, and
announces the settle.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..bounds import utcnow
from ..identity import FILE
from ..identity import agent as agent_actor
from ..notebook.document import (
    CellChange,
    Document,
    document_changes,
    merge_changes,
    with_code,
)
from ..ports import (
    UNKNOWN_CAUSE,
    Analyzed,
    Cause,
    DocumentChanged,
    Ids,
    Journal,
    JournalFull,
    Lost,
    NotebookEvent,
    NotebookStream,
    OpenStream,
    Reset,
    RunCompleted,
)
from ..record.build import OpenRequest, build_closed, build_opened
from ..record.lines import DELIVERY_SCHEMA, DeliveryLine, RecordActor, Written, event_id
from ..record.read import interrupted
from ..record.requests import RequestLedger
from .continuity import Continuity, Observation
from .outbox import Delivery, Outbox, Outgoing
from .store import LABEL, RecordStore, Uncovered

_LOGGER = logging.getLogger(__name__)

CATCH_UP_SECONDS = 2.0


@dataclass(slots=True)
class _Edit:
    """The changes of one cause waiting for an edit line, since the last one."""

    before: Document
    started_at: str
    at: str
    changes: dict[str, CellChange] = field(default_factory=dict)


class LensRuntime:
    """The open requests, labels, record, and followed document of one runtime.

    `kernel` tags the record lines this runtime writes, because marimo
    assigns cell IDs by position when it loads a notebook and only lines from
    this runtime can trust their cell IDs. `document` is the host document
    as Lens last followed it, or None while Lens cannot follow it, for
    `unfollowed`. `store` holds the record from the runtime's start to its end.
    """

    __slots__ = (
        "__weakref__",
        "_announcing",
        "_arrived",
        "_continuity",
        "_edits",
        "_following",
        "_held",
        "_next_label",
        "_pending",
        "_stream",
        "_stream_generation",
        "_watchers",
        "_writing",
        "analyst",
        "ids",
        "kernel",
        "lock",
        "outbox",
        "requests",
        "store",
    )

    def __init__(self, *, analyst: RecordActor, ids: Ids, journal: Journal) -> None:
        self.analyst = analyst
        self.ids = ids
        self.kernel = ids(16)
        self.store = RecordStore(journal, kernel=self.kernel)
        self.lock = threading.RLock()
        # How deep this thread holds `lock` through `locked()`.
        self._held = threading.local()
        self._writing = threading.Lock()
        self._pending: list[Written | Uncovered] = []
        self._continuity = Continuity()
        self._arrived = threading.Condition()
        self._announcing = False
        self.requests = RequestLedger(ids=ids, on_release=self._abandon)
        self._edits: dict[Cause, _Edit] = {}
        self._stream: NotebookStream | None = None
        self._stream_generation = 0
        self._following: set[str] = set()
        self._watchers: list[Callable[[], None]] = []
        self._next_label = 1
        # The requests the analyst commits, on their way to an agent. The
        # first Lens of a runtime that can message agents opens it.
        self.outbox: Outbox | None = None

    @contextlib.contextmanager
    def locked(self) -> Generator[None]:
        """Hold `lock`, then write what waits once the outermost holder leaves."""

        depth = getattr(self._held, "depth", 0)
        try:
            with self.lock:
                self._held.depth = depth + 1
                try:
                    yield
                finally:
                    self._held.depth = depth
        finally:
            if depth == 0:
                self._release()

    def _release(self) -> None:
        """Append what waits in order, then tell the watchers."""

        with self._writing:
            with self.lock:
                pending, self._pending = self._pending, []
                announcing, self._announcing = self._announcing, False
            for waiting in pending:
                written = waiting
                if isinstance(waiting, Uncovered):
                    read = self.store.journal.read()
                    with self.lock:
                        written = self.store.edit(read, waiting, ids=self.ids)
                if not isinstance(written, Written):
                    continue
                try:
                    self.store.journal.accept(written.lines, codes=written.codes)
                except JournalFull:
                    _LOGGER.warning("Lens could not keep a line: the record is full")
        if announcing:
            self._announce()

    def follow(self, owner: str, open_stream: OpenStream) -> None:
        """Follow the notebook while `owner` or another Lens wants it.

        The first Lens opens the stream, and the last one to leave stops it.
        A composition root calls `end()` when the process exits.
        """

        with self.locked():
            if self._stream is None:
                generation = self._stream_generation
                self._continuity = self._continuity.followed()

                def deliver(event: NotebookEvent) -> None:
                    with self.locked():
                        if self._stream_generation == generation:
                            self.take(event)

                self._stream = open_stream(deliver)
            # An owner whose stream failed to open would keep the next one running.
            self._following.add(owner)

    def unfollow(self, owner: str) -> None:
        with self.locked():
            self._following.discard(owner)
            if self._following or self._stream is None:
                return
            stream, self._stream = self._stream, None
            self._stream_generation += 1
            self.settle()
        stream.stop()

    def end(self) -> None:
        """Write what waits when the runtime ends."""

        with self.locked():
            self.settle()
            # The requests stay open in the record, so the next kernel shows
            # them as interrupted. Closing the Lens after this closes none.
            self._abandon(self.requests.open(), closing=False)
            self.requests = RequestLedger(ids=self.ids)
            outbox, self.outbox = self.outbox, None
        if outbox is not None:
            outbox.stop()

    def message(self, open_outbox: Callable[[LensRuntime], Outbox]) -> Outbox:
        """Return this runtime's outbox, opening it with `open_outbox` the first time."""

        with self.lock:
            if self.outbox is None:
                self.outbox = open_outbox(self)
            return self.outbox

    def is_open(self, request_id: str) -> bool:
        """Whether `request_id` is an open request now."""

        with self.lock:
            return self.requests.get(request_id) is not None

    def deliver(self, carried: tuple[Outgoing, ...], delivery: Delivery) -> None:
        """Record one send to an agent, one line per opening it carried."""

        agent = delivery.agent
        if agent is None or delivery.at is None or delivery.state == "waiting":
            return
        recipient = agent_actor(agent.name, agent_id=agent.id)
        lines = tuple(
            DeliveryLine.model_validate(
                {
                    "schema": DELIVERY_SCHEMA,
                    "id": event_id(self.ids),
                    "request": request.id,
                    "opening": request.opening,
                    "agent": recipient,
                    "outcome": delivery.state,
                    "messageId": delivery.message_id,
                    "error": delivery.error,
                    "at": delivery.at,
                }
            )
            for request in carried
        )
        with self.locked():
            self._pending.append(Written(lines))

    def holds_changes(self) -> bool:
        """Whether the record holds a change that an edit could undo."""

        with self.locked():
            return bool(self.store.held(self.store.journal.read()))

    def watch(self, watcher: Callable[[], None]) -> Callable[[], None]:
        """Call `watcher` when the record or the followed document settles."""

        with self.lock:
            self._watchers.append(watcher)

        def unwatch() -> None:
            with self.lock:
                if watcher in self._watchers:
                    self._watchers.remove(watcher)

        return unwatch

    @property
    def document(self) -> Document | None:
        return self._continuity.document

    @property
    def unfollowed(self) -> str | None:
        return self._continuity.unavailable

    def take(self, event: NotebookEvent) -> None:
        """Take one event from the notebook stream."""

        match event:
            case DocumentChanged(document=document, cause=cause, at=at):
                self._document(document, at, cause, settled=False, source="live")
            case RunCompleted(document=document, at=at):
                self._document(document, at, UNKNOWN_CAUSE, settled=True, source="live")
            case Reset(document=document, at=at):
                self._document(
                    document, at, UNKNOWN_CAUSE, settled=False, source="reset"
                )
            case Analyzed(document=document):
                with self.locked():
                    self._continuity = self._continuity.analyzed(document)
            case Lost(reason=reason, restarted=restarted):
                self._lose(reason, restarted=restarted)

    def _document(
        self,
        document: Document,
        at: str,
        cause: Cause,
        *,
        settled: bool,
        source: Observation,
    ) -> None:
        """Apply one accepted observation, settling waiting edits at run boundaries."""

        with self.locked():
            previous = self._continuity
            before = previous.last
            observed = previous.observe(document, source)
            reshaped = False
            if observed is not previous:
                self._continuity = observed
                with self._arrived:
                    self._arrived.notify_all()
                # A reset older than a read keeps the read's document.
                document = observed.last or document
                changes = document_changes(before, document) if before else ()
                if (
                    before is not None
                    and changes
                    and (source == "reset" or not previous.live)
                ):
                    self._gap(before, changes, at)
                elif before is not None and changes:
                    unserved: list[CellChange] = []
                    for change in changes:
                        serving = self.requests.serving(cause, change.cell_id)
                        self._exclude(before, change, serving)
                        if not serving:
                            unserved.append(change)
                    if unserved:
                        self._take(before, unserved, at, cause)
                reshaped = before is not None and _outline(before) != _outline(document)
            if settled:
                self._flush()
                self._announcing = True
            elif reshaped:
                # A cell added, deleted, moved, or renamed changes what the
                # sheet names and which requests can reopen before any run.
                self._announcing = True

    def _gap(self, before: Document, changes: Sequence[CellChange], at: str) -> None:
        """Record the net changes the stream did not show live as their own edit.

        Lens cannot say who made them or when, so the line names no actor and
        no run, joins no other line, and no open request claims them.
        """

        self.settle()
        # A gap can overwrite a cell an open request had already edited.
        # Preserve that prefix once, then start every request after the gap.
        affected = {change.cell_id: change.after for change in changes}
        prefixes: dict[CellChange, list[OpenRequest]] = {}
        for request in self.requests.open():
            start = request.unresolved_start
            if start is None:
                continue
            for prior in document_changes(start, before):
                if prior.cell_id in affected:
                    prefixes.setdefault(prior, []).append(request)
            self.requests.exclude(request.id, affected)
        for prior, requests in prefixes.items():
            self._write(
                (prior,),
                with_code(before, {prior.cell_id: prior.before}),
                started_at=min(request.opened_at for request in requests),
                at=at,
                requests=requests,
            )
        self._write(changes, before, started_at=at, at=at)
        self._announcing = True

    def catch_up(self) -> None:
        """Take the host's document now, before a request opens or resolves.

        A change an agent made moments ago may not have come back on the
        stream yet. While the stream follows, it delivers the change with its
        cause, so the runtime waits for that before it takes the read as a
        change of unknown cause. While the stream is lost, it never showed the
        changes since its last document, so the read records them as a gap, as
        the next `Reset` would. The read reaches the host, so callers call this
        before they take `lock`.
        """

        stream = self._stream
        if stream is None:
            return
        prior = self._continuity
        try:
            document = stream.read_now()
        except Exception as error:  # noqa: BLE001 - keep following the live stream
            _LOGGER.debug("Lens could not read the notebook's host now: %s", error)
            document = None
        if document is None:
            with self.locked():
                if (
                    not prior.live
                    and prior.document is not None
                    and self._continuity is prior
                    and self._stream is stream
                ):
                    self._continuity = prior.lost(
                        "Lens could not refresh the disconnected notebook"
                    )
            return
        if self._delivered(document, since=prior):
            return
        with self.locked():
            # A Reset or Lost since the read makes this document stale.
            if self._continuity.epoch == prior.epoch and stream is self._stream:
                self._document(
                    document,
                    utcnow(),
                    UNKNOWN_CAUSE,
                    settled=False,
                    source="read",
                )

    def _delivered(self, document: Document, *, since: Continuity) -> bool:
        """Wait until the stream that follows `since` delivered `document`'s version itself."""

        wanted = document.version
        if wanted is None:
            return False

        def following() -> bool:
            # A lost stream delivers nothing more, and a new one counts anew.
            now = self._continuity
            return now.live and now.epoch == since.epoch

        def delivered() -> bool:
            last = self._continuity.last
            return (
                last is not None and last.version is not None and last.version >= wanted
            )

        with self._arrived:
            self._arrived.wait_for(
                lambda: delivered() or not following(), timeout=CATCH_UP_SECONDS
            )
        return following() and delivered()

    def _lose(self, reason: str, *, restarted: bool = False) -> None:
        """Lens cannot follow the document now, for reason."""

        with self.locked():
            self._continuity = self._continuity.lost(reason, restarted=restarted)
            with self._arrived:
                self._arrived.notify_all()

    def settle(self) -> None:
        """Hand the waiting unrequested changes to the writer. Callers hold `lock`."""

        if self._flush():
            self._announcing = True

    def _flush(self) -> bool:
        edits, self._edits = self._edits, {}
        wrote = False
        for cause, edit in edits.items():
            if edit.changes:
                self._write(
                    tuple(edit.changes.values()),
                    edit.before,
                    started_at=edit.started_at,
                    at=edit.at,
                    cause=cause,
                )
                wrote = True
        return wrote

    def _exclude(
        self,
        before: Document,
        change: CellChange,
        serving: Sequence[OpenRequest],
    ) -> None:
        """Keep a change out of the open requests it does not count for, all but `serving`.

        A request that had already changed the cell keeps it, since one
        before and after per cell cannot split the two changes.
        """

        counting = {request.id for request in serving}
        for request in self.requests.open():
            if request.id in counting:
                continue
            start = request.start
            if start is not None and _code_of(start, change.cell_id) == _code_of(
                before, change.cell_id
            ):
                self.requests.exclude(request.id, {change.cell_id: change.after})

    def cover(self, resolving: Sequence[OpenRequest]) -> None:
        """Note the cells these resolutions recorded for the requests open beside them.

        Callers hold `lock` and call this before the requests close.
        """

        document = self.document
        if document is None:
            return
        codes = {
            change.cell_id: change.after
            for request in resolving
            if (start := request.start) is not None
            for change in document_changes(start, document)
        }
        resolved = {request.id for request in resolving}
        for other in self.requests.open():
            if other.id not in resolved:
                self.requests.cover(other.id, codes)

    def _take(
        self,
        before: Document,
        changes: Sequence[CellChange],
        at: str,
        cause: Cause,
    ) -> None:
        if not self.store.follows_edits:
            return
        cells = {change.cell_id for change in changes}
        if any(
            other != cause and cells & edit.changes.keys()
            for other, edit in self._edits.items()
        ):
            # One line keeps one before and after per cell, so a waiting change
            # to these cells from another cause becomes its own line first.
            self.settle()
        edit = self._edits.get(cause)
        if edit is None:
            edit = self._edits[cause] = _Edit(before, at, at)
        edit.changes = merge_changes(edit.changes, tuple(changes))
        edit.at = at

    def keep(
        self,
        request_id: str,
        *,
        at: str,
        selection: Mapping[str, Any] | None = None,
    ) -> None:
        """Record an open request as it is at `at`. Callers hold `lock`.

        A request that says what its newest line says writes nothing.
        `selection` is a selection request's browser-shaped payload.
        """

        request = self.requests[request_id]
        line = build_opened(
            request, kernel=self.kernel, at=at, ids=self.ids, selection=selection
        )
        held = request.recorded
        if held is not None and line == held.model_copy(
            update={"id": line.id, "at": line.at}
        ):
            return
        self.requests.record(request_id, line)
        self._pending.append(Written((line,)))
        self._announcing = True

    def _abandon(
        self, requests: Sequence[OpenRequest], *, closing: bool = True
    ) -> None:
        """Record the changes of requests that closed without resolving.

        With `closing`, each request the record keeps also gets a closed
        line. Requests a kernel left open when it ended stay open in the record.
        """

        document = self.document
        wrote = False
        kept = [request for request in requests if request.recorded is not None]
        if closing and kept:
            at = utcnow()
            closed = tuple(
                build_closed(request, kernel=self.kernel, at=at, ids=self.ids)
                for request in kept
            )
            self._pending.append(Written(closed))
            wrote = True
        for request in requests:
            start = request.unresolved_start
            if document is None or start is None:
                continue
            changes = document_changes(start, document)
            if changes:
                self._write(
                    changes,
                    start,
                    started_at=request.opened_at,
                    at=utcnow(),
                    requests=(request,),
                )
                wrote = True
        if wrote:
            self._announcing = True

    def _write(
        self,
        changes: Sequence[CellChange],
        before: Document,
        *,
        started_at: str,
        at: str,
        requests: Sequence[OpenRequest] = (),
        cause: Cause = UNKNOWN_CAUSE,
    ) -> None:
        """Queue changes no resolution covers, naming those of `requests` that the record keeps."""

        after = self._continuity.last
        assert after is not None, "a change has a document it led to"
        edit = Uncovered(
            changes=tuple(changes),
            before=before,
            after=after,
            started_at=started_at,
            at=at,
            serving=tuple(
                request.id for request in requests if request.recorded is not None
            ),
            actor=FILE if cause.from_file else None,
            run=cause.run,
        )
        self._pending.append(edit)

    def _announce(self) -> None:
        for watcher in tuple(self._watchers):
            try:
                watcher()
            except Exception:
                _LOGGER.exception("A Lens could not follow the notebook's change")

    def stop_writing(self) -> None:
        """Keep the record in memory from now on, starting from the lines it holds.

        A line that is not on disk when this returns never reaches it: the
        session record takes the lines still waiting for a write. Callers do
        not hold `lock`, since a write another thread has begun ends first.
        """

        with self._writing, self.lock:
            self.store.journal = self.store.journal.stop()

    def next_label(self) -> int:
        """Return the number of the next selection label.

        Labels follow every label this runtime gave out and the highest label
        in the record, so they keep counting after a kernel restart and after
        another kernel resolved a selection. Callers hold `lock`.
        """

        self._next_label = max(self._next_label, self.store.highest_label() + 1)
        return self._next_label

    def recorded_label(self, request_id: str) -> int | None:
        """Return the label number of `request_id` while a record holds it open, or None.

        A selection keeps that label when a Lens puts it again, as after a
        kernel restart or in a notebook-file Lens. Callers hold `lock`.
        """

        for line in interrupted(self.store.journal.read()):
            if (
                line.request == request_id
                and line.label
                and (match := LABEL.match(line.label))
            ):
                return int(match.group(1))
        return None

    def take_labels(self, next_label: int) -> None:
        """Record that labels below `next_label` are taken. Callers hold `lock`."""

        self._next_label = max(self._next_label, next_label)


def _outline(document: Document) -> tuple[tuple[str, str | None], ...]:
    """The cells of a document in order, each with its name."""

    return tuple((cell.id, cell.name) for cell in document.cells.values())


def _code_of(document: Document, cell_id: str) -> str | None:
    cell = document.cells.get(cell_id)
    return None if cell is None else cell.code
