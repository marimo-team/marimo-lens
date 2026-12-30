"""The earlier requests on the request's cells and upstream, with the rule's verdict on each change."""

from __future__ import annotations

from collections.abc import Mapping

from ...record.lines import RecordActor
from ...record.rule import VERDICTS, Asking, verdict
from ...record.status.chain import UNRECORDED
from ...record.status.wording import UNRECORDED_EDIT, shown_reach
from ...types import (
    CutEarlierRequest,
    CutRelation,
    RecordedChange,
    RecordedPart,
    RecordedRequest,
)
from .view import EARLIER_NOTE, Section, View, as_json, dom_target, quote

STATUS_MEANING = (
    "Present, removed, and rewritten say what the code shows now, not whether "
    "anyone still wants the change. Standing is what a person said."
)
_CHANGES = 4
_MOVED = 3
# Within a group, rows that may be on this part lead, and rows elsewhere follow.
_RANK: dict[CutRelation | None, int] = {
    "same-part": 0,
    "uncertain": 1,
    "same-producer": 2,
    None: 2,
    "other-part": 3,
    "upstream": 4,
}


def render(view: View) -> str:
    request, cut = view.request, view.cut
    earlier = cut["earlier"]
    if cut["coverage"] == "unreadable":
        return (
            "Earlier requests: Lens could not read the record, so it cannot "
            "say which requests came before. The record check LR005 says why."
        )
    # A request that names no cells still meets every recorded decision.
    scope = "on these cells and upstream" if request["cellIds"] else "in this notebook"
    if not earlier:
        if cut["coverage"] == "partial":
            return (
                f"Earlier requests {scope}: none in the newest part of the "
                "record, the part Lens read. Older lines may hold some."
            )
        return f"Earlier requests {scope}: none recorded."
    newest = earlier[::-1]
    author = request["author"]
    asking = Asking(
        id=request["id"],
        title=view.title,
        requester=None if author is None else RecordActor.model_validate(author),
    )
    # One part is no news, so this part leads, and rows name it, only beside
    # rows on other parts or rows Lens cannot place.
    distinct = any(row["relation"] in ("other-part", "uncertain") for row in earlier)
    # Then changes that feed this request lead, so the row limit never hides
    # them behind changes elsewhere that the same cells only trace. Within
    # each group, rows that may be on this part come before rows on another
    # part or upstream.
    ordered = sorted(
        newest,
        key=lambda row: (
            0
            if distinct and row["relation"] == "same-part"
            else 1
            if _feeds(row)
            else 2,
            _RANK[row["relation"]],
        ),
    )
    by_id = {row["id"]: row for row in earlier}
    order = (
        "those on this part first, then those that feed this request"
        if distinct and any(row["relation"] == "same-part" for row in earlier)
        else "those that feed this request first"
    )
    lines = [f"Earlier requests {scope}, {order}:"]
    # Rows run to a character allowance, so short rows list more requests.
    used = 0
    for row in ordered:
        line = (
            f"- {_request(row)}{_relation(row, distinct)}: "
            f"{_changes(view, row, by_id, asking)}"
        )
        if used + len(line) > view.budget // 2:
            break
        lines.append(line)
        used += len(line) + 1
    if len(lines) - 1 < len(earlier):
        more = (
            view.calls.request_history(view.title)
            if request["cellIds"]
            else view.calls.history
        )
        lines.append(f"- {len(earlier) - len(lines) + 1} more in {more}")
    if cut["coverage"] == "partial":
        lines.append(
            "Lens read only the newest part of the record, so older requests "
            "may be missing."
        )
    lines.append(STATUS_MEANING)
    return "\n".join(lines)


def _relation(row: CutEarlierRequest, distinct: bool) -> str:
    """Say where a row pointed, beside this request's part, when that is news."""

    relation = row["relation"]
    part = row["part"]
    if relation == "same-part":
        return " on this part" if distinct else ""
    if relation == "other-part" and part is not None:
        return f" on another part, {_part_name(part)}"
    if relation == "uncertain":
        if part is None:
            return " on cells this request's dataflow does not reach now"
        return f" on {_part_name(part)}, which may or may not be this part"
    return ""


def _part_name(part: RecordedPart) -> str:
    if part["output"] is not None:
        output = f"the output {as_json(part['output'])}"
        return (
            output
            if part["id"] is None
            else f"the part {as_json(part['id'])} of {output}"
        )
    if part["id"] is not None:
        return f"the part {as_json(part['id'])}"
    if part["text"] is not None:
        return f"the element showing {quote(part['text'], 80)}"
    if part["element"] is not None:
        return f"`{part['element']}`"
    if part["on"] == "code":
        return "its code"
    if part["selector"] is not None:
        return dom_target(part["selector"])
    return "the output itself"


def _feeds(row: RecordedRequest) -> bool:
    return any(change["reach"] in ("cell", "upstream") for change in row["changes"])


def _changes(
    view: View,
    row: CutEarlierRequest,
    rows: Mapping[str, RecordedRequest],
    asking: Asking,
) -> str:
    if not row["changes"]:
        where = "cells upstream" if row["relation"] == "upstream" else "these cells"
        return f"pointed at {where} and changed none"
    parts: list[str] = []
    for change in row["changes"][:_CHANGES]:
        rule = f" (rule: {VERDICTS[verdict(row, change, asking)]})"
        cell_id = change["cellId"]
        if cell_id:
            where = view.label(cell_id, change["name"])
        elif change["status"] == "unknown":
            where = "a cell Lens cannot locate"
        else:
            where = "a deleted cell"
        if reach := shown_reach(change):
            where += f" ({reach})"
        if change["status"] == "present":
            # The line already names the cell, so a detached change needs no reason.
            effect = (
                f", {change['effect']}"
                if change["effect"] in ("detached", "shadowed", "unknown")
                else ""
            )
            if change["effect"] in ("shadowed", "unknown"):
                effect += f": {change['reason']}"
            parts.append(f"present on {where}{effect}{rule}")
        elif change["status"] in ("removed", "rewritten"):
            holders = list(
                dict.fromkeys(
                    cell_id
                    for statement in change["statements"]
                    for cell_id in statement["movedTo"]
                )
            )
            moved = (
                f", code now in {', '.join(view.label(c) for c in holders[:_MOVED])}"
                if holders
                else ""
            )
            parts.append(
                f"{change['status']} on {where}"
                f"{_changed_by(view, change, cell_id, rows)}{moved}{rule}"
            )
        else:
            # The brief holds no code, so history() shows the statement then and now.
            edited = (
                f", edited{_changed_by(view, change, cell_id, rows)}"
                if any(each["now"] == "edited" for each in change["statements"])
                else ""
            )
            parts.append(f"unknown on {where}{edited}{rule}")
    if len(row["changes"]) > _CHANGES:
        parts.append(f"{len(row['changes']) - _CHANGES} more changes")
    return "; ".join(parts)


def _changed_by(
    view: View,
    change: RecordedChange,
    cell_id: str | None,
    rows: Mapping[str, RecordedRequest],
) -> str:
    """Name the request or edit that removed, rewrote, or edited a change, and the other cells a request changed.

    A request that removed a change while it rewrote other cells, such as a
    refactor into a new function cell, often carried the lost logic there.
    """

    by = change["changedBy"]
    if by is None:
        return ""
    if by == UNRECORDED:
        return f" by {UNRECORDED_EDIT}"
    if by.startswith("edit-"):
        return f" by {by}, an edit outside any resolved request"
    changer = rows.get(by)
    if changer is None:
        return f" by {by}"
    others = [
        other["cellId"]
        for other in changer["changes"]
        if other["cellId"] and other["cellId"] != cell_id
    ]
    title = changer["label"] or changer["id"]
    if not others:
        return f" by {title}"
    changed = ", ".join(view.label(other) for other in others[:_MOVED])
    return f" by {title}, which also changed {changed}"


def _request(row: RecordedRequest) -> str:
    title = row["label"] or row["id"]
    note = f" {quote(row['note'], EARLIER_NOTE)}" if row["note"] else ""
    resolved = row["resolvedAt"][:16].replace("T", " ")
    author = f", by {row['author']['name']}" if row["author"] else ""
    resolver = f", resolved by {row['resolvedBy']['name']}" if row["resolvedBy"] else ""
    standing = row["standing"]
    said = (
        f", {standing['value']} by {standing['author']['name']}"
        if standing
        else ", standing unset"
    )
    proposal = row["proposal"]
    if proposal is not None:
        said += (
            f", {proposal['value']} proposed by "
            f"{proposal['by']['name']} and unconfirmed"
        )
    return f"{title} ({row['channel']}, {resolved}{author}{resolver}{said}){note}"


SECTION = Section(title="earlier requests", render=render)
