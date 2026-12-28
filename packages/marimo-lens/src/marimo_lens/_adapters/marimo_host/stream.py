"""Follow a notebook through marimo's notebook stream.

The follower attaches to the notebook stream at the endpoint its composition
root locates. While it is connected, each edit, from the editor, an agent, or
the file on disk, arrives there as one group of cell events ended by the
document, so Lens learns each change without anyone calling it.

A `Replica` turns one connection's events into documents. The follower
keeps one across connections, and `read_now()` builds a fresh one from a
snapshot, so both apply the same rules to the same records.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import datetime
from typing import Any

import msgspec
from marimo._core import protocol

from ..._core.bounds import utcnow
from ..._core.notebook.document import CellAnalysis, Document
from ..._core.ports import (
    UNKNOWN_CAUSE,
    Analyzed,
    Cause,
    Deliver,
    DocumentChanged,
    Lost,
    NotebookEvent,
    Reset,
    RunCompleted,
)
from .results import Execution, Variable, result_cells
from .transport import Endpoint, Frames, NoHost, open_notebook

_LOGGER = logging.getLogger(__name__)

ANALYSIS = "analysis"
"""The kind of the host's document analysis."""

KINDS = ("cell", "document", "run", "execution", "variable", ANALYSIS)
"""The record kinds Lens reads from the notebook stream."""

RETRY_SECONDS = (0.5, 1.0, 2.0, 5.0, 10.0, 30.0)


class Malformed(Exception):
    """The stream sent a record Lens needs in a shape it cannot read, or left one out.

    The records no longer add up to the host's document, so the follower
    drops them and reads a fresh snapshot.
    """


# Lens reads runs and executions through these narrow shapes, so a kind or
# status a later host adds decodes instead of failing the stream.


class _ExecutionMessage(msgspec.Struct, frozen=True):
    execution: Execution


class _VariableMessage(msgspec.Struct, frozen=True):
    variable: Variable


class _Kind(msgspec.Struct, frozen=True):
    kind: str


class _Status(msgspec.Struct, frozen=True):
    status: str


class _Run(msgspec.Struct, frozen=True):
    id: str
    origin: _Kind
    state: _Status


class _RunMessage(msgspec.Struct, frozen=True):
    run: _Run
    time: datetime | msgspec.UnsetType = msgspec.UNSET


_RECORDS: Mapping[str, type] = {
    "cell": protocol.CellMessage,
    "cell.removed": protocol.RemovedMessage,
    "document": protocol.DocumentMessage,
    "execution": _ExecutionMessage,
    "execution.removed": protocol.RemovedMessage,
    "run": _RunMessage,
    "run.removed": protocol.RemovedMessage,
    "variable": _VariableMessage,
    "variable.removed": protocol.RemovedMessage,
}
"""The records the document and its causes need, by event name."""


def _at(time: datetime | msgspec.UnsetType) -> str:
    return time.isoformat() if isinstance(time, datetime) else utcnow()


def _cause(
    request_id: str | msgspec.UnsetType, *, saved: bool, run: str | None
) -> Cause:
    """The cause of a change, which the host tells only by the request that made it.

    A change with no request that arrives `saved` is one marimo read from
    the notebook file. Any other names `run`, the running code run.
    """

    if isinstance(request_id, str):
        return UNKNOWN_CAUSE
    return Cause(from_file=True) if saved else Cause(run=run)


def _analysis(
    analysis: protocol.Analysis | None, document: protocol.Document
) -> dict[str, CellAnalysis] | None:
    """The analysis of exactly `document`, or None.

    An analysis of another revision is stale, and one that leaves out a cell
    describes no whole document. The graph holds only when every cell names
    its parents among the document's cells. Otherwise every cell keeps its
    names and no parents.
    """

    if analysis is None or analysis.document_etag != document.etag:
        return None
    if any(cell_id not in analysis.cells for cell_id in document.order):
        return None
    known = set(document.order)
    graph = all(
        isinstance(parents := analysis.cells[cell_id].parents, tuple)
        and known.issuperset(parents)
        for cell_id in document.order
    )
    found: dict[str, CellAnalysis] = {}
    for cell_id in document.order:
        cell = analysis.cells[cell_id]
        parents = cell.parents if graph and isinstance(cell.parents, tuple) else None
        found[cell_id] = CellAnalysis(
            defs=tuple(cell.defs),
            refs=tuple(cell.refs),
            parents=None if parents is None else tuple(dict.fromkeys(parents)),
        )
    return found


class Replica:
    """The notebook's records as a notebook stream's events build them.

    `take` applies one event and returns the `NotebookEvent` it
    completes, if any. Before `ready` it returns nothing, since a snapshot
    or a resume may send records in any order. At `ready` it returns
    `Reset`. After it, it returns `DocumentChanged` for the document
    that ends each change group, `RunCompleted` for each completed run, and
    `Analyzed` for an analysis of the current document. `reset` drops
    every record and returns `Lost`.

    Each document judges every cell's result against the variables the
    host has bound, so a cell reports `freshness` as the host protocol
    defines it. The replica keeps each variable's name and revision, and
    none of its value.

    An event of a kind Lens does not read changes nothing. A record Lens
    needs that does not decode, and a document that orders a cell the
    records lack, raise `Malformed`. An analysis that does not decode
    drops the analysis held, since it replaced that one in full.
    """

    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        """Drop every record, as a fresh snapshot follows."""

        self.live = False
        self._cells: dict[str, protocol.Cell] = {}
        self._document: protocol.Document | None = None
        self._executions: dict[str, Execution] = {}
        self._variables: dict[str, Variable] = {}
        # The IDs of the variables each execution bound, which leave with it.
        self._bound: dict[str, set[str]] = {}
        # The running code runs, in the order they started.
        self._code_runs: dict[str, None] = {}
        # Cell records and removals, None for a removal, that wait for the
        # document event ending their live change group, or for `ready`.
        self._pending: dict[str, protocol.Cell | None] = {}
        self._analysis: protocol.Analysis | None = None

    def resume(self) -> None:
        """Hold the records while a resume replays what the connection missed."""

        self.live = False

    def take(self, name: str, data: str) -> NotebookEvent | None:
        if name == "reset":
            # The records describe a state the host no longer has, so reads
            # see no document until the fresh snapshot's `ready`.
            self.clear()
            return Lost("the host started the notebook stream over")
        if name == "ready":
            self._apply()
            if self._document is None:
                raise Malformed("the notebook stream reached ready without a document")
            self.live = True
            return Reset(self.view(), utcnow())
        if name == ANALYSIS:
            return self._analyzed(data)
        kind = _RECORDS.get(name)
        if kind is None:
            return None
        try:
            message = msgspec.json.decode(data, type=kind)
        except msgspec.DecodeError as error:
            raise Malformed(f"Lens cannot read a {name} event: {error}") from error
        return self._record(name, message)

    def view(self) -> Document:
        """The document as its order lists its cells, each with its result."""

        document = self._document
        assert document is not None
        missing = next((i for i in document.order if i not in self._cells), None)
        if missing is not None:
            raise Malformed(
                f"the document orders cell {missing!r}, which never arrived"
            )
        return Document(
            cells=result_cells(
                document.order, self._cells, self._executions, self._variables
            ),
            version=document.version,
            etag=document.etag,
            analysis=_analysis(self._analysis, document),
        )

    def _record(self, name: str, message: Any) -> NotebookEvent | None:
        if name == "cell":
            self._pending[message.cell.id] = message.cell
        elif name == "cell.removed":
            self._pending[message.id] = None
        elif name == "document":
            self._document = message.document
            self._apply()
            if self.live:
                runs = list(self._code_runs)
                cause = _cause(
                    message.request_id,
                    saved=message.document.saved_etag == message.document.etag,
                    run=runs[0] if len(runs) == 1 else None,
                )
                return DocumentChanged(self.view(), cause, _at(message.time))
        elif name == "execution":
            if message.execution.cell_id is not None:
                self._executions[message.execution.id] = message.execution
        elif name == "execution.removed":
            self._executions.pop(message.id, None)
            for variable_id in self._bound.pop(message.id, ()):
                self._variables.pop(variable_id, None)
        elif name == "variable":
            self._unbind(message.variable.id)
            variable = message.variable
            self._variables[variable.id] = variable
            self._bound.setdefault(variable.execution_id, set()).add(variable.id)
        elif name == "variable.removed":
            self._unbind(message.id)
        elif name == "run.removed":
            self._code_runs.pop(message.id, None)
        elif name == "run":
            run = message.run
            if run.origin.kind == "code" and run.state.status == "running":
                self._code_runs[run.id] = None
            else:
                self._code_runs.pop(run.id, None)
            if self.live and run.state.status == "completed":
                return RunCompleted(self.view(), _at(message.time))
        return None

    def _unbind(self, variable_id: str) -> None:
        variable = self._variables.pop(variable_id, None)
        if variable is not None:
            bound = self._bound.get(variable.execution_id, set())
            bound.discard(variable_id)
            if not bound:
                self._bound.pop(variable.execution_id, None)

    def _analyzed(self, data: str) -> NotebookEvent | None:
        try:
            analysis = msgspec.json.decode(data, type=protocol.AnalysisMessage).analysis
        except msgspec.DecodeError as error:
            _LOGGER.debug("Lens dropped an analysis it cannot read: %s", error)
            self._analysis = None
            return None
        self._analysis = analysis
        document = self._document
        if (
            self.live
            and document is not None
            and analysis.document_etag == document.etag
            and (view := self.view()).analysis is not None
        ):
            return Analyzed(view)
        return None

    def _apply(self) -> None:
        pending, self._pending = self._pending, {}
        for cell_id, cell in pending.items():
            if cell is None:
                self._cells.pop(cell_id, None)
            else:
                self._cells[cell_id] = cell


Bound = Callable[[Endpoint | None], None]
"""Called with the endpoint a follower confirmed serves the notebook, or None once none does."""


class Follower:
    """Follow one notebook's stream on a thread until `stop()`.

    The thread owns a `Replica` and the cursor. A connection without a
    cursor reads a snapshot, and one with a cursor resumes, replaying what it
    missed. Neither delivers anything before `ready`, where the follower
    delivers the replica's document as `Reset`. After `ready` it
    delivers what the replica returns for each live event. Two kinds of
    change arrive with no host request. One marimo reads from the notebook file is already saved, so its cause is the
    file. A code mode edit arrives while the code run that made it is running,
    so a change that is not saved names that run when it is the only running
    code run. A queued code run has made no change yet.

    A connection that ends or fails, and a `reset` from the host, deliver
    `Lost`. A dropped connection resumes from the cursor. `reset` and a
    malformed record drop the cursor and the records before the fresh
    snapshot. Connections that fail in a row wait longer each time, and one
    that reached `ready` starts the delays over. The host's
    `Document.version` counts within one notebook while it is in the host's
    catalog, so it keeps counting across these. A host that no longer serves
    the notebook at the endpoint, after a restart or a removal, ends that
    count: the follower forgets the endpoint, and its `Lost` says the
    versions restart. `bound` learns the endpoint at each `ready`, and
    None once the host no longer serves the notebook there or `stop()`
    runs, so a pair prompt names only a notebook Lens follows.
    """

    def __init__(
        self,
        locate: Callable[[], Endpoint],
        deliver: Deliver,
        *,
        identity: str,
        bound: Bound,
        start: Callable[[Callable[[], None]], threading.Thread] | None = None,
    ) -> None:
        self._locate = locate
        self._deliver = deliver
        self._identity = identity
        self._bound = bound
        self._binding = threading.Lock()
        self._stopped = threading.Event()
        self._stream: Frames | None = None
        self._lock = threading.Lock()
        self._cursor: str | None = None
        self._endpoint: Endpoint | None = None
        self._failures = 0
        self._replica = Replica()
        make = start or (lambda target: threading.Thread(target=target, daemon=True))
        self._thread = make(self._run)
        self._thread.name = "marimo-lens-follower"
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        with self._lock:
            stream = self._stream
        if stream is not None:
            stream.close()
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        with self._binding:
            self._bound(None)

    def read_now(self) -> Document | None:
        """Read the host's document now, on the calling thread.

        The stream hands changes over after the host echoes them, so a caller
        that must not miss a change it just made, such as a resolution, reads
        a snapshot first, with the kinds the follower reads. None when Lens
        follows no host. A snapshot that ends before `ready`, or that the
        replica finds malformed, raises `ConnectionError`.
        """

        endpoint = self._endpoint
        if endpoint is None:
            return None
        replica = Replica()
        with closing(
            open_notebook(
                endpoint, identity=self._identity, kinds=KINDS, read_timeout=5
            )
        ) as frames:
            for frame in frames:
                try:
                    taken = replica.take(frame.name, frame.data)
                except Malformed as error:
                    raise ConnectionError(str(error)) from error
                if isinstance(taken, Reset):
                    return taken.document
        raise ConnectionError("the host ended the notebook stream before ready")

    def _run(self) -> None:
        while not self._stopped.is_set():
            try:
                if self._endpoint is None:
                    self._endpoint = self._locate()
                self._follow(self._endpoint)
                self._send(Lost("the host ended the notebook stream"))
            except NoHost as error:
                self._forget()
                self._send(Lost(str(error), restarted=True))
            except Malformed as error:
                self._cursor = None
                self._replica.clear()
                self._send(Lost(f"Lens reads the notebook stream again: {error}"))
            except Exception as error:  # noqa: BLE001 - any transport failure retries
                self._send(Lost(f"Lens lost the notebook stream: {error}"))
            delay = RETRY_SECONDS[min(self._failures, len(RETRY_SECONDS) - 1)]
            self._failures += 1
            self._stopped.wait(delay)

    def _forget(self) -> None:
        """Drop the endpoint and everything read from it: the host no longer serves the notebook there."""

        self._endpoint = None
        self._cursor = None
        self._replica.clear()
        self._bind(None)

    def _bind(self, endpoint: Endpoint | None) -> None:
        with self._binding:
            if not self._stopped.is_set():
                self._bound(endpoint)

    def _follow(self, endpoint: Endpoint) -> None:
        """Follow one connection until it ends."""

        with closing(
            open_notebook(
                endpoint,
                identity=self._identity,
                kinds=KINDS,
                cursor=self._cursor,
                read_timeout=45,
            )
        ) as frames:
            with self._lock:
                self._stream = frames
            # A stop() before this found no stream to close.
            if self._stopped.is_set():
                return
            if self._cursor is None:
                self._replica.clear()
            else:
                self._replica.resume()
            try:
                for frame in frames:
                    if self._stopped.is_set():
                        return
                    taken = self._replica.take(frame.name, frame.data)
                    self._cursor = frame.cursor
                    if frame.name == "ready":
                        self._failures = 0
                        self._bind(endpoint)
                    if taken is not None:
                        self._publish(taken)
            finally:
                with self._lock:
                    self._stream = None

    def _publish(self, event: NotebookEvent) -> None:
        try:
            self._send(event)
        except Exception:
            _LOGGER.exception("Lens could not take the notebook's change")

    def _send(self, event: NotebookEvent) -> None:
        """Deliver `event` unless `stop()` began, so a stopped stream stays silent."""

        if not self._stopped.is_set():
            self._deliver(event)


class Unfollowed:
    """A stream where the host publishes none, which follows nothing."""

    def read_now(self) -> Document | None:
        return None

    def stop(self) -> None:
        pass
