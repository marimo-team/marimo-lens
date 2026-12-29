"""The lines of the notebook's record of requests and code changes.

Each event has its own `id`. When git combines two branches' records,
Lens reads each event once. The `opening` links updates to the request
they belong to. Reopening a request gives it a new opening.

`OpenedLine` keeps the latest saved request. `ResolvedLine` records a reply
and `ClosedLine` closes the opening without a reply. `EditLine` records
changes outside a resolution. `DeliveryLine` records each attempt to send
an opening to an agent.

An agent can suggest an answer with `ProposalLine`. A person can set a
request's standing with `StandingLine` or mark a reply or an agent's
mark as read with `ReadLine`.

Lines name code by its address. The journal keeps each code text once,
beside the lines, as it keeps images, so a line whose code the journal lost
still reads, with the status of its changes unknown. Every actor is a
`RecordActor`: a person, an agent, or the notebook file, named by an
identity from one `source`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Annotated, Literal, TypeAlias

from pydantic import (
    AfterValidator,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)
from pydantic import ValidationError as PydanticValidationError

from ..bounds import (
    AttentionText,
    CellId,
    Identifier,
    NoteText,
    OutputIdentity,
    PartIdentity,
    PositiveSafeInteger,
    Revision,
    SelectionLabel,
    Sha256,
    TimestampText,
    UnicodeText,
    bounded_utf16,
)
from ..schema.model import TransportModel
from ..schema.selection import SelectionAnchor, SelectionTarget, TargetInfo

if TYPE_CHECKING:
    from ..ports import Ids

OPENED_SCHEMA = "marimo-lens.opened/2"
RESOLVED_SCHEMA = "marimo-lens.resolved/2"
CLOSED_SCHEMA = "marimo-lens.closed/2"
EDIT_SCHEMA = "marimo-lens.edit/2"
STANDING_SCHEMA = "marimo-lens.standing/2"
PROPOSAL_SCHEMA = "marimo-lens.proposal/2"
READ_SCHEMA = "marimo-lens.read/2"
DELIVERY_SCHEMA = "marimo-lens.delivery/2"

MAX_CHANGED_CELLS = 64
MAX_TRACE_CELLS = 64
MAX_DEFINED_NAMES = 64
MAX_LINE_BYTES = 4 * 1024 * 1024
MAX_UNDONE = 64

Channel: TypeAlias = Literal["selection", "chat"]
Standing: TypeAlias = Literal["confirmed", "withdrawn"]
ActorSource: TypeAlias = Literal["host", "git", "os", "agent", "name", "file"]
CodeHash: TypeAlias = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{16}$")
]
EventId: TypeAlias = Annotated[
    str, StringConstraints(strict=True, pattern=r"^e-[0-9a-f]{16}$")
]
Kernel: TypeAlias = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{16}$")
]
# The browser counts a name's UTF-16 units, and one name past its bound would
# make it refuse the whole trait.
_Name: TypeAlias = Annotated[
    UnicodeText, AfterValidator(partial(bounded_utf16, maximum=256))
]
_Identity: TypeAlias = Annotated[
    str, StringConstraints(strict=True, min_length=1, max_length=256)
]
_Reason: TypeAlias = Annotated[str, StringConstraints(strict=True, max_length=500)]


def code_address(code: str) -> str:
    """Return the record's address of one code text.

    Lens owns this address: the first 16 hex characters of SHA-256 over the
    UTF-8 code. Host values such as `code_fingerprint` are opaque and differ
    between hosts, so the durable record names code by its own address.
    """

    digest = hashlib.sha256(code.encode("utf-8", "surrogatepass")).hexdigest()
    return digest[:16]


def event_id(ids: Ids) -> str:
    """Return a new event ID from `ids`."""

    return f"e-{ids(16)}"


class RecordActor(TransportModel):
    """A person, an agent, or the notebook file, by an identity from one source.

    `source` says where `id` comes from: `host` for the identity the
    notebook host attached a client with, `git` for a digest of the git
    author email, `os` for the operating-system user, `agent` for the ID
    marimo addresses an agent by, `name` for an identity Lens knows only by
    the name someone gave, and `file` for the notebook file. Two actors are
    the same when their source and ID match. `name` is the label Lens
    shows.
    """

    kind: Literal["person", "agent", "file"]
    source: ActorSource
    id: _Identity
    name: _Name

    @model_validator(mode="after")
    def _source_fits_kind(self) -> RecordActor:
        allowed: Mapping[str, frozenset[str]] = {
            "person": frozenset({"host", "git", "os", "name"}),
            "agent": frozenset({"agent", "name"}),
            "file": frozenset({"file"}),
        }
        if self.source not in allowed[self.kind]:
            raise ValueError(f"A {self.kind} has no identity from {self.source}.")
        return self

    @property
    def key(self) -> tuple[str, str, str]:
        """What identifies the actor: two actors with one key are one actor."""

        return (self.kind, self.source, self.id)


class RecordCell(TransportModel):
    """A cell a request pointed at, with what finds it again in a later kernel.

    `code` is the address of its code, whose text the record keeps only for
    a cell the request changed. `defines` are the names the cell defined.
    """

    cell_id: CellId
    name: _Name | None
    code: CodeHash | None
    defines: Annotated[tuple[_Name, ...], Field(max_length=MAX_DEFINED_NAMES)] = ()


class RecordChange(TransportModel):
    cell_id: CellId
    name: _Name | None
    before: CodeHash | None
    after: CodeHash | None


class RecordImage(TransportModel):
    """The annotated PNG, stored as `images/<sha256>.png`.

    `outdated`: the selection moved after the image was taken.
    """

    sha256: Sha256
    width: PositiveSafeInteger
    height: PositiveSafeInteger
    captured_at: TimestampText
    outdated: bool


class RecordTrace(TransportModel):
    """What a resolved request pointed at.

    For a selection, `output` and `part` are the authored identities of
    the output and the part its mark sat on, or None when no
    `data-marimo-lens-output` or `data-marimo-lens-part` named one.
    """

    cells: Annotated[tuple[RecordCell, ...], Field(max_length=MAX_TRACE_CELLS)]
    target: SelectionTarget | None
    anchor: SelectionAnchor | None
    output: OutputIdentity | None = None
    part: PartIdentity | None = None
    description: TargetInfo | None
    image: RecordImage | None = None


class RecordBaseline(TransportModel):
    """How far the baseline saw the notebook.

    `repeated` names the `before` codes of this line's changes that more
    than one baseline cell held, so another kernel cannot tell which cell a
    change continues. `alike` names the `before` codes whose statements
    more than one baseline cell held, so another kernel cannot follow a change
    through reformatted code.
    """

    status: Literal["complete", "incomplete"]
    reason: _Reason | None
    repeated: Annotated[tuple[CodeHash, ...], Field(max_length=MAX_CHANGED_CELLS)] = ()
    alike: Annotated[tuple[CodeHash, ...], Field(max_length=MAX_CHANGED_CELLS)] = ()


class Undone(TransportModel):
    """The earlier request and cell whose change the resolver reports undoing."""

    request: Identifier
    cell_id: CellId


class _Event(TransportModel):
    id: EventId


class OpenedLine(_Event):
    """An open request: a person's selection, or a chat request an agent opened.

    It keeps what a later kernel needs to show the request as interrupted and
    reopen it: the note, the cells, and for a selection its target, anchor,
    output, part, and description. `author` made the request. The first
    line of an `opening` is written when the person saves the selection's
    note, reopens it, or asks in chat. A later line of the same opening
    replaces it when the person saves another note or moves the mark.
    """

    schema_: Literal["marimo-lens.opened/2"] = Field(alias="schema")
    request: Identifier
    opening: EventId
    channel: Channel
    label: SelectionLabel | None
    author: RecordActor | None
    kernel: Kernel
    opened_at: TimestampText
    at: TimestampText
    note: NoteText
    cells: Annotated[tuple[CellId, ...], Field(max_length=MAX_TRACE_CELLS)]
    target: SelectionTarget | None = None
    anchor: SelectionAnchor | None = None
    output: OutputIdentity | None = None
    part: PartIdentity | None = None
    description: TargetInfo | None = None


class ResolvedLine(_Event):
    """One resolved request, as written to the record.

    `opening` is the event ID of the opening this line resolves.
    `author` made the request: the person who made a selection or who asked
    in chat, or None on a line that does not say. `resolved_by` resolved it,
    as the resolver named itself. `undoes` names each earlier recorded change
    the request's edits removed or rewrote that the resolver reported the
    requester agreed to undo.
    """

    schema_: Literal["marimo-lens.resolved/2"] = Field(alias="schema")
    request: Identifier
    opening: EventId
    channel: Channel
    label: SelectionLabel | None
    author: RecordActor | None
    resolved_by: RecordActor | None
    kernel: Kernel
    opened_at: TimestampText
    at: TimestampText
    revision: Revision
    note: NoteText
    summary: AttentionText | None
    trace: RecordTrace
    changes: Annotated[tuple[RecordChange, ...], Field(max_length=MAX_CHANGED_CELLS)]
    concurrent: Annotated[tuple[Identifier, ...], Field(max_length=256)]
    baseline: RecordBaseline
    undoes: Annotated[tuple[Undone, ...], Field(max_length=MAX_UNDONE)] = ()


class ClosedLine(_Event):
    """An opening of a request closed without resolving: the analyst deleted it, or its Lens closed."""

    schema_: Literal["marimo-lens.closed/2"] = Field(alias="schema")
    request: Identifier
    opening: EventId
    kernel: Kernel
    at: TimestampText


class StandingLine(_Event):
    """A person said whether they still want a recorded request.

    `standing` None clears an earlier word. `quote` is the person's
    answer as an agent quoted it, or None when the line quotes none.
    `proposal` names the `ProposalLine` the person confirmed, when the
    line confirms one. `supersedes` names the standings the person saw when
    they said it, none for the first. Two lines that neither supersedes
    disagree, as when two branches of the notebook each recorded one, and a
    line that supersedes both settles them.
    """

    schema_: Literal["marimo-lens.standing/2"] = Field(alias="schema")
    request: Identifier
    standing: Standing | None
    author: RecordActor
    quote: NoteText | None = None
    at: TimestampText
    proposal: EventId | None = None
    supersedes: Annotated[tuple[EventId, ...], Field(max_length=256)] = ()

    # A record line that breaks this is unreadable, so it never takes part in
    # the event-ID deduplication of the lines a person wrote.
    @model_validator(mode="after")
    def _said_by_a_person(self) -> StandingLine:
        if self.author.kind != "person":
            raise ValueError("Only a person sets a request's standing.")
        return self


class ProposalLine(_Event):
    """An agent's reading of a person's words. Only a person sets standing."""

    schema_: Literal["marimo-lens.proposal/2"] = Field(alias="schema")
    request: Identifier
    standing: Standing
    quote: NoteText
    by: RecordActor
    at: TimestampText

    @model_validator(mode="after")
    def _quoted_by_an_agent(self) -> ProposalLine:
        if self.by.kind != "agent" or not self.quote.strip():
            raise ValueError("A proposal needs an agent and a quote.")
        return self


class ReadLine(_Event):
    """A person read a reply or an agent's mark.

    A reply names the resolution so that a later reply starts unread.
    A mark keeps its own details because the mark ends with the session.
    """

    schema_: Literal["marimo-lens.read/2"] = Field(alias="schema")
    subject: Literal["reply", "mark"]
    request: Identifier
    resolution: EventId | None = None
    label: SelectionLabel | None = None
    note: NoteText | None = None
    author: RecordActor | None = None
    cells: Annotated[tuple[CellId, ...], Field(max_length=MAX_TRACE_CELLS)] = ()
    by: RecordActor
    at: TimestampText

    @model_validator(mode="after")
    def _read_by_a_person(self) -> ReadLine:
        if self.by.kind != "person":
            raise ValueError("Only a person marks a reply or mark as read.")
        if (self.subject == "reply") != (self.resolution is not None):
            raise ValueError(
                "Only a reply names a resolution, and every reply needs one."
            )
        if self.subject == "mark" and (
            self.label is None or self.author is None or self.author.kind != "agent"
        ):
            raise ValueError("A read mark needs its label and agent.")
        return self


class DeliveryLine(_Event):
    """Lens sent an open request to an agent, or tried to.

    `opening` is the opening the message carried, which a send still in
    flight when the request reopened keeps. `agent` is the recipient,
    addressed by the ID marimo gave it. `outcome` is `sent`, with the
    `message_id` the host returned, or `failed`, with the `error` the
    send raised. Requests one message carried share its `message_id`.
    """

    schema_: Literal["marimo-lens.delivery/2"] = Field(alias="schema")
    request: Identifier
    opening: EventId
    agent: RecordActor
    outcome: Literal["sent", "failed"]
    message_id: Identifier | None = None
    error: _Reason | None = None
    at: TimestampText

    @model_validator(mode="after")
    def _sent_to_an_agent(self) -> DeliveryLine:
        if self.agent.kind != "agent" or self.agent.source != "agent":
            raise ValueError("Lens sends requests only to an agent it can address.")
        if (self.outcome == "sent") != (self.message_id is not None):
            raise ValueError("A sent request names its message, and only then.")
        return self


class EditLine(_Event):
    """Code changes Lens followed that no resolution covers.

    `serving` names the requests the changes count for, which closed without
    resolving or lost the notebook's stream, and is empty for changes that
    count for none. `actor` is the notebook file for changes marimo read from
    it, and otherwise None. `run` is the code run the changes arrived in. One
    line holds the changes of one run, or of the file. `started_at` and `at`
    are the first and last change it holds.
    """

    schema_: Literal["marimo-lens.edit/2"] = Field(alias="schema")
    kernel: Kernel
    started_at: TimestampText
    at: TimestampText
    serving: Annotated[tuple[Identifier, ...], Field(max_length=256)]
    changes: Annotated[
        tuple[RecordChange, ...], Field(min_length=1, max_length=MAX_CHANGED_CELLS)
    ]
    baseline: RecordBaseline
    actor: RecordActor | None = None
    run: _Identity | None = None


Entry: TypeAlias = (
    OpenedLine
    | ResolvedLine
    | ClosedLine
    | EditLine
    | StandingLine
    | ProposalLine
    | ReadLine
    | DeliveryLine
)
"""One line of the record, of any schema."""

Activity: TypeAlias = EditLine | DeliveryLine
"""Lines of what happened to the notebook, which a journal may keep apart."""

RecordEntry: TypeAlias = Annotated[Entry, Field(discriminator="schema_")]

_ENTRY_ADAPTER: TypeAdapter[Entry] = TypeAdapter(RecordEntry)


@dataclass(frozen=True, slots=True)
class Written:
    """Lines to write, with the code texts they name by address."""

    lines: tuple[Entry, ...]
    codes: Mapping[str, str] = field(default_factory=dict)


def serialize_line(line: Entry) -> bytes:
    data = line.model_dump(mode="json", by_alias=True, exclude_defaults=False)
    encoded = (
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    ).encode("utf-8", "surrogatepass")
    if len(encoded) > MAX_LINE_BYTES:
        raise ValueError(f"A record line holds at most {MAX_LINE_BYTES:,} bytes.")
    return encoded


def parse_line(raw: bytes) -> Entry | None:
    """Return one valid line of any record schema, or None for a fragment or a schema Lens does not read."""

    try:
        return _ENTRY_ADAPTER.validate_json(raw)
    except PydanticValidationError:
        return None
