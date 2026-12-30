"""Join each reply to its deliveries, reads and answers in the record."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from ...bounds import parse_timestamp
from ...types import (
    RecordedActor,
    RecordedChange,
    RecordedDelivery,
    RecordedImage,
    RecordedPart,
    RecordedProposal,
    RecordedRequest,
    RecordedStanding,
    RecordedUndone,
)
from ..lines import (
    DeliveryLine,
    EditLine,
    ProposalLine,
    ReadLine,
    RecordActor,
    ResolvedLine,
    StandingLine,
)
from ..parts import part_of
from ..standing import heads


class Replies:
    """Look up a reply's details by request, opening or resolution.

    Standing follows a request across openings. A delivery belongs to one
    opening and a read belongs to one reply.
    """

    __slots__ = ("_deliveries", "_proposals", "_reads", "_standings", "_undoes")

    def __init__(
        self,
        lines: Sequence[ResolvedLine | EditLine],
        *,
        standings: Sequence[StandingLine],
        proposals: Sequence[ProposalLine],
        deliveries: Sequence[DeliveryLine],
        reads: Sequence[ReadLine],
    ) -> None:
        self._reads: dict[tuple[str, str], str] = {}
        for read in sorted(reads, key=lambda line: parse_timestamp(line.at)):
            if read.resolution is not None:
                self._reads.setdefault((read.request, read.resolution), read.at)
        self._deliveries: dict[str, list[RecordedDelivery]] = {}
        for sent in sorted(deliveries, key=lambda line: parse_timestamp(line.at)):
            self._deliveries.setdefault(sent.opening, []).append(
                RecordedDelivery(
                    agent=sent.agent.name,
                    agentId=sent.agent.id,
                    outcome=sent.outcome,
                    messageId=sent.message_id,
                    error=sent.error,
                    at=sent.at,
                )
            )
        self._proposals: dict[str, RecordedProposal] = {
            proposal.request: RecordedProposal(
                id=proposal.id,
                value=proposal.standing,
                by=recorded_actor(proposal.by),
                quote=proposal.quote,
                proposedAt=proposal.at,
            )
            for proposal in proposals
        }
        self._standings: dict[str, RecordedStanding] = {}
        for request, current in heads(standings).items():
            if len(current) != 1:
                continue
            [said] = current
            if said.standing is not None:
                self._standings[request] = RecordedStanding(
                    value=said.standing,
                    author=recorded_actor(said.author),
                    setAt=said.at,
                    quote=said.quote,
                )
        self._undoes = _undoes(lines, standings)

    def row(
        self,
        line: ResolvedLine,
        pointed: Sequence[str],
        changes: list[RecordedChange],
    ) -> RecordedRequest:
        read_at = self._reads.get((line.request, line.id))
        return RecordedRequest(
            id=line.request,
            opening=line.opening,
            channel=line.channel,
            label=line.label,
            author=recorded_actor(line.author) if line.author else None,
            resolvedBy=recorded_actor(line.resolved_by) if line.resolved_by else None,
            standing=self._standings.get(line.request),
            proposal=self._proposals.get(line.request),
            note=line.note,
            summary=line.summary,
            openedAt=line.opened_at,
            resolvedAt=line.at,
            state="read" if read_at else "replied",
            readAt=read_at,
            cellIds=list(dict.fromkeys(pointed)),
            part=_part(line),
            changes=changes,
            concurrent=list(line.concurrent),
            image=_image(line),
            deliveries=list(self._deliveries.get(line.opening, ())),
            undoes=self._undoes.get(line.id, []),
        )


def _image(line: ResolvedLine) -> RecordedImage | None:
    image = line.trace.image
    if image is None:
        return None
    # Rows outlive the files they name, so callers fill in `path`.
    return cast(
        "RecordedImage",
        {**image.model_dump(mode="json", by_alias=True), "path": None},
    )


def _undoes(
    lines: Sequence[ResolvedLine | EditLine], standings: Sequence[StandingLine]
) -> dict[str, list[RecordedUndone]]:
    """Recover each reversal's context before a reopen or a later answer can change it."""

    if not any(isinstance(line, ResolvedLine) and line.undoes for line in lines):
        return {}
    earlier: dict[str, ResolvedLine] = {}
    said: dict[str, list[StandingLine]] = {}
    for answer in standings:
        said.setdefault(answer.request, []).append(answer)
    reports: dict[str, list[RecordedUndone]] = {}
    for line in lines:
        if isinstance(line, EditLine):
            continue
        for change in line.undoes:
            prior = earlier.get(change.request)
            current = heads(
                [
                    answer
                    for answer in said.get(change.request, ())
                    if parse_timestamp(answer.at) < parse_timestamp(line.at)
                ]
            ).get(change.request, [])
            reports.setdefault(line.id, []).append(
                RecordedUndone(
                    request=change.request,
                    label=prior.label if prior else None,
                    cellId=change.cell_id,
                    author=recorded_actor(prior.author)
                    if prior and prior.author
                    else None,
                    standing=current[0].standing if len(current) == 1 else None,
                    requester=recorded_actor(line.author) if line.author else None,
                    reportedBy=recorded_actor(line.resolved_by)
                    if line.resolved_by
                    else None,
                )
            )
        earlier[line.request] = line
    return reports


def _part(line: ResolvedLine) -> RecordedPart | None:
    trace = line.trace
    if trace.target is None or trace.anchor is None:
        return None
    return part_of(
        trace.target.model_dump(mode="json", by_alias=True),
        trace.anchor.model_dump(mode="json", by_alias=True),
        trace.output,
        trace.part,
    )


def recorded_actor(actor: RecordActor) -> RecordedActor:
    return RecordedActor(
        kind=actor.kind, source=actor.source, id=actor.id, name=actor.name
    )
