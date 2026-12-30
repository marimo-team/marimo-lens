"""Derive cell results and input freshness from a marimo host snapshot."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

import msgspec
from marimo._core import protocol

from ..._core.notebook.document import DocumentCell, Freshness
from ..._core.notebook.snapshot import cell_name

_EARLIEST = datetime.min.replace(tzinfo=UTC)


class _Outcome(msgspec.Struct, frozen=True):
    kind: str
    reason: str | None = None


class _Revision(msgspec.Struct, frozen=True):
    execution_id: str
    update: int


class _State(msgspec.Struct, frozen=True):
    status: str
    completed_at: datetime | None = None
    outcome: _Outcome | None = None
    depends_on: dict[str, _Revision | None] = msgspec.field(default_factory=dict)


class Execution(msgspec.Struct, frozen=True):
    id: str
    cell_id: str | None
    code_fingerprint: str
    state: _State


class Variable(msgspec.Struct, frozen=True):
    """A variable's binding, without the preview or type of its value."""

    id: str
    name: str
    execution_id: str
    revision: _Revision


def result_cells(
    order: Sequence[str],
    cells: Mapping[str, protocol.Cell],
    executions: Mapping[str, Execution],
    variables: Mapping[str, Variable],
) -> dict[str, DocumentCell]:
    """Project the latest completed result onto each cell in document order."""

    results = _result(executions)
    verdicts = _freshness(
        results,
        executions,
        variables,
        {cell_id: cell.code_fingerprint for cell_id, cell in cells.items()},
    )
    found: dict[str, DocumentCell] = {}
    for cell_id in order:
        cell = cells[cell_id]
        result = results.get(cell_id)
        outcome = result.state.outcome if result is not None else None
        found[cell_id] = DocumentCell(
            id=cell.id,
            code=cell.code,
            name=cell_name(cell.name),
            etag=cell.etag,
            fingerprint=cell.code_fingerprint,
            ran=None if result is None else result.code_fingerprint,
            failed=outcome is not None and outcome.kind == "failed",
            freshness="unknown" if result is None else verdicts[result.id],
        )
    return found


def _result(executions: Mapping[str, Execution]) -> dict[str, Execution]:
    """Each cell's result: its latest completed execution that a later one did not supersede.

    A snapshot taken during a rerun can hold a cell's previous result beside
    the new execution, in either order, so the completion time decides.
    """

    found: dict[str, Execution] = {}
    for execution in executions.values():
        state = execution.state
        if (
            execution.cell_id is None
            or state.status != "completed"
            or (state.outcome is not None and state.outcome.reason == "superseded")
        ):
            continue
        held = found.get(execution.cell_id)
        if held is None or _order(execution) > _order(held):
            found[execution.cell_id] = execution
    return found


def _order(execution: Execution) -> tuple[datetime, str]:
    return (execution.state.completed_at or _EARLIEST, execution.id)


_REASONS: tuple[Freshness, ...] = ("replaced", "updated", "edited")
"""The reasons a result is outdated, in the order the host picks the first that applies."""


def _freshness(
    results: Mapping[str, Execution],
    executions: Mapping[str, Execution],
    variables: Mapping[str, Variable],
    fingerprints: Mapping[str, str],
) -> dict[str, Freshness]:
    """Each result's freshness by execution ID, as the host protocol defines it.

    A result is current when its cell still holds the code it ran and every
    dependency holds the revision it read, bound by a current execution. A
    dependency bound by an execution the records leave out, or by one on a
    cycle, leaves the result unknown unless another reason outdates it.
    """

    by_name: dict[str, list[Variable]] = {}
    for variable in variables.values():
        by_name.setdefault(variable.name, []).append(variable)

    def inputs(execution: Execution) -> tuple[set[Freshness], list[str]]:
        """The reasons `execution` is outdated on its own, and its binders' IDs."""

        reasons: set[Freshness] = set()
        binders: list[str] = []
        cell_id = execution.cell_id
        if cell_id is None or fingerprints.get(cell_id) != execution.code_fingerprint:
            reasons.add("edited")
        for name, revision in execution.state.depends_on.items():
            bound = by_name.get(name, ())
            if revision is None:
                if bound:
                    reasons.add("replaced")
                continue
            match = next(
                (v for v in bound if v.revision.execution_id == revision.execution_id),
                None,
            )
            if match is None or match.revision.update < revision.update:
                reasons.add("replaced")
            elif match.revision.update > revision.update:
                reasons.add("updated")
            else:
                binders.append(match.execution_id)
        return reasons, binders

    verdicts: dict[str, Freshness] = {}
    visiting: set[str] = set()
    for root in results.values():
        # Walk the binders depth first without recursion, since a chain of
        # cells can be longer than Python's recursion limit.
        stack = [root.id]
        while stack:
            execution_id = stack[-1]
            if execution_id in verdicts:
                stack.pop()
                continue
            execution = executions.get(execution_id)
            if execution is None or execution.state.status != "completed":
                verdicts[execution_id] = "unknown"
                stack.pop()
                continue
            reasons, binders = inputs(execution)
            waiting = [
                binder
                for binder in binders
                if binder not in verdicts and binder not in visiting
            ]
            if waiting and execution_id not in visiting:
                visiting.add(execution_id)
                stack.extend(waiting)
                continue
            # A binder still on the walk sits on a cycle, which has no verdict.
            reasons.update(verdicts.get(binder) or "unknown" for binder in binders)
            verdicts[execution_id] = _verdict(reasons)
            visiting.discard(execution_id)
            stack.pop()
    return verdicts


def _verdict(found: set[Freshness]) -> Freshness:
    """The first reason that outdates a result, else unknown or current."""

    for reason in _REASONS:
        if reason in found:
            return reason
    return "unknown" if "unknown" in found else "current"
