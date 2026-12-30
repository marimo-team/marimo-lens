"""Join the record's lines with one snapshot into the rows every reader shares.

`RecordStatus` computes each line's row on first need, and each target's
rows once, under its lock, so the brief, the requests sheet, `history()`,
and the checks share them.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from typing import Literal, cast

from ...bounds import parse_timestamp
from ...notebook.snapshot import (
    RuntimeCell,
    RuntimeSnapshot,
    cell_name,
    upstream_order,
)
from ...types import (
    RecordedChange,
    RecordedEdit,
    RecordedRequest,
    RecordedStatement,
)
from ..cells import CodeTable, CurrentCells
from ..lines import (
    DeliveryLine,
    EditLine,
    ProposalLine,
    ReadLine,
    RecordChange,
    ResolvedLine,
    StandingLine,
)
from .chain import UNRECORDED, Chain, Chains, Key, row_id, traced
from .judge import Judge, Reading
from .reach import Row, children, effect, reaching, related
from .replies import Replies, recorded_actor

MAX_HISTORY_ROWS = 256
MAX_REPORTED_STATEMENTS = 8
MAX_MOVED_TO = 16


class RecordStatus:
    """Join recorded requests with one snapshot of the current notebook.

    Each cell's recorded versions are walked once into a chain, each line's
    row is computed on first need, and each target's rows once, so the brief,
    requests sheet, and `history()` share them. Callers copy the rows. `kernel`
    is the running kernel, or None when no recorded kernel is running.
    `proposals` are unanswered. A read applies to one resolution only.
    """

    __slots__ = (
        "_chains",
        "_children",
        "_current",
        "_imports",
        "_lines",
        "_lock",
        "_losses",
        "_positions",
        "_replies",
        "_rows",
        "_targets",
    )

    def __init__(
        self,
        lines: Sequence[ResolvedLine],
        snapshot: RuntimeSnapshot,
        *,
        edits: Sequence[EditLine] = (),
        texts: Mapping[str, str],
        kernel: str | None,
        codes: CodeTable,
        standings: Sequence[StandingLine] = (),
        proposals: Sequence[ProposalLine] = (),
        deliveries: Sequence[DeliveryLine] = (),
        reads: Sequence[ReadLine] = (),
    ) -> None:
        # A line is appended when its write lands, which can trail a later
        # resolution in another Lens. Status follows resolution order.
        timed = sorted(
            (
                *((parse_timestamp(line.at), line) for line in lines),
                *((parse_timestamp(line.at), line) for line in edits),
            ),
            key=lambda pair: pair[0],
        )
        self._lines = tuple(line for _, line in timed)
        self._replies = Replies(
            self._lines,
            standings=standings,
            proposals=proposals,
            deliveries=deliveries,
            reads=reads,
        )
        self._positions = {id(line): index for index, line in enumerate(self._lines)}
        self._losses: dict[int, int] = {}
        self._current = CurrentCells(snapshot, kernel=kernel, codes=codes)
        self._chains = Chains(self._lines, self._current, texts=texts, kernel=kernel)
        self._imports = frozenset[str]().union(
            *(
                self._current.codes.facts(cell.code).imports
                for cell in self._current.cells.values()
            )
        )
        self._rows: dict[int, tuple[Row, frozenset[str]]] = {}
        self._targets: dict[tuple[tuple[str, ...] | None, bool], list[Row]] = {}
        self._children: dict[str, list[str]] | None = None
        self._lock = threading.Lock()

    @property
    def cells(self) -> Mapping[str, RuntimeCell]:
        """The notebook's cells by ID, as the snapshot this status judges showed them."""

        return self._current.cells

    @staticmethod
    def inputs(snapshot: RuntimeSnapshot) -> object:
        """Return the parts of `snapshot` a status depends on, for comparison."""

        return (
            snapshot.available,
            snapshot.complete,
            snapshot.omitted_cell_count,
            tuple(
                (cell.id, cell.code, cell.name, cell.upstream_cell_ids)
                for cell in snapshot.cells
            ),
        )

    def history(
        self, cell_ids: Sequence[str] | None, *, edits: bool = True
    ) -> list[Row]:
        """Return requests in order, and with `edits` the edits, at most the newest `MAX_HISTORY_ROWS`.

        With `cell_ids`, keep the rows whose changed or traced cells now
        are those cells or their upstream closure, or whose lost code now
        lives there, and give each change its `reach` to those cells.
        """

        key = None if cell_ids is None else tuple(cell_ids)
        with self._lock:
            rows = self._targets.get((key, edits))
            if rows is None:
                closure = (
                    None
                    if key is None
                    else {*key, *upstream_order(key, self._current.parents)}
                )
                # Newest first, so only the rows a target returns are computed.
                rows = []
                for index in reversed(range(len(self._lines))):
                    if not edits and isinstance(self._lines[index], EditLine):
                        continue
                    row, reached = self._row(index)
                    if closure is None or closure & reached:
                        rows.append(
                            row
                            if key is None or closure is None
                            else reaching(row, key, closure)
                        )
                        if len(rows) == MAX_HISTORY_ROWS:
                            break
                rows.reverse()
                self._targets[key, edits] = rows
            return rows

    def edits(self) -> tuple[EditLine, ...]:
        """Every edit line, in order."""

        return tuple(line for line in self._lines if isinstance(line, EditLine))

    def requests(self) -> list[tuple[ResolvedLine, RecordedRequest]]:
        """Return every resolution line with its row, in resolution order."""

        with self._lock:
            return [
                (line, cast("RecordedRequest", self._row(index)[0]))
                for index, line in enumerate(self._lines)
                if isinstance(line, ResolvedLine)
            ]

    def loss(self, line: ResolvedLine) -> Row | None:
        """The latest line known to have removed or rewritten one of this reply's changes."""

        index = self._positions[id(line)]
        with self._lock:
            self._row(index)
            changed = self._losses.get(index)
            return None if changed is None else self._row(changed)[0]

    def moved_by(self, by: str) -> frozenset[str]:
        """Return the cells that hold recorded code the line `by` took out of its cell."""

        positions = {
            index for index, line in enumerate(self._lines) if row_id(line) == by
        }
        found: set[str] = set()
        with self._lock:
            for index, line in enumerate(self._lines):
                if not isinstance(line, ResolvedLine):
                    continue
                for change in line.changes:
                    key = Key(index, change.cell_id, change.after)
                    chain, _ = self._chains.chain(key)
                    if not any(step.line_index in positions for step in chain.steps):
                        continue
                    row, moved = self._change(index, change, None)
                    if row["changedBy"] == by:
                        found.update(moved)
        return frozenset(found)

    def _row(self, index: int) -> tuple[Row, frozenset[str]]:
        row = self._rows.get(index)
        if row is None:
            row = self._rows[index] = self._request(index)
        return row

    def trace(self, line: ResolvedLine) -> dict[str, str | None]:
        """Map each cell a line pointed at to the current cell that continues it."""

        index = self._positions[id(line)]
        with self._lock:
            return {
                cell.cell_id: self._chains.now(Key(index, cell.cell_id, cell.code))
                for cell in traced(line)
            }

    def gone(self, line: ResolvedLine) -> list[str]:
        """Return the cells a line pointed at that the notebook no longer holds.

        A cell counts only when the snapshot establishes its absence, so a
        cell the snapshot cannot read or follow is never gone.
        """

        index = self._positions[id(line)]
        with self._lock:
            return [
                cell.cell_id
                for cell in traced(line)
                if self._chains.gone(Key(index, cell.cell_id, cell.code))
            ]

    def _request(self, index: int) -> tuple[Row, frozenset[str]]:
        """Return one line's row and every current cell it reaches."""

        line = self._lines[index]
        pointed = [
            cell_id
            for cell in traced(line)
            if (cell_id := self._chains.now(Key(index, cell.cell_id, cell.code)))
            is not None
        ]
        around = self._related(pointed) if pointed else None
        changes: list[RecordedChange] = []
        reached: set[str] = set(pointed)
        for change in line.changes:
            row, moved = self._change(index, change, around)
            changes.append(row)
            reached.update(moved)
            if row["cellId"]:
                reached.add(row["cellId"])
        if isinstance(line, EditLine):
            edit = RecordedEdit(
                id=row_id(line),
                channel="edit",
                actor=None if line.actor is None else recorded_actor(line.actor),
                startedAt=line.started_at,
                at=line.at,
                serving=list(line.serving),
                cellIds=list(
                    dict.fromkeys(
                        change["cellId"] for change in changes if change["cellId"]
                    )
                ),
                changes=changes,
            )
            return edit, frozenset(reached)
        return self._replies.row(line, pointed, changes), frozenset(reached)

    def _related(self, cell_ids: Sequence[str]) -> frozenset[str]:
        """Return `cell_ids` with every cell that feeds them or reads them."""

        parents = self._current.parents
        if self._children is None:
            self._children = children(parents)
        return related(cell_ids, parents, self._children)

    def _change(
        self, index: int, change: RecordChange, around: frozenset[str] | None
    ) -> tuple[RecordedChange, list[str]]:
        """Return a change's row and every other cell that holds its lost code.

        Each added statement is `present` unless the status rules count it
        lost, so a present change keeps every added statement `present`.
        `around` holds the cells the request pointed at with the cells
        that feed or read them, or is None when it pointed at none.
        """

        chains, codes = self._chains, self._current.codes
        before = chains.version(index, change.cell_id, change.before)
        start = Key(index, change.cell_id, change.after)
        after = chains.node(start).code
        chain, position = chains.chain(start)
        end = chain.end
        current = end.current
        row = RecordedChange(
            cellId=current.id if current else None,
            name=(current.name if current else None) or cell_name(change.name),
            status="unknown",
            changedBy=None,
            effect=None,
            reason=None,
            reach=None,
            statements=[],
        )
        if before.unknown or after.unknown:
            row["reason"] = "The record kept no code for this change."
            return row, []
        if end.now is None:
            row["reason"] = "Lens cannot see where the cell is in the notebook now."
            return row, []

        judge = Judge(codes, before.text, after.text, imports=self._imports)
        after_facts = codes.facts(after.text)
        now = judge.read(end.now.text)
        row["reason"] = now.reason
        if now.state == "unreadable":
            return row, []
        gone = [key for key, standing in now.lost.items() if standing is None]
        defined = set(after.defs)
        moved = {
            key: self._current.moved_to(
                current, key, after_facts.defines.get(key, frozenset()) & defined
            )
            for key in gone
        }
        if now.state != "present":
            by = self._changer(judge, chain, position, now.state)
            if isinstance(by, int):
                row["changedBy"] = row_id(self._lines[by])
                if now.state == "gone":
                    # A request can reopen. Its later reply may have changed nothing.
                    self._losses[index] = max(by, self._losses.get(index, by))
                # A refactor can move code into a helper under another name.
                # Look for it among the cells changed by that same line.
                moved |= {
                    key: self._taken_in(by, current, judge, key, end.now.text)
                    for key in gone
                    if not moved[key]
                }
            else:
                row["changedBy"] = by
        row["statements"] = _statements(judge, now, moved)
        if now.state == "present":
            row["status"] = "present"
            row["effect"], row["reason"] = effect(
                judge.added,
                after_facts,
                codes.facts(end.now.text),
                current,
                around,
                self._imports | after_facts.imports,
            )
        elif now.state == "gone":
            rewritten = any(moved.values()) or now.replaced
            row["status"] = "rewritten" if rewritten else "removed"
            row["reason"] = None
        reached = {cell_id for cells in moved.values() for cell_id in cells}
        return row, sorted(reached)

    def _changer(
        self,
        judge: Judge,
        chain: Chain,
        position: int,
        state: Literal["edited", "gone"],
    ) -> int | str | None:
        """Return the line index, UNRECORDED for a gap, or None when Lens cannot tell.

        That is the step after the last one where the change was still
        better off. A later step with code the record left out, or that
        parses when the change does not or the other way around, may be the
        one, so the change has no known author.
        """

        better = ("present",) if state == "edited" else ("present", "edited")
        last = position
        for step in range(len(chain.steps) - 1, position, -1):
            code = chain.steps[step].code
            shows = "unreadable" if code.unknown else judge.read(code.text).state
            if shows == "unreadable":
                return None
            if shows in better:
                last = step
                break
        if last + 1 < len(chain.steps):
            index = chain.steps[last + 1].line_index
            if index is not None:
                return index
        return UNRECORDED

    def _taken_in(
        self,
        index: int,
        current: RuntimeCell | None,
        judge: Judge,
        key: str,
        now: str | None,
    ) -> list[str]:
        """Return the cells line `index` changed to take in lost statement `key`, as they are now.

        The statement's own cell, `current`, never counts. `now` is its code.
        """

        chains = self._chains
        found: list[str] = []
        for change in self._lines[index].changes:
            if change.after is None:
                continue
            old, new = (
                chains.version(index, change.cell_id, value).text
                for value in (change.before, change.after)
            )
            cell = chains.chain(Key(index, change.cell_id, change.after))[0].end.current
            if (
                judge.takes(key, old, new, now)
                and cell is not None
                and (current is None or cell.id != current.id)
            ):
                found.append(cell.id)
        return sorted(found, key=lambda cell_id: self._current.order[cell_id])


def _statements(
    judge: Judge, now: Reading, moved: Mapping[str, list[str]]
) -> list[RecordedStatement]:
    """Return where each statement a change added or removed is, at most 8 of each."""

    added = [
        RecordedStatement(
            code=judge.texts[key],
            change="added",
            now="present"
            if key not in now.lost
            else "edited"
            if now.lost[key] is not None
            else "moved"
            if moved[key]
            else "missing",
            movedTo=moved.get(key, [])[:MAX_MOVED_TO],
            editedTo=now.lost.get(key),
        )
        for key in list(judge.added)[:MAX_REPORTED_STATEMENTS]
    ]
    removed = [
        RecordedStatement(
            code=judge.texts[key],
            change="removed",
            now="restored" if key in now.back else "absent",
            movedTo=[],
            editedTo=None,
        )
        for key in list(judge.removed)[:MAX_REPORTED_STATEMENTS]
    ]
    return added + removed
