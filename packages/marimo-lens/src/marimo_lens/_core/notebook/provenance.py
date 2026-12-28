"""Resolve producing cells to bounded marimo DAG provenance."""

from __future__ import annotations

import heapq
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .snapshot import MAX_REPORTED_OMITTED_CELL_IDS, upstream_order

if TYPE_CHECKING:
    from .controls import RuntimeControl
    from .snapshot import RuntimeCell, RuntimeSnapshot

MAX_RELEVANT_CELLS = 64
MAX_TEXT_SOURCE_CHARACTERS = 24_000


@dataclass(frozen=True, slots=True)
class ProvenanceCell:
    cell: RuntimeCell
    roles: tuple[str, ...]
    code: str


@dataclass(frozen=True, slots=True)
class Provenance:
    cells: tuple[ProvenanceCell, ...]
    steps: Mapping[str, int]
    omitted_cell_ids: tuple[str, ...]
    omitted_cell_count: int
    truncated_cell_ids: tuple[str, ...]


def resolve_provenance(
    snapshot: RuntimeSnapshot,
    producer_cell_ids: Sequence[str],
) -> Provenance:
    """Return producing cells and their bounded upstream closure."""

    cells_by_id = {cell.id: cell for cell in snapshot.cells}
    cell_order = {cell.id: index for index, cell in enumerate(snapshot.cells)}
    output_ids = list(dict.fromkeys(producer_cell_ids))
    output_core_ids = [
        output_id for output_id in output_ids if output_id in cells_by_id
    ]

    # Producing cells are mandatory evidence. Transitive parents use the
    # remaining context budget when many producers are selected.
    steps = upstream_order(
        output_core_ids,
        {cell_id: cell.upstream_cell_ids for cell_id, cell in cells_by_id.items()},
    )
    priority = list(steps)
    read = {
        parent for cell_id in steps for parent in cells_by_id[cell_id].upstream_cell_ids
    }
    selected_ids = priority[:MAX_RELEVANT_CELLS]
    local_omitted = priority[MAX_RELEVANT_CELLS:]
    snapshot_omissions_apply = bool(
        set(output_ids).intersection(snapshot.cell_truncated_output_ids)
    )
    snapshot_omitted_count = (
        snapshot.omitted_cell_count if snapshot_omissions_apply else 0
    )
    snapshot_omitted_ids = snapshot.omitted_cell_ids if snapshot_omissions_apply else ()
    omitted_cell_count = len(local_omitted) + snapshot_omitted_count
    omitted_ids = tuple(
        (*local_omitted, *snapshot_omitted_ids)[:MAX_REPORTED_OMITTED_CELL_IDS]
    )
    selected = set(selected_ids)
    topological_ids = _topological_order(selected, cells_by_id, cell_order)

    remaining_source = MAX_TEXT_SOURCE_CHARACTERS
    code_by_id: dict[str, str] = {}
    truncated_cell_ids: list[str] = []
    # Allocate source budget by relevance so a producer keeps its
    # source when a large distant ancestor consumes the remaining budget.
    for cell_id in selected_ids:
        code = cells_by_id[cell_id].code
        if len(code) <= remaining_source:
            code_by_id[cell_id] = code
            remaining_source -= len(code)
            continue
        code_by_id[cell_id] = code[:remaining_source]
        remaining_source = 0
        truncated_cell_ids.append(cell_id)

    cells = tuple(
        ProvenanceCell(
            cell=cells_by_id[cell_id],
            roles=(
                *(("producer",) if steps[cell_id] == 0 else ()),
                *(("upstream",) if cell_id in read else ()),
            ),
            code=code_by_id[cell_id],
        )
        for cell_id in topological_ids
    )
    return Provenance(
        cells=cells,
        steps=steps,
        omitted_cell_ids=omitted_ids,
        omitted_cell_count=omitted_cell_count,
        truncated_cell_ids=tuple(truncated_cell_ids),
    )


def rank_relevant_controls(
    snapshot: RuntimeSnapshot,
    provenance: Provenance,
    producer_cell_ids: Sequence[str],
) -> tuple[RuntimeControl, ...]:
    """Return controls ordered by their relevance to producing cells."""

    output_id_set = set(producer_cell_ids)
    cells_by_id = {cell.id: cell for cell in snapshot.cells}
    ranked: list[tuple[tuple[int, int, int], RuntimeControl]] = []

    for runtime_order, control in enumerate(snapshot.controls):
        direct = bool(output_id_set.intersection(control.cell_ids))
        nearest = min(
            (
                distance
                for cell_id, distance in provenance.steps.items()
                if control.name in cells_by_id[cell_id].refs
            ),
            default=None,
        )
        if nearest is None:
            if not direct:
                continue
            nearest = len(snapshot.cells) + 1
        rank = (0 if direct else 1, nearest, runtime_order)
        ranked.append((rank, control))

    ranked.sort(key=lambda item: item[0])
    return tuple(control for _rank, control in ranked)


def _topological_order(
    selected: set[str],
    cells_by_id: dict[str, RuntimeCell],
    cell_order: dict[str, int],
) -> list[str]:
    fallback = len(cell_order)
    indegree = {
        cell_id: sum(
            parent in selected for parent in cells_by_id[cell_id].upstream_cell_ids
        )
        for cell_id in selected
    }
    children: dict[str, list[str]] = {cell_id: [] for cell_id in selected}
    for child_id in selected:
        for parent_id in cells_by_id[child_id].upstream_cell_ids:
            if parent_id in selected:
                children[parent_id].append(child_id)

    ready = [
        (cell_order.get(cell_id, fallback), cell_id)
        for cell_id, degree in indegree.items()
        if degree == 0
    ]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        _rank, cell_id = heapq.heappop(ready)
        ordered.append(cell_id)
        for child_id in children[cell_id]:
            indegree[child_id] -= 1
            if indegree[child_id] == 0:
                heapq.heappush(
                    ready,
                    (cell_order.get(child_id, fallback), child_id),
                )

    if len(ordered) != len(selected):
        ordered.extend(
            sorted(
                selected - set(ordered),
                key=lambda cell_id: (cell_order.get(cell_id, fallback), cell_id),
            )
        )
    return ordered
