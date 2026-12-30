"""Group journal entries into one read and find interrupted requests."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from ..bounds import MAX_ERROR, parse_timestamp, utf16_text
from ..types import RecordReference
from .lines import (
    ClosedLine,
    DeliveryLine,
    EditLine,
    Entry,
    OpenedLine,
    ProposalLine,
    ReadLine,
    RecordImage,
    ResolvedLine,
    StandingLine,
)


@dataclass(frozen=True, slots=True)
class RecordHealth:
    """Where the record keeps resolved requests: the statuses of `RecordReference`."""

    status: Literal["saved", "unsaved", "session", "failed"]
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.reason:
            object.__setattr__(self, "reason", utf16_text(self.reason, MAX_ERROR))

    def reference(self) -> RecordReference:
        reference = RecordReference(status=self.status)
        if self.reason:
            reference["reason"] = self.reason
        return reference


@dataclass(frozen=True, slots=True)
class RecordRead:
    """One read of the record: its lines of each schema, oldest first, and its health.

    `codes` maps each code address the journal holds to its text.
    `skipped` counts stored lines that do not parse. `truncated` is true
    when older lines lie beyond the bytes a read covers. `error` says why
    the stored lines could not be read at all.
    """

    health: RecordHealth
    resolved: tuple[ResolvedLine, ...] = ()
    opened: tuple[OpenedLine, ...] = ()
    closed: tuple[ClosedLine, ...] = ()
    edits: tuple[EditLine, ...] = ()
    standings: tuple[StandingLine, ...] = ()
    proposals: tuple[ProposalLine, ...] = ()
    reads: tuple[ReadLine, ...] = ()
    deliveries: tuple[DeliveryLine, ...] = ()
    codes: Mapping[str, str] = field(default_factory=dict)
    skipped: int = 0
    truncated: bool = False
    error: str | None = None

    def entries(self) -> tuple[Entry, ...]:
        """Every line of the read, grouped by schema."""

        return (
            *self.opened,
            *self.resolved,
            *self.closed,
            *self.edits,
            *self.standings,
            *self.proposals,
            *self.reads,
            *self.deliveries,
        )

    def code(self, address: str | None) -> str | None:
        return None if address is None else self.codes.get(address)


def entries_read(
    entries: Iterable[Entry],
    health: RecordHealth,
    *,
    codes: Mapping[str, str] | None = None,
    skipped: int = 0,
    truncated: bool = False,
    error: str | None = None,
) -> RecordRead:
    """Return a read that sorts `entries` by schema, keeping their order."""

    kept = tuple(entries)

    def of(kind: type[Any]) -> tuple[Any, ...]:
        return tuple(entry for entry in kept if isinstance(entry, kind))

    return RecordRead(
        health=health,
        resolved=of(ResolvedLine),
        opened=of(OpenedLine),
        closed=of(ClosedLine),
        edits=of(EditLine),
        standings=of(StandingLine),
        proposals=of(ProposalLine),
        reads=of(ReadLine),
        deliveries=of(DeliveryLine),
        codes={} if codes is None else codes,
        skipped=skipped,
        truncated=truncated,
        error=error,
    )


def interrupted(read: RecordRead) -> list[OpenedLine]:
    """Return the newest line of each request the record holds open, oldest request first.

    A request is open while no resolution or close names its latest opening,
    so a reopened request is open again.
    """

    ended = {line.opening for line in (*read.resolved, *read.closed)}
    latest: dict[str, OpenedLine] = {}
    for line in read.opened:
        held = latest.get(line.request)
        if held is None or parse_timestamp(line.at) >= parse_timestamp(held.at):
            latest[line.request] = line
    return sorted(
        (line for line in latest.values() if line.opening not in ended),
        key=lambda line: parse_timestamp(line.opened_at),
    )


def new_lines(lines: Iterable[Entry], held: Iterable[Entry]) -> list[Entry]:
    """Return each line whose event is new, in acceptance order."""

    seen = {line.id for line in held}
    fresh = []
    for line in lines:
        if line.id not in seen:
            fresh.append(line)
            seen.add(line.id)
    return fresh


def line_image(line: Entry) -> RecordImage | None:
    """The PNG a resolution names, which only a resolution line does."""

    return line.trace.image if isinstance(line, ResolvedLine) else None


def line_codes(line: Entry) -> set[str]:
    """The address of every code text a line needs, those of the cells it changed."""

    if not isinstance(line, (ResolvedLine, EditLine)):
        return set()
    return {
        value
        for change in line.changes
        for value in (change.before, change.after)
        if value is not None
    }
