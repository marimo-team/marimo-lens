"""Gather what Lens knows about one request into a `Cut`, once.

A `Cut` is JSON-safe data: the request, the cells it depends on, the recorded
requests on them, the agents' marks, the checks, and what intent sources say.
The brief and the dataflow render from it alone, and `evaluation.cut()` returns
it, so every reader sees the same facts.
"""

from __future__ import annotations

import ast
import copy
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal, cast

from ..notebook.code_lines import follow_lines
from ..notebook.mutations import Mutation, shared
from ..notebook.normal import parse
from ..notebook.snapshot import (
    RuntimeCell,
    RuntimeSnapshot,
    WithheldCell,
    cell_state,
    upstream_order,
)
from ..notebook.statements import code_facts
from ..ports import IntentItem
from ..record.lines import RecordActor
from ..record.parts import output_name, part_of, relation
from ..types import (
    Coverage,
    Cut,
    CutCell,
    CutCellState,
    CutComment,
    CutEarlierRequest,
    CutMark,
    CutMutator,
    CutOtherRequest,
    CutReader,
    CutRequest,
    CutSelection,
    CutSnapshot,
    CutStep,
    Diagnostic,
    RecordedActor,
    RecordedEvidence,
    RecordedRequest,
    Target,
    TargetDescription,
)

_NAME = re.compile(r"[^\d\W]\w*")


@dataclass(frozen=True, slots=True)
class BriefRequest:
    """An open request as the cut describes it."""

    id: str
    channel: Literal["selection", "chat"]
    note: str
    cell_ids: tuple[str, ...]
    label: str | None = None
    selection: Mapping[str, Any] | None = None
    author: RecordActor | None = None


def gather(
    request: BriefRequest,
    snapshot: RuntimeSnapshot,
    *,
    reader: CutReader,
    others: Sequence[BriefRequest] = (),
    earlier: Sequence[RecordedRequest] = (),
    coverage: Coverage = "complete",
    marks: Sequence[Mapping[str, Any]] = (),
    checks: Sequence[Diagnostic] = (),
    evidence: Sequence[IntentItem] = (),
) -> Cut:
    """Return the cut for `request`, whose brief `reader` reads.

    `earlier` holds the recorded requests on the request's cells and upstream,
    and `coverage` says how much of the record Lens read. The cut keeps
    the `marks` and `evidence` on those cells, or all of them for a request
    that names no cells.
    """

    cells = snapshot.notebook_cells()
    steps, mutates = _dataflow(snapshot, cells, request.cell_ids)
    reach = {step["id"] for step in steps}
    kept_marks = [
        mark
        for mark in marks
        if not request.cell_ids or not reach.isdisjoint(mark["target"]["cellIds"])
    ]
    kept_evidence = [
        evidence_row(item)
        for item in evidence
        if not request.cell_ids or item.cell_id in reach
    ]
    asked = _request(request, cells)
    selection = asked["selection"]
    target = None if selection is None else selection["target"]
    named = {
        *reach,
        *(reader for step in steps for reader in step["readBy"]),
        *(mutator["id"] for mutator in mutates),
        *(
            source["cellId"]
            for source in (
                target["sources"] if target and target["kind"] == "dom" else ()
            )
        ),
        *(
            cell_id
            for row in earlier
            for change in row["changes"]
            for cell_id in (
                change["cellId"],
                *(to for each in change["statements"] for to in each["movedTo"]),
            )
        ),
        *(row["cellIds"][0] for row in kept_evidence),
        *(cell_id for mark in kept_marks for cell_id in mark["target"]["cellIds"]),
    }
    return Cut(
        request=asked,
        cells=[
            _cell(cell, traced=cell.id in reach)
            for cell in (*cells.values(), *snapshot.withheld)
            if cell.id in named
        ],
        unavailable=None if snapshot.available else snapshot.reason,
        dataflow=steps,
        mutates=mutates,
        earlier=_earlier(asked, earlier, steps, cells),
        coverage=coverage,
        evidence=kept_evidence,
        marks=[
            CutMark(
                label=str(mark["label"]),
                author=str(mark["author"]["name"]),
                cellIds=list(mark["target"]["cellIds"]),
                text=mark["target"].get("text"),
                note=str(mark["note"]),
                comments=len(mark["comments"]),
            )
            for mark in kept_marks
        ],
        checks=list(checks),
        others=[
            CutOtherRequest(
                id=other.id, label=other.label, channel=other.channel, note=other.note
            )
            for other in others
        ],
        reader=reader.copy(),
    )


def _dataflow(
    snapshot: RuntimeSnapshot, cells: Mapping[str, RuntimeCell], asked: Sequence[str]
) -> tuple[list[CutStep], list[CutMutator]]:
    """The asked cells and every cell upstream, and the cells outside that change their objects.

    The walk follows known parents, so a cell whose parents are unknown ends it.
    """

    nodes: dict[str, RuntimeCell | WithheldCell] = {
        **cells,
        **{cell.id: cell for cell in snapshot.withheld},
    }
    steps = upstream_order(
        asked, {cell_id: cell.upstream_cell_ids for cell_id, cell in nodes.items()}
    )
    # Nearly every cell reads the imports cell, so its readers say nothing about
    # what a change reruns.
    readers: dict[str, list[str]] = {
        cell_id: []
        for cell_id in steps
        if cell_id not in cells or not _imports_only(cells[cell_id].code)
    }
    for cell_id, cell in nodes.items():
        if cell_id not in steps:
            for parent_id in cell.upstream_cell_ids:
                if parent_id in readers:
                    readers[parent_id].append(cell_id)
    read = {name for cell_id in steps for name in nodes[cell_id].refs}
    mutates = [
        CutMutator(id=cell.id, names=sorted(changed))
        for cell in cells.values()
        # A cell can change only the objects it names, so only those cells parse.
        if cell.id not in steps
        and cell.language == "python"
        and not read.isdisjoint(_NAME.findall(cell.code))
        and (changed := _mutated(cell.code, cells) & read)
    ]
    return [
        CutStep(
            id=cell_id,
            distance=distance,
            parents=list(nodes[cell_id].upstream_cell_ids)
            if nodes[cell_id].parents_known
            else None,
            readBy=readers.get(cell_id, []),
        )
        for cell_id, distance in steps.items()
    ], mutates


def traced_cells(
    snapshot: RuntimeSnapshot, asked: Sequence[str]
) -> frozenset[str] | None:
    """The cells a change for a request about `asked` belongs to, or None for any cell.

    They are `asked`, every cell upstream, and the cells that change their
    objects in place. Any cell can count when `asked` is empty or marimo does
    not know a cell's parents.
    """

    steps, mutators = _dataflow(snapshot, snapshot.notebook_cells(), asked)
    if not steps or any(step["parents"] is None for step in steps):
        return None
    return frozenset(cell["id"] for cell in (*steps, *mutators))


def _mutated(code: str, cells: Mapping[str, RuntimeCell]) -> frozenset[str]:
    """Return the objects `code` may change in place, without what the notebook imports."""

    mutations = _mutations(code)
    named = {name for each in mutations for name in each if name is not None}
    # Only the cells that define those names can import them, so only they parse.
    imports = frozenset[str]().union(
        *(
            _imports(cell.code)
            for cell in cells.values()
            if not named.isdisjoint(cell.defs)
        )
    )
    return shared(mutations, imports)


@lru_cache(maxsize=4096)
def _mutations(code: str) -> frozenset[Mutation]:
    return frozenset().union(*code_facts(code).mutates.values())


@lru_cache(maxsize=4096)
def _imports(code: str) -> frozenset[str]:
    return code_facts(code).imports


@lru_cache(maxsize=4096)
def _imports_only(code: str) -> bool:
    try:
        body = parse(code).body
    except SyntaxError:
        return False
    return bool(body) and all(
        isinstance(node, (ast.Import, ast.ImportFrom, ast.Return)) for node in body
    )


def _earlier(
    request: CutRequest,
    rows: Sequence[RecordedRequest],
    steps: Sequence[CutStep],
    cells: Mapping[str, RuntimeCell],
) -> list[CutEarlierRequest]:
    """The earlier rows, each with its relation to `request` in the current dataflow."""

    upstream = {step["id"] for step in steps if step["distance"]}
    asked = request["cellIds"]
    cell = cells.get(asked[0]) if len(asked) == 1 else None
    shown = None if cell is None else output_name(cell.code)
    return [
        CutEarlierRequest(**row, relation=relation(request, row, upstream, shown))
        for row in rows
    ]


def _cell(cell: RuntimeCell | WithheldCell, *, traced: bool) -> CutCell:
    """A cell as the cut names it, with its state when it is traced.

    A traced cell is one of the request's cells or upstream, whose state
    explains the selected output.
    """

    lines = cell.lines if isinstance(cell, RuntimeCell) else None
    return CutCell(
        id=cell.id,
        name=cell.name,
        defines=list(cell.defs) if cell.names_known else None,
        reads=list(cell.refs) if cell.names_known else None,
        withheld=isinstance(cell, WithheldCell),
        lines=None if lines is None else list(lines),
        state=_state(cell) if traced else None,
    )


def _state(cell: RuntimeCell | WithheldCell) -> CutCellState:
    # A cell no kernel ran and no saved run covers reads as idle, which would
    # claim its output matches its code.
    unrun = (
        cell.runtime_state is None and cell.run_result_status is None and not cell.stale
    )
    return "unrun" if unrun else cell_state(cell)


def evidence_row(item: IntentItem) -> RecordedEvidence:
    """An intent item as the row `history(evidence=True)` and a cut show."""

    return RecordedEvidence(
        id=item.reference,
        channel="evidence",
        source=item.source,
        actor=RecordedActor(
            kind=item.actor.kind,
            source=item.actor.source,
            id=item.actor.id,
            name=item.actor.name,
        ),
        at=item.at,
        text=item.text,
        cellIds=[item.cell_id],
        kind=item.kind,
        lines=None if item.lines is None else list(item.lines),
        request=item.request,
    )


def _request(request: BriefRequest, cells: Mapping[str, RuntimeCell]) -> CutRequest:
    selection = request.selection
    author = request.author
    return CutRequest(
        id=request.id,
        label=request.label,
        channel=request.channel,
        author=None
        if author is None
        else RecordedActor(
            kind=author.kind, source=author.source, id=author.id, name=author.name
        ),
        note=request.note,
        cellIds=list(request.cell_ids),
        part=None
        if selection is None
        else part_of(
            selection["target"],
            selection["anchor"],
            selection.get("output"),
            selection.get("part"),
        ),
        selection=None if selection is None else _selection(selection, cells),
        comments=[
            CutComment(
                author=comment["author"]["name"],
                text=comment["text"],
            )
            for comment in (selection or {}).get("comments") or ()
        ],
    )


def _selection(
    selection: Mapping[str, Any], cells: Mapping[str, RuntimeCell]
) -> CutSelection:
    target = cast("Target", copy.deepcopy(selection["target"]))
    lines = target.get("lines") if target["kind"] == "code" else None
    cell = cells.get(target["cellIds"][0]) if target["cellIds"] else None
    found = None if lines is None or cell is None else follow_lines(cell.code, lines)
    snapshot = selection["snapshot"]
    hint = selection.get("domHint")
    return CutSelection(
        target=target,
        lines=None if found is None else list(found),
        domHint=None if hint is None else dict(copy.deepcopy(hint)),
        description=cast(
            "TargetDescription", copy.deepcopy(selection.get("description") or {})
        ),
        snapshot=CutSnapshot(
            status=snapshot["status"],
            width=snapshot.get("width"),
            height=snapshot.get("height"),
        ),
    )
