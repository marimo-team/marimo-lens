"""Detached runtime records used by Lens context projection."""

from __future__ import annotations

import pathlib
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from ..bounds import utf16_prefix
from .controls import RuntimeControl
from .document import DocumentCell

MAX_NOTEBOOK_CELLS = 1_000
MAX_REPORTED_OMITTED_CELL_IDS = 16


@dataclass(frozen=True, slots=True)
class RuntimeCell:
    """One cell with its code, the names it binds and reads, and its direct parents.

    `names_known` is False when `defs` and `refs` may not describe
    `code`, as for a cell the kernel never compiled or compiled before an
    edit. `parents_known` is False when `upstream_cell_ids` may leave out
    or name parents the current notebook does not have. Each unknown tuple is
    empty. `stale` is True when the output is older than the cell's code
    or the values it read, False when it is not, and None when Lens cannot
    tell.
    """

    id: str
    code: str
    defs: tuple[str, ...]
    refs: tuple[str, ...]
    upstream_cell_ids: tuple[str, ...]
    language: str
    name: str | None = None
    runtime_state: str | None = None
    run_result_status: str | None = None
    stale: bool | None = None
    # The first and last line of the cell's definition in the notebook file,
    # when Lens read the file. A kernel's cells carry none.
    lines: tuple[int, int] | None = None
    names_known: bool = True
    parents_known: bool = True


@dataclass(frozen=True, slots=True)
class WithheldCell:
    """A document cell whose source the host withholds.

    The cell is in the notebook, and Lens holds no code for it. `defs`,
    `refs`, and `upstream_cell_ids` follow a `RuntimeCell`'s rules,
    and the run fields keep what the kernel last reported for the cell.
    """

    id: str
    name: str | None
    defs: tuple[str, ...] = ()
    refs: tuple[str, ...] = ()
    upstream_cell_ids: tuple[str, ...] = ()
    runtime_state: str | None = None
    run_result_status: str | None = None
    stale: bool | None = None
    names_known: bool = False
    parents_known: bool = False


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    """The notebook's cells with their dataflow, read at one moment.

    `complete` is true when `cells` are every cell of the host document,
    in its order with its code, so a cell missing from them is deleted. A
    kernel Lens cannot follow lists only the cells its graph registered, and
    a document that withholds a cell's source is not complete. `withheld`
    holds those cells in document order: they are in the notebook and
    absent from `cells`.
    """

    available: bool
    filename: str
    reason: str
    available_cell_ids: frozenset[str]
    cells: tuple[RuntimeCell, ...]
    controls: tuple[RuntimeControl, ...]
    complete: bool = False
    withheld: tuple[WithheldCell, ...] = ()
    omitted_cell_ids: tuple[str, ...] = ()
    omitted_cell_count: int = 0
    cell_truncated_output_ids: frozenset[str] = frozenset()
    control_truncated_output_ids: frozenset[str] = frozenset()
    control_incomplete_output_ids: frozenset[str] = frozenset()

    def notebook_cells(self) -> dict[str, RuntimeCell]:
        """Return the cells by ID."""

        return {cell.id: cell for cell in self.cells}

    def holds(self, cell_id: str) -> bool:
        """Whether the notebook has the cell, though its source may be withheld or left out."""

        return (
            any(cell.id == cell_id for cell in (*self.cells, *self.withheld))
            or cell_id in self.omitted_cell_ids
        )


_MAX_LISTED_CELLS = 24


def listed_cells(snapshot: RuntimeSnapshot) -> str:
    """The notebook's cells by ID and name, for an error that a cell was not found."""

    cells = snapshot.cells
    listed = ", ".join(cell_label(cell.id, cell) for cell in cells[:_MAX_LISTED_CELLS])
    more = len(cells) - _MAX_LISTED_CELLS
    return f"{listed}, and {more} more" if more > 0 else listed or "none"


def cell_label(
    cell_id: str, cell: RuntimeCell | WithheldCell | None, name: str | None = None
) -> str:
    """Name a cell for an agent: its ID, with its name or else the names it defines.

    `name` stands in when the snapshot has no name for the cell, such as a
    name the record kept.
    """

    return named_cell(
        cell_id, (cell.name if cell else None) or name, cell.defs if cell else ()
    )


def named_cell(cell_id: str, name: str | None, defines: Sequence[str]) -> str:
    """Name a cell by its ID, with its name or else the names it defines."""

    if name:
        return f"`{cell_id}` ({name})"
    if defines:
        shown = ", ".join(defines[:3]) + (", ..." if len(defines) > 3 else "")
        return f"`{cell_id}` (defines {shown})"
    return f"`{cell_id}`"


RuntimeCellStatus = Literal["available", "missing", "unavailable"]
CellState = Literal["idle", "stale", "failed", "queued", "running", "disabled"]


def cell_state(cell: RuntimeCell | WithheldCell) -> CellState:
    """Return how far a cell's output reflects its current code."""

    if cell.runtime_state in {"queued", "running"}:
        return "queued" if cell.runtime_state == "queued" else "running"
    if (
        cell.runtime_state == "disabled-transitively"
        or cell.run_result_status == "disabled"
    ):
        return "disabled"
    if cell.stale:
        return "stale"
    if cell.run_result_status in {
        "exception",
        "marimo-error",
        "interrupted",
        "cancelled",
    }:
        return "failed"
    return "idle"


def notebook_name(filename: str) -> str:
    return pathlib.Path(filename).name if filename else ""


def upstream_order(
    cell_ids: Sequence[str],
    parents_by_id: Mapping[str, Sequence[str]],
) -> dict[str, int]:
    """Return `cell_ids` and their ancestors, nearest first, each with its steps upstream."""

    steps = {cell_id: 0 for cell_id in cell_ids if cell_id in parents_by_id}
    queue = deque(steps)
    while queue:
        cell_id = queue.popleft()
        for parent_id in parents_by_id[cell_id]:
            if parent_id in parents_by_id and parent_id not in steps:
                steps[parent_id] = steps[cell_id] + 1
                queue.append(parent_id)
    return steps


def cell_name(value: object) -> str | None:
    """Return a cell's name as the notebook shows it, or None for an unnamed cell.

    marimo stores a top-level function or class cell under its name with a
    `*` prefix, which is no name a person or agent writes.
    """

    if not isinstance(value, str):
        return None
    name = value.removeprefix("*")
    return name if name not in {"", "_", "__"} else None


def cell_names(cells: Iterable[RuntimeCell | DocumentCell]) -> dict[str, str | None]:
    """Return the names of the supplied cells by ID, with None for unnamed cells.

    The requests sheet names where a row's request lives in its tooltip. A
    cell listed with None is unnamed, and a cell missing here is gone.
    """

    return {
        cell.id: None
        if (name := cell_name(cell.name)) is None
        else utf16_prefix(name, 256)
        for cell in cells
    }
