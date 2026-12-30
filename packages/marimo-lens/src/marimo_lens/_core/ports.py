"""The ports the Lens core owns, each with the contract its adapters keep.

The core reaches everything outside it through these protocols: the
notebook's event stream, notebook reads, the journal that keeps the record,
sources of intent such as git, the agents connected to the notebook, the
clock, identifiers, and the analyst. An adapter
implements one port for one provider, and only a composition root picks the
adapters. Every rule a caller may rely on is written on the port, and the
shared contract suites in `tests/contracts/` hold each adapter to it.
"""

from __future__ import annotations

import pathlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, TypeAlias

from .notebook.document import Document
from .notebook.snapshot import RuntimeCellStatus, RuntimeSnapshot
from .record.lines import Entry, RecordActor
from .record.read import RecordHealth, RecordRead


@dataclass(frozen=True, slots=True)
class Cause:
    """What the host says about where a change came from.

    `run` is the code run that was running when the change arrived, as when
    an agent's code edits the notebook. The host does not say that the run
    made the change, so Lens infers it. `from_file` is True for a change the
    host read from the notebook file on disk. A change with neither came in a
    request to the host, or from somewhere the stream cannot tell.
    """

    run: str | None = None
    from_file: bool = False


UNKNOWN_CAUSE = Cause()


@dataclass(frozen=True, slots=True)
class DocumentChanged:
    """The host changed the notebook. `document` is every cell as it is now."""

    document: Document
    cause: Cause
    at: str


@dataclass(frozen=True, slots=True)
class RunCompleted:
    """A run completed. `document` carries each cell's latest execution."""

    document: Document
    at: str


@dataclass(frozen=True, slots=True)
class Reset:
    """The stream holds a complete view of the notebook again.

    A stream delivers it at a snapshot's or a resume's `ready`, with every
    cell as the host has it then. The stream did not show the changes since
    the document before it, so who made them and when is unknown. The
    document's `version` may restart in a new stream, so the core compares
    it with the document it held instead of ordering by version. The one
    exception is a document `read_now()` returned from the same stream
    during the disconnect, with no `Lost(restarted=True)` since: a Reset
    with a lower version is older than that read, and the core keeps the
    read.
    """

    document: Document
    at: str


@dataclass(frozen=True, slots=True)
class Analyzed:
    """The host's analysis of the current document arrived after the document did.

    `document` is the document the stream delivered last, with the same
    `etag`, now carrying its `analysis`. Its code did not change.
    """

    document: Document


@dataclass(frozen=True, slots=True)
class Lost:
    """The stream cannot follow the notebook now, for `reason`.

    `restarted` says the stream follows the notebook anew after this event,
    as when the host no longer serves it where the stream found it: no
    `Document.version` from before it compares with one from after it.
    """

    reason: str
    restarted: bool = False


NotebookEvent: TypeAlias = DocumentChanged | RunCompleted | Reset | Analyzed | Lost
Deliver: TypeAlias = Callable[[NotebookEvent], None]


class NotebookStream(Protocol):
    """The notebook's changes as the host publishes them.

    A composition root opens a stream with a `Deliver` callback. The stream
    calls it with each `NotebookEvent` in the order the host published
    them, from one thread at a time, and never while the caller holds a lock
    the stream takes.

    Contract:

    - The first event is `Reset` with the whole document, or `Lost` with
      the reason the notebook cannot be followed.
    - Between two `Reset` events, `Document.version` never decreases.
    - After a `Reset`, a `DocumentChanged` follows each change the host
      made, and `RunCompleted` each run that completed.
    - A document carries `analysis` only when its `etag` matches the
      analysis the host published. An analysis that arrives after its
      document arrives as `Analyzed`, which changes no code.
    - A stream that ends, fails, or starts over delivers `Lost`, which
      may repeat. A direct read can supply a baseline during a disconnect.
      Attribution resumes when the stream delivers `Reset`.
    - A `Cause` names a run or the file, never both, and neither for a
      change a client's request made.
    - `read_now()` returns the host's document now, or None when the stream
      follows nothing, and raises when it cannot read a complete document.
      It builds the document by the same rules as the events, so the two
      agree on a document the host published once.
      It may reach the network, so callers call it without holding the
      runtime lock.
    - After `stop()` returns, the stream delivers nothing more.
    """

    def read_now(self) -> Document | None: ...

    def stop(self) -> None: ...


OpenStream: TypeAlias = Callable[[Deliver], NotebookStream]
"""Open a stream that delivers to the callback, as a composition root wires it."""


class NotebookReads(Protocol):
    """The notebook's cells, graph, and status, read as detached values.

    Contract:

    - `notebook(cell_ids)` returns every cell with its code and graph,
      without reading controls. When the notebook has more cells than a
      snapshot holds, `cell_ids` and the cells upstream of them stay.
    - `snapshot(output_cell_ids)` returns the same and the controls that
      feed those outputs.
    - `cell_status(cell_id)` says whether the notebook has the cell now.
    - A read never changes the notebook, and a runtime it cannot read gives
      a snapshot whose `available` is False.
    """

    def snapshot(self, output_cell_ids: Sequence[str]) -> RuntimeSnapshot: ...

    def notebook(self, cell_ids: Sequence[str] = ()) -> RuntimeSnapshot: ...

    def cell_status(self, cell_id: str) -> RuntimeCellStatus: ...


class JournalFull(Exception):
    """The journal cannot hold another resolution until it writes what it has."""


class Journal(Protocol):
    """The record's lines, and the PNGs and code texts they name.

    Contract:

    - `accept(lines, images=, codes=)` keeps the lines written together,
      with the PNG for each `trace.image.sha256` they name and the text for
      each code address, as one unit, or raises `JournalFull` and keeps
      nothing. A line whose event ID the journal holds is kept once.
    - `read()` returns every line kept so far, and the code texts they
      name, with the record's health. A read with no write in between
      returns the same read.
    - `image(sha256)` returns a kept PNG, or None once it is gone, and
      `image_path(sha256)` the file that holds it, or None when no file
      does.
    - `path` is the file that takes the lines, or None for a journal in
      memory and for a notebook that has no file yet.
    - `stop()` ends every write to disk and returns the journal to use from
      then on, in memory, which holds each line and image this one held. A
      line still waiting for a write never reaches the disk. A journal in
      memory returns itself.
    - Concurrent callers may call any method. The journal orders their
      writes.
    """

    def accept(
        self,
        lines: Sequence[Entry],
        *,
        images: Mapping[str, bytes] | None = None,
        codes: Mapping[str, str] | None = None,
    ) -> RecordHealth: ...

    def read(self) -> RecordRead: ...

    def image(self, sha256: str) -> bytes | None: ...

    def image_path(self, sha256: str) -> pathlib.Path | None: ...

    @property
    def path(self) -> pathlib.Path | None: ...

    def stop(self) -> Journal: ...


def has_image(journal: Journal, sha256: str) -> bool:
    """Return whether `journal` still holds the PNG with this digest."""

    return journal.image_path(sha256) is not None or journal.image(sha256) is not None


@dataclass(frozen=True, slots=True)
class CellCode:
    """One cell's code as the notebook holds it now, to look intent up for."""

    id: str
    code: str
    name: str | None = None


@dataclass(frozen=True, slots=True)
class IntentItem:
    """One account of why a cell's code is the way it is.

    `source` names the intent source, such as `git`. `actor` is who
    wrote it, `at` when, `text` what they said, such as a commit
    subject, and `reference` how to find it again, such as a commit hash.

    `kind` is `wrote` when the item wrote code the cell holds now, and
    `lines` is then the one run of 1-based lines it wrote, or None for the
    whole cell. It is `replaced` when the item changed the cell's code and
    none of what it wrote is left, and `lines` is None. `request` is the
    Lens request the item names, such as a commit's `Lens-Request:`
    trailer, or None.
    """

    source: str
    cell_id: str
    actor: RecordActor
    at: str
    text: str
    reference: str
    kind: Literal["wrote", "replaced"] = "wrote"
    lines: tuple[int, int] | None = None
    request: str | None = None


class IntentSource(Protocol):
    """Accounts of why cells hold their code, from outside the Lens record.

    Contract:

    - `revision()` names the state the source reads, such as a commit and
      the notebook file's size and time. It is None when the source cannot be
      read, and changes whenever `items` could return something else.
    - `items(cells)` returns the items for those cells, newest first
      within each cell, and none for a cell it knows nothing about. For one
      revision and the same cells it returns the same items, so a caller may
      keep them.
    - It never changes what it reads, and a source that cannot be read
      returns no items.
    - Every item names a cell in `cells`.
    """

    @property
    def name(self) -> str: ...

    def revision(self) -> str | None: ...

    def items(self, cells: Sequence[CellCode]) -> Sequence[IntentItem]: ...


MAX_MESSAGE_BYTES = 65_536
"""Bytes of encoded JSON one message to an agent may hold."""


@dataclass(frozen=True, slots=True)
class Agent:
    """An agent connected to the notebook.

    `id` addresses it and stays the same while it reconnects. `name` is
    the label its harness gives, such as `Claude Code`. Names are not
    unique.
    """

    id: str
    name: str


class AgentsUnavailable(Exception):
    """The runtime has no agent messaging: it is no live editor notebook."""


class AgentMessenger(Protocol):
    """The agents connected to the notebook, and a way to message one of them.

    Contract:

    - `observe(callback)` calls `callback` with the connected agents in
      connection order: with the agents now once the host knows them, and
      again after each change. It returns a function that stops it. Outside
      a live editor notebook it raises `AgentsUnavailable`, which is the
      one reason a runtime has no agent messaging.
    - `send(message, to=agent_id)` publishes `message`, a JSON object, to
      one agent and returns the message ID. It raises `ValueError` when the
      encoded message exceeds `MAX_MESSAGE_BYTES`, and any other exception
      when the host did not take it.
    - `send` may block for tens of seconds, so callers send off the thread
      that serves the notebook and outside the runtime lock.
    """

    def observe(
        self, callback: Callable[[tuple[Agent, ...]], None]
    ) -> Callable[[], None]: ...

    def send(self, message: Mapping[str, object], *, to: str) -> str: ...


Clock: TypeAlias = Callable[[], str]
"""Return the time now as an ISO 8601 timestamp with its UTC offset."""

Ids: TypeAlias = Callable[[int], str]
"""Return `length` lowercase hexadecimal digits for a new identifier.

The core formats every identifier it makes from these digits: event IDs,
mark, comment, and chat IDs, and the runtime's kernel token. An adapter never
returns the same digits twice for one runtime, and the record's event IDs
stay unique across kernels only when the adapter draws them at random.
"""

Analyst: TypeAlias = Callable[[], RecordActor]
"""Return the person at the keyboard, whom the record names for what they do.

The identity comes from the host, git, or the operating system, in that
order of preference, and stays the same for the runtime's life.
"""
