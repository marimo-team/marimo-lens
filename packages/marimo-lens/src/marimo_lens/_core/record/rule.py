"""The rule for acting on earlier changes, which the brief, check(), resolve(), and agents share.

`RULE` is the one wording, which the brief, the message to an agent, the
Skill, and the agent docs quote. `verdict()` applies it to one earlier
change for the brief. `settle()` applies it to the edits made while open
requests were open and returns a `Settlement`: `check()` warns about each
change it finds unasked, and `resolve()` raises its refusal or records what
each request undid. The module decides and never raises a `LensError`.

A protected change needs the agreement of the person now asking before an
edit removes or reverses what it does. The open request's note may name the
earlier request, which links the two in the brief and agrees to nothing.
`undoes=` is the resolver's report that this person agreed to a particular
reversal, and Lens records it as that report. A person's own word lives in
their standing.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, TypeAlias

from ..notebook.snapshot import RuntimeCell, cell_label
from ..notebook.statements import code_facts
from ..types import RecordedActor, RecordedChange, RecordedRequest
from .lines import RecordActor, Undone
from .status.chain import UNRECORDED

RULE = (
    "Rule for acting: keep what every present change does. An edit that "
    "restructures its code and keeps its effect needs no permission: make it, "
    "check the result, and name the request in your summary. Before an edit "
    "that removes or reverses what someone else's confirmed or unset request "
    "asked for, stop and ask the person you are answering, unless they "
    "already said to undo that request or that its requester agreed. Wanting "
    "the opposite is no agreement, even when they name or doubt the earlier "
    "request: quote it to them and wait. With agreement, pass undoes= naming "
    "the earlier request. Change a withdrawn one freely. If an edit removed "
    "or rewrote a change, ask about restoring it only if you edit that cell. "
    "Leave a later request's reversal in place and name it. For unknown "
    "status, say what you cannot tell."
)

Verdict: TypeAlias = Literal[
    "ask", "own", "keep", "free", "restore", "leave", "unknown"
]

VERDICTS: Mapping[Verdict, str] = {
    "ask": "ask before undoing it",
    "own": "the asker's own, change it if they ask",
    "keep": "keep it",
    "free": "withdrawn, change freely",
    "restore": "ask to restore only if you edit it",
    "leave": "leave it, name it",
    "unknown": "say what you cannot tell",
}


@dataclass(frozen=True, slots=True)
class Asking:
    """The open request the rule is applied for.

    `requester` is the person asking, or None when Lens cannot say.
    `baseline` maps each cell to its code when the request opened, None for
    a cell whose source the host withheld, or is None when Lens could not
    follow the notebook then.
    """

    id: str
    title: str
    requester: RecordActor | None
    baseline: Mapping[str, str | None] | None = None


def protects(row: RecordedRequest, asking: Asking) -> bool:
    """Say whether undoing what `row` added waits for `asking`'s requester to agree.

    It does for a request someone other than the requester made, whose
    standing is confirmed or unset, whether or not the open request names
    it.
    """

    standing = row["standing"]
    author = row["author"]
    return (
        (standing is None or standing["value"] == "confirmed")
        and author is not None
        and not _same(author, asking.requester)
    )


@dataclass(frozen=True, slots=True)
class Reversal:
    """A change of an earlier request that edits made while `asking` was open removed or rewrote."""

    asking: Asking
    row: RecordedRequest
    change: RecordedChange
    cell_id: str


def reversals(
    rows: Sequence[RecordedRequest], cells: Mapping[str, RuntimeCell], asking: Asking
) -> list[Reversal]:
    """The recorded changes that unrecorded edits to cells `asking` changed or deleted removed or rewrote.

    `rows` are the recorded requests with their status against `cells`,
    the notebook's cells now. A change whose status is `unknown` is no
    reversal, so Lens never stops on what it cannot tell.
    """

    baseline = asking.baseline
    if baseline is None:
        return []
    found: list[Reversal] = []
    for row in rows:
        for change in row["changes"]:
            if (
                change["status"] not in ("removed", "rewritten")
                or change["changedBy"] != UNRECORDED
            ):
                continue
            cell_id = change["cellId"]
            if cell_id is None:
                deleted = _deleted(change, cells, baseline)
                if deleted is not None:
                    found.append(Reversal(asking, row, change, deleted))
                continue
            now = cells.get(cell_id)
            withheld = cell_id in baseline and baseline[cell_id] is None
            if now is not None and not withheld and baseline.get(cell_id) != now.code:
                found.append(Reversal(asking, row, change, cell_id))
    return found


def _deleted(
    change: RecordedChange,
    cells: Mapping[str, RuntimeCell],
    baseline: Mapping[str, str | None],
) -> str | None:
    """Return the cell of `baseline` that held `change` and the notebook no longer holds.

    A recorded cell ID can differ from the ID the cell has now, so the cell
    is the one whose code held every statement the change added. A cell
    already gone when the request opened, or whose source the host withheld
    then, holds none.
    """

    added = {
        statement["code"]
        for statement in change["statements"]
        if statement["change"] == "added"
    }
    if not added:
        return None
    return next(
        (
            cell_id
            for cell_id, code in baseline.items()
            if code is not None
            and cell_id not in cells
            and added <= set(code_facts(code).statements.texts.values())
        ),
        None,
    )


@dataclass(frozen=True, slots=True)
class Refusal:
    """Why a resolution must not close its requests, with the error code to raise."""

    code: Literal["unasked_reversal", "undoes_mismatch"]
    message: str


@dataclass(frozen=True, slots=True)
class Settlement:
    """What the rule decides about the edits made while requests were open.

    `reversals` lists every recorded change those edits removed or
    rewrote. `unasked` holds the ones the rule protects that `undoes`
    leaves out. `undone` maps each request to the changes it records as
    undone, those `undoes` names. `refusal` says why a resolution must not
    close the requests, or is None.
    """

    reversals: tuple[Reversal, ...]
    unasked: tuple[Reversal, ...]
    undone: Mapping[str, tuple[Undone, ...]]
    refusal: Refusal | None


def settle(
    rows: Sequence[RecordedRequest],
    cells: Mapping[str, RuntimeCell],
    asking: Sequence[Asking],
    undoes: Sequence[str] = (),
) -> Settlement:
    """Apply the rule to the edits made while each of `asking` was open.

    `rows` are the recorded requests with their status against `cells`,
    the notebook's cells now. `undoes` names the earlier requests, by ID or
    label, whose changes the resolver reports the requester agreed to
    undo. Every protected change the edits undid needs `undoes`, and
    `undoes` names only requests the edits undid.
    """

    found = tuple(
        reversal for each in asking for reversal in reversals(rows, cells, each)
    )
    named = set(undoes)

    def is_named(row: RecordedRequest) -> bool:
        return row["id"] in named or row["label"] in named

    unasked = tuple(
        reversal
        for reversal in found
        if not is_named(reversal.row) and protects(reversal.row, reversal.asking)
    )
    matched = {
        key
        for reversal in found
        for key in (reversal.row["id"], reversal.row["label"])
        if key in named
    }
    stray = next((key for key in undoes if key not in matched), None)
    refusal = (
        Refusal("unasked_reversal", unasked_message(unasked[0], cells))
        if unasked
        else Refusal(
            "undoes_mismatch",
            f"undoes names {stray!r}, but no edit made while these requests "
            "were open removed or rewrote what it added. Name only the "
            "requests whose changes the edits undid.",
        )
        if stray is not None
        else None
    )
    undone: dict[str, list[Undone]] = {}
    seen: set[tuple[str, str]] = set()
    for reversal in found:
        row, cell_id = reversal.row, reversal.cell_id
        if not is_named(row) or (row["id"], cell_id) in seen:
            continue
        seen.add((row["id"], cell_id))
        undone.setdefault(reversal.asking.id, []).append(
            Undone(request=row["id"], cell_id=cell_id)
        )
    return Settlement(
        reversals=found,
        unasked=unasked,
        undone={request_id: tuple(items) for request_id, items in undone.items()},
        refusal=refusal,
    )


def unasked_message(reversal: Reversal, cells: Mapping[str, RuntimeCell]) -> str:
    """Say which protected change `reversal` undid, whose it is, and how to go on."""

    asking, row, change = reversal.asking, reversal.row, reversal.change
    title = row["label"] or row["id"]
    now = cells.get(reversal.cell_id)
    cell = cell_label(reversal.cell_id, now, change["name"])
    author = row["author"]["name"] if row["author"] else "someone else"
    standing = row["standing"]["value"] if row["standing"] else "unset"
    did = (
        f"deleted {cell}, which held what {title} added"
        if now is None
        else f"removed what {title} added to {cell}"
        if change["status"] == "removed"
        else f"rewrote what {title} added to {cell}"
    )
    return (
        f"Edits made while {asking.title} is open {did}. "
        f"{author} asked for {title}, and its standing is {standing}. "
        f"Restore it, or ask {asked(asking)} and pass undoes=[{title!r}] "
        "once they agree to undo it."
    )


def asked(asking: Asking) -> str:
    """Name the person whose agreement an agent needs, who made the open request."""

    if asking.requester is None:
        return f"the person who made {asking.title}"
    return asking.requester.name


def verdict(row: RecordedRequest, change: RecordedChange, asking: Asking) -> Verdict:
    """Apply the rule to one change of an earlier request."""

    if change["status"] == "unknown":
        return "unknown"
    if change["status"] in ("removed", "rewritten"):
        by = change["changedBy"]
        recorded = by is not None and by != UNRECORDED and not by.startswith("edit-")
        return "leave" if recorded else "restore"
    standing = row["standing"]
    if standing is not None and standing["value"] == "withdrawn":
        return "free"
    if protects(row, asking):
        return "ask"
    author = row["author"]
    return "own" if author is not None and _same(author, asking.requester) else "keep"


def _same(author: RecordedActor, requester: RecordActor | None) -> bool:
    """Whether the request's author is the requester, by identity."""

    return (
        requester is not None
        and (
            author["kind"],
            author["source"],
            author["id"],
        )
        == requester.key
    )
