"""Name the part of its cells a selection request pointed at, and relate earlier rows to it.

A cell can render several charts, tables, or images, and the same part can
render in several documents or DOM targets, so a cell ID alone cannot tell
whether two requests were about the same thing. Two facts name a part in
every rendering. `values` says what the target shows of its cells: a whole
output, or one value. `output` and `id` are the authored
`data-marimo-lens-output` and `data-marimo-lens-part` identities, which
tell apart the several things one cell or value draws. A part identity is
scoped to its output, so two charts of one cell can each hold a part
`"2012"`. The rest describes one rendering: the document, its view and
source, the DOM root, the path to the element under the mark, the text that
element showed, and where the mark sat. Within one rendering of one view the
element path names a part too, and equal text at another path proves nothing,
since two rows or labels can show the same words.
"""

from __future__ import annotations

import ast
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal

from ..notebook.normal import parse
from ..types import (
    CutRelation,
    CutRequest,
    RecordedPart,
    RecordedRequest,
)

PartMatch = Literal["same-part", "other-part", "uncertain"]

_LOCATOR = "[data-marimo-lens-target-id="


def authored_selector(selector: str) -> str | None:
    """Return a DOM target's `selector` when the page's source can hold it.

    An element without a unique ID gets a locator from the browser that lasts
    one page load, which names nothing an agent can look for.
    """

    return None if selector.startswith(_LOCATOR) else selector


def part_of(
    target: Mapping[str, Any],
    anchor: Mapping[str, Any],
    output: str | None,
    part: str | None,
) -> RecordedPart:
    """Return the part a selection's JSON `target` and `anchor` and its `output` and `part` identities point at."""

    kind = target["kind"]
    frame = anchor.get("frame") or {}
    at = [anchor["x"], anchor["y"]]
    if anchor["kind"] == "rect":
        at += [anchor["width"], anchor["height"]]
    return RecordedPart(
        on="dom" if kind == "dom" else "code" if kind == "code" else "output",
        values=[source["selector"] for source in target["sources"]]
        if kind == "dom"
        else []
        if kind == "code"
        else [None],
        output=output,
        id=part,
        document=target.get("documentPath"),
        view=target.get("viewKey"),
        source=target.get("sourceKey"),
        hostPage=target.get("hostPage") is True,
        selector=target.get("domSelector"),
        element=frame.get("path"),
        text=frame.get("text") or target.get("text"),
        at=at,
    )


def compare(
    first: RecordedPart, second: RecordedPart, shown: str | None = None
) -> PartMatch:
    """Say whether two parts of the same cells are one part, another, or cannot tell.

    A cell's code is another part than its output. Authored outputs decide
    what two parts show when both carry one, and an output on one side only
    may name anything the other shows. Without one on either side, what the
    targets show decides: two on the same single value, or on one cell's
    whole output, show one thing in any rendering. `shown` is the value
    the cell's output is, when its code says so.

    Within one thing, part identities decide when both parts carry one, and
    a part identity beside a whole output may or may not be one part.
    Without them, an authored output is one part. The element under the mark
    refines the rest: the same path with the same text in one rendering is
    the same part. Equal text at another path, or other text at the same
    path or in another rendering, may be a row that moved or two rows that
    read alike, so it stays uncertain.
    """

    if (first["on"] == "code") != (second["on"] == "code"):
        return "other-part"
    outputs = first["output"], second["output"]
    authored = outputs != (None, None)
    if authored and None in outputs:
        return "uncertain"
    same = (
        outputs[0] == outputs[1]
        if authored
        else _same_value(first["values"], second["values"], shown)
    )
    if same is False:
        return "other-part"
    ids = first["id"], second["id"]
    if ids != (None, None):
        if None in ids:
            return "uncertain"
        return "same-part" if ids[0] == ids[1] else "other-part"
    if authored:
        return "same-part"
    texts = first["text"], second["text"]
    other_text = None not in texts and texts[0] != texts[1]
    if not _same_rendering(first, second):
        return "same-part" if same and not other_text else "uncertain"
    if first["element"] != second["element"]:
        return (
            "uncertain"
            if texts[0] is not None and texts[0] == texts[1]
            else "other-part"
        )
    if other_text:
        return "uncertain" if first["element"] is not None else "other-part"
    return "same-part"


def output_name(code: str) -> str | None:
    """Return the name `code` ends with, whose value is its cell's whole output."""

    try:
        statements = parse(code).body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    last = statements[-1] if statements else None
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Name):
        return last.value.id
    return None


def relation(
    request: CutRequest,
    row: RecordedRequest,
    upstream: Collection[str],
    shown: str | None,
) -> CutRelation | None:
    """Relate an earlier request's row to `request`, whose cells have `upstream` cells.

    `shown` names the value the output of the request's one cell is, or is
    None when its code does not say or the request has several cells.

    A selection on one of the request's cells compares parts with a selection
    request. A row that pointed at or changed one of those cells otherwise
    shares their producer, and one that reached only `upstream` cells is
    upstream. A row the cut keeps through neither, as when the record's
    dataflow differs from the snapshot's, stays uncertain.
    """

    cells = set(request["cellIds"])
    if not cells:
        return None
    pointed = set(row["cellIds"])
    if pointed & cells:
        own, other = request["part"], row["part"]
        if own is not None and other is not None:
            return compare(own, other, shown)
        return "same-producer"
    touched = pointed | {
        cell_id
        for change in row["changes"]
        for cell_id in (
            change["cellId"],
            *(
                moved
                for statement in change["statements"]
                for moved in statement["movedTo"]
            ),
        )
        if cell_id
    }
    if touched & cells:
        return "same-producer"
    return "upstream" if touched & set(upstream) else "uncertain"


def _same_value(
    first: Sequence[str | None], second: Sequence[str | None], shown: str | None
) -> bool | None:
    """Whether two targets on one cell show one value, or None when nothing says.

    A value inside another, as `report.total` in `report`, is neither the
    same nor another.
    """

    if len(first) != 1 or len(second) != 1:
        return None
    if first[0] == second[0]:
        return True
    one, other = first[0] or shown, second[0] or shown
    if one is None or other is None or _inside(one, other) or _inside(other, one):
        return None
    return one == other


def _inside(value: str, holder: str) -> bool:
    return value.startswith((f"{holder}.", f"{holder}["))


def _same_rendering(first: RecordedPart, second: RecordedPart) -> bool:
    # An element path is a path in one view's markup, and a cell's output can
    # render other markup in another view, as in a report beside the
    # notebook. A view the host names keeps its name across pages. An unnamed
    # one is its page path, which a host page can share with the editor.
    if first["on"] != second["on"]:
        return False
    if first["on"] == "code":
        return True
    return _rendering(first) == _rendering(second)


def _rendering(part: RecordedPart) -> tuple[object, ...]:
    view = part["view"]
    return (
        part["values"],
        view,
        part["source"],
        part["hostPage"],
        part["document"] if view is None else None,
        part["selector"],
    )
