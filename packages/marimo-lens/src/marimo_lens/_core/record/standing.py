"""A person's standing on a recorded request, and an agent's proposal of one.

An agent proposes a standing by quoting the person. The person can set
their standing directly, keeping the quote when their answer matches the
latest proposal. Clearing a standing answers the question too.

A new standing supersedes every standing its author saw, the request's
`heads()`. Two heads that neither supersedes disagree, as when two branches
of the notebook each recorded one, and `disagreements()` lists them until a
person settles them with a standing that supersedes both.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from ..bounds import parse_timestamp
from ..errors import Rejection
from .lines import (
    PROPOSAL_SCHEMA,
    STANDING_SCHEMA,
    ProposalLine,
    RecordActor,
    Standing,
    StandingLine,
)
from .read import RecordRead


def heads(standings: Sequence[StandingLine]) -> dict[str, list[StandingLine]]:
    """Return, for each request, the standings no other standing supersedes, oldest first.

    One head is the request's standing. Two or more disagree: each was said
    without seeing the others, as when two branches each recorded one.
    """

    superseded = {event for line in standings for event in line.supersedes}
    found: dict[str, list[StandingLine]] = {}
    for line in sorted(standings, key=lambda line: parse_timestamp(line.at)):
        if line.id not in superseded:
            found.setdefault(line.request, []).append(line)
    return found


def disagreements(read: RecordRead) -> dict[str, list[StandingLine]]:
    """The requests whose newest standings were recorded apart, with those standings."""

    return {
        request: lines
        for request, lines in heads(read.standings).items()
        if len(lines) > 1
    }


def pending(read: RecordRead) -> dict[str, ProposalLine]:
    """Return the latest unanswered proposal for each request."""

    answered = {line.proposal for line in read.standings if line.proposal}
    stated: dict[str, datetime] = {}
    for line in read.standings:
        at = parse_timestamp(line.at)
        stated[line.request] = max(at, stated.get(line.request, at))
    latest: dict[str, ProposalLine] = {}
    for proposal in sorted(read.proposals, key=lambda line: parse_timestamp(line.at)):
        answer = stated.get(proposal.request)
        if proposal.id not in answered and (
            answer is None or answer < parse_timestamp(proposal.at)
        ):
            latest[proposal.request] = proposal
    return latest


def propose(
    read: RecordRead,
    request: str,
    standing: Standing,
    *,
    by: RecordActor,
    quote: str,
    at: str,
    event: str,
) -> ProposalLine:
    """An agent's proposal of a recorded request's standing, quoting the person.

    `request` is the request's ID or its label, such as `"S1"`.

    Raises:
        Rejection: `request_not_found`: the record resolved no such
            request, or several under that label.
    """

    return ProposalLine.model_validate(
        {
            "schema": PROPOSAL_SCHEMA,
            "id": event,
            "request": _recorded(read, request),
            "standing": standing,
            "quote": quote,
            "by": by,
            "at": at,
        }
    )


def stand(
    read: RecordRead,
    request_id: str,
    standing: Standing | None,
    *,
    by: RecordActor,
    at: str,
    event: str,
) -> StandingLine:
    """A person's standing on a recorded request.

    Raises:
        Rejection: `request_not_found`: the record resolved no such request.
        ValueError: `by` is not a person.
    """

    _require_recorded(read, request_id)
    proposal = pending(read).get(request_id)
    if proposal is not None and proposal.standing != standing:
        proposal = None
    return StandingLine.model_validate(
        {
            "schema": STANDING_SCHEMA,
            "id": event,
            "supersedes": tuple(
                head.id for head in heads(read.standings).get(request_id, [])
            ),
            "request": request_id,
            "standing": standing,
            "author": by,
            "quote": proposal.quote if proposal else None,
            "at": at,
            "proposal": proposal.id if proposal else None,
        }
    )


def _require_recorded(read: RecordRead, request_id: str) -> None:
    if not any(line.request == request_id for line in read.resolved):
        raise Rejection(
            "request_not_found", f"The record holds no request {request_id!r}."
        )


def _recorded(read: RecordRead, key: str) -> str:
    """The ID of the recorded request `key` names by ID or label."""

    if any(line.request == key for line in read.resolved):
        return key
    labeled = {line.request for line in read.resolved if line.label == key}
    if len(labeled) > 1:
        raise Rejection(
            "request_not_found",
            f"The record holds {len(labeled)} requests labeled {key!r}. Name "
            "one by its ID, which its history() row holds in row['id'].",
        )
    if not labeled:
        raise Rejection("request_not_found", f"The record holds no request {key!r}.")
    return labeled.pop()
