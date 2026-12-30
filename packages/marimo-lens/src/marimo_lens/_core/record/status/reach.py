"""Say what a present change can reach through the notebook's dataflow.

A present change has an effect. It is unknown when the change's statements
may modify in place an object the cell reads from another cell, which marimo's
graph does not follow. It is shadowed when every statement it added assigns
names that a later statement assigns again before anything reads them.
Otherwise, for a request that pointed at cells, it reaches them when its cell
is one of them, feeds them, or reads them, and is detached when its cell does
none of that.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, TypeAlias, cast

from ...notebook.mutations import shared
from ...notebook.snapshot import RuntimeCell, cell_label, upstream_order
from ...notebook.statements import CodeFacts, TopStatement
from ...types import RecordedChange, RecordedEdit, RecordedRequest

Row: TypeAlias = RecordedRequest | RecordedEdit


def effect(
    added: Mapping[str, int],
    after: CodeFacts,
    now: CodeFacts,
    current: RuntimeCell | None,
    related: frozenset[str] | None,
    imports: frozenset[str],
) -> tuple[Literal["reaches", "detached", "shadowed", "unknown"] | None, str | None]:
    """Return whether a present change can take effect, and why when it cannot."""

    # marimo follows names, not mutations, so the code cannot show
    # whether the cells that read a changed object see the change.
    mutated = sorted(
        shared({each for key in added for each in after.mutates.get(key, ())}, imports)
    )
    if mutated:
        names = ", ".join(f"`{name}`" for name in mutated)
        return "unknown", (
            f"The change may modify {names} in place, which the cell reads "
            "from another cell, and marimo reruns no cell for that."
        )
    shadowed = _shadowed(added, now)
    if shadowed:
        names = ", ".join(f"`{name}`" for name in sorted(shadowed))
        return "shadowed", (
            f"The cell assigns {names} again before anything reads what "
            "the change assigned."
        )
    if related is None or current is None:
        return None, None
    if current.id in related:
        return "reaches", None
    return "detached", (
        f"{cell_label(current.id, current, None)} neither feeds nor reads the "
        "cells the request pointed at."
    )


def children(parents: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """Map each cell to the cells that read it."""

    found: dict[str, list[str]] = {cell_id: [] for cell_id in parents}
    for cell_id, ancestors in parents.items():
        for parent in ancestors:
            if parent in found:
                found[parent].append(cell_id)
    return found


def related(
    cell_ids: Sequence[str],
    parents: Mapping[str, Sequence[str]],
    readers: Mapping[str, Sequence[str]],
) -> frozenset[str]:
    """Return `cell_ids` with every cell that feeds them or reads them."""

    return frozenset(
        (
            *cell_ids,
            *upstream_order(cell_ids, parents),
            *upstream_order(cell_ids, readers),
        )
    )


def reaching(row: Row, asked: Sequence[str], closure: set[str]) -> Row:
    """Copy `row` with each change's reach to the `asked` cells."""

    def reach(cell_id: str | None) -> Literal["cell", "upstream", "unrelated"]:
        if cell_id in asked:
            return "cell"
        return "upstream" if cell_id in closure else "unrelated"

    changes: list[RecordedChange] = [
        {**change, "reach": reach(change["cellId"])} for change in row["changes"]
    ]
    return cast("Row", {**row, "changes": changes})


def _shadowed(added: Mapping[str, int], now: CodeFacts) -> frozenset[str]:
    """Return what the added statements assign, when each is assigned again unread.

    Every added statement must be a top-level assignment in `now` whose
    names a later statement assigns again before any statement reads them.
    Otherwise nothing is returned.
    """

    names: set[str] = set()
    for key in added:
        positions = [at for at, each in enumerate(now.top) if each.key == key]
        if not positions:
            return frozenset()
        for at in positions:
            binds = now.top[at].assigns
            if not binds or not all(
                _assigned_again(now.top[at + 1 :], name) for name in binds
            ):
                return frozenset()
            names |= binds
    return frozenset(names)


def _assigned_again(later: Sequence[TopStatement], name: str) -> bool:
    for each in later:
        if name in each.reads:
            return False
        if name in each.assigns:
            return True
    return False
