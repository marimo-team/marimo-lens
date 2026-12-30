"""Who wrote the code of the request's cells and upstream, joined across sources."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from ...bounds import parse_timestamp
from ...types import RecordedEvidence, RecordedRequest
from .view import ROWS, Section, View, quote, span

_PER_SOURCE = 4
_HEADING = (
    "Who wrote these cells, from version control and the Lens record, "
    "the request's own cells first:"
)


def render(view: View) -> str:
    """Show the section only when a source beside the record has items.

    A notebook outside version control then reads as it would without it. An
    item that names a request the record shows joins that request's line.
    Lines on the request's own cells come first, then those of a confirmed
    request, then what wrote code the cells hold now, newest first, and each
    source shows at most `_PER_SOURCE` lines.
    """

    asked, reach = view.request["cellIds"], view.reach
    shown = view.cut["evidence"]
    if not shown:
        return ""
    rows: list[tuple[RecordedRequest, str]] = []
    for row in view.cut["earlier"]:
        cell_id = next(
            (
                change["cellId"]
                for change in row["changes"]
                if change["cellId"] in (reach or view.cells)
            ),
            None,
        )
        if cell_id is not None:
            rows.append((row, cell_id))
    named = {
        key: row["id"] for row, _ in rows for key in (row["id"], row["label"]) if key
    }
    linked: dict[str, list[str]] = {}
    ranked: list[tuple[tuple[bool, bool, bool, float], str, str]] = []
    for item in shown:
        if item["request"] in named:
            linked.setdefault(named[item["request"]], []).append(
                f"{item['source']} {item['id']}"
            )
            continue
        ranked.append(
            (
                _rank(item["cellIds"][0] in asked, None, item["kind"], item["at"]),
                item["source"],
                _evidence_line(view, item),
            )
        )
    for row, cell_id in rows:
        standing = row["standing"]["value"] if row["standing"] else None
        ranked.append(
            (
                _rank(cell_id in asked, standing, "wrote", row["resolvedAt"]),
                "lens",
                _request_line(view, row, cell_id, linked.get(row["id"], [])),
            )
        )
    ranked.sort(key=lambda entry: entry[0])
    taken: Counter[str] = Counter()
    lines: list[str] = []
    for _rank_key, source, line in ranked:
        if taken[source] < _PER_SOURCE and len(lines) < ROWS:
            taken[source] += 1
            lines.append(line)
    return "\n".join([_HEADING, *lines])


def _rank(
    asked: bool, standing: str | None, kind: str, at: str
) -> tuple[bool, bool, bool, float]:
    return (
        not asked,
        standing != "confirmed",
        kind == "replaced",
        -parse_timestamp(at).timestamp(),
    )


def _evidence_line(view: View, item: RecordedEvidence) -> str:
    where = view.label(item["cellIds"][0]) + (
        "" if item["lines"] is None else f" {span(*item['lines'])}"
    )
    said = quote(item["text"], 120)
    gone = ", none of it left" if item["kind"] == "replaced" else ""
    return (
        f"- {where}: {item['actor']['name']} {said} "
        f"({item['source']} {item['id']}, {item['at'][:10]}{gone})"
    )


def _request_line(
    view: View, row: RecordedRequest, cell_id: str, linked: Sequence[str]
) -> str:
    resolver = row["resolvedBy"]
    who = resolver["name"] if resolver else "An agent"
    said = quote(row["summary"] or row["note"], 120)
    label = row["label"] or row["id"]
    also = "".join(f", {reference}" for reference in linked)
    return (
        f"- {view.label(cell_id)}: {who} {said} "
        f"(Lens {label}, {row['resolvedAt'][:10]}{also})"
    )


SECTION = Section(title="who wrote these cells", render=render)
