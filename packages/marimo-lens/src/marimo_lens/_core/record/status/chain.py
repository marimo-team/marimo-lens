"""Follow a recorded cell through later lines to the cell that continues it now.

The cell is followed from the request to the notebook now, through recorded
requests in the order they resolved. Across kernels a recorded cell continues
in the one change of a later kernel that starts from the code a line left, or,
since saving and reopening a notebook can reformat code, from the same
statements when no other cell of that kernel's baseline held them.
`CurrentCells` then finds the cell that continues it in the notebook now.

Edit lines are steps like any other. A gap between two lines that no line
recorded, such as an edit in a session Lens could not follow, is
`UNRECORDED`.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from ...bounds import parse_timestamp
from ...notebook.snapshot import RuntimeCell, cell_name
from ...notebook.statements import Shape
from ..cells import Code, CodeTable, CurrentCells
from ..lines import EditLine, RecordCell, RecordChange, ResolvedLine, code_address

UNRECORDED = "unrecorded"


@dataclass(frozen=True, slots=True)
class Step:
    code: Code
    line_index: int | None


class Key(NamedTuple):
    """One recorded version of a cell.

    `code` is None when the line saw no code for the cell.
    """

    line_index: int
    cell_id: str
    code: str | None


@dataclass(frozen=True, slots=True)
class Node:
    """One recorded version of a cell and the recorded change that continues it.

    `gap` is the code the next request started from when an unrecorded edit
    came between them.
    """

    code: Code
    gap: Code | None
    next: Key | None


@dataclass(frozen=True, slots=True)
class End:
    """Where a followed cell is now.

    `now` is the cell's code in the snapshot, with a None hash for a deleted
    cell. It is None when the snapshot cannot show the cell: the runtime was
    unavailable, the snapshot omitted cells, or the snapshot cannot list every
    cell of marimo's notebook document, so a cell with a syntax error would
    look deleted.
    """

    last: Code
    current: RuntimeCell | None
    now: Code | None


@dataclass(frozen=True, slots=True)
class Chain:
    """The recorded versions of one cell, in order, and where the cell is now.

    `steps` holds each version and each unrecorded gap. Requests that change
    the cell later share the chain, so it is walked once.
    """

    steps: list[Step]
    end: End


class Chains:
    """The chain of every recorded cell across `lines`, built on first need.

    `lines` are the record's resolutions and edits in resolution order.
    Each cell's recorded versions are walked once, oldest first, so every
    change to one cell shares the chain of its first change.
    """

    __slots__ = (
        "_befores",
        "_by_before",
        "_by_cell",
        "_by_shape",
        "_chains",
        "_changes",
        "_current",
        "_kernel",
        "_lines",
        "_nodes",
        "_opened",
        "_resolved",
        "_texts",
    )

    def __init__(
        self,
        lines: Sequence[ResolvedLine | EditLine],
        current: CurrentCells,
        *,
        texts: Mapping[str, str],
        kernel: str | None,
    ) -> None:
        self._lines = lines
        self._current = current
        self._texts = texts
        self._kernel = kernel
        self._opened = [
            parse_timestamp(
                line.opened_at if isinstance(line, ResolvedLine) else line.started_at
            )
            for line in lines
        ]
        self._resolved = [parse_timestamp(line.at) for line in lines]
        self._changes = [
            {change.cell_id: change for change in line.changes} for line in lines
        ]
        self._befores: list[dict[str, RecordChange]] = []
        self._by_cell: dict[tuple[str | None, str], list[int]] = {}
        self._by_before: dict[str, list[int]] = {}
        for index, line in enumerate(lines):
            counts = Counter(change.before for change in line.changes)
            befores = {
                change.before: change
                for change in line.changes
                if change.before is not None
                and counts[change.before] == 1
                and change.before not in line.baseline.repeated
            }
            self._befores.append(befores)
            for value in befores:
                self._by_before.setdefault(value, []).append(index)
            for change in line.changes:
                key = (line.kernel, change.cell_id)
                self._by_cell.setdefault(key, []).append(index)
        self._by_shape: dict[Shape, list[tuple[int, RecordChange]]] | None = None
        self._nodes: dict[Key, Node] = {}
        self._chains: dict[Key, tuple[Chain, int]] = {}

    def gone(self, key: Key) -> bool:
        if key.code is None:
            return (
                self._lines[key.line_index].kernel == self._kernel
                and self._current.complete
                and key.cell_id not in self._current.cells
            )
        end = self.chain(key)[0].end
        return end.current is None and end.now is not None and end.now.hash is None

    def node(self, key: Key) -> Node:
        """Return the recorded version `key` names and the change that continues it.

        An edit between two recorded requests is unrecorded when the later
        request started from other code and opened after the earlier one
        resolved. A request that opened sooner started from older code.
        """

        node = self._nodes.get(key)
        if node is not None:
            return node
        index = key.line_index
        code = self.version(index, key.cell_id, key.code)
        gap: Code | None = None
        next_key: Key | None = None
        found = self._next(index, code)
        if found is not None:
            position, change = found
            if (
                change.before != code.hash
                and self._opened[position] >= self._resolved[index]
            ):
                gap = self.version(position, change.cell_id, change.before)
            next_key = Key(position, change.cell_id, change.after)
        node = self._nodes[key] = Node(code, gap, next_key)
        return node

    def chain(self, key: Key) -> tuple[Chain, int]:
        """Return the chain that follows `key` and the position of `key` in it.

        Chains for every recorded change are built once, oldest first, so all
        the changes to one cell share the chain of its first change.
        """

        if not self._chains:
            for index, line in enumerate(self._lines):
                for change in line.changes:
                    self._walk(Key(index, change.cell_id, change.after))
        return self._chains.get(key) or self._walk(key)

    def _walk(self, key: Key) -> tuple[Chain, int]:
        found = self._chains.get(key)
        if found is not None:
            return found
        steps: list[Step] = []
        starts: list[tuple[Key, int]] = []
        tail: tuple[Chain, int] | None = None
        while True:
            node = self.node(key)
            starts.append((key, len(steps)))
            steps.append(Step(node.code, key.line_index))
            if node.next is None:
                break
            if node.gap is not None:
                steps.append(Step(node.gap, None))
            tail = self._chains.get(node.next)
            if tail is not None:
                break
            key = node.next
        if tail is None:
            chain = Chain(steps, self._settle(steps[-1].code))
        else:
            joined, offset = tail
            chain = Chain(steps + joined.steps[offset:], joined.end)
        for walked, position in starts:
            self._chains[walked] = (chain, position)
        return self._chains[starts[0][0]]

    def _settle(self, code: Code) -> End:
        """Return where the cell whose last recorded version is `code` is now."""

        current, ambiguous = self._current.follow(code)
        now: Code | None = None
        if current is not None:
            now = Code(
                self._kernel,
                current.id,
                code_address(current.code),
                current.code,
                current.defs,
            )
        # Code the record left out has no statements to follow into another
        # kernel, so a cell that ended there counts as gone only when it ended
        # deleted or its own kernel no longer holds its ID.
        elif code.hash is None or (
            (not code.unknown or code.kernel == self._kernel)
            and self._current.complete
            and not ambiguous
            and not self._current.unparsed_may_hold(code)
        ):
            now = Code(self._kernel, code.cell_id, None, None)
        return End(code, current, now)

    def _next(self, index: int, code: Code) -> tuple[int, RecordChange] | None:
        """Return the first change after line `index` that continues `code`.

        That is the next change to the same cell ID in the kernel that wrote
        `code`. When that kernel never changes the cell again, it is the
        earliest change in another kernel that starts from `code`, from code
        no other cell of its baseline held, or that starts from the same
        statements, which no other cell of its baseline held.
        """

        same = self._by_cell.get((code.kernel, code.cell_id), [])
        at = bisect_right(same, index)
        if at < len(same):
            return same[at], self._changes[same[at]][code.cell_id]
        if code.hash is None:
            return None
        found: tuple[int, RecordChange] | None = None
        others = self._by_before.get(code.hash, [])
        for other in others[bisect_right(others, index) :]:
            if self._lines[other].kernel != code.kernel:
                found = other, self._befores[other][code.hash]
                break
        if code.text is None:
            return found
        alike = self._shapes().get(self._current.codes.facts(code.text).shape, [])
        for other, change in alike[
            bisect_right(alike, index, key=lambda item: item[0]) :
        ]:
            if found is not None and other >= found[0]:
                break
            if self._lines[other].kernel != code.kernel:
                return other, change
        return found

    def _shapes(self) -> dict[Shape, list[tuple[int, RecordChange]]]:
        """Index each line's starting code by its statements, in line order.

        Code with no statements, and code whose statements another cell of the
        line's baseline held, stays out, since it names no one cell.
        """

        if self._by_shape is None:
            self._by_shape = {}
            for index, befores in enumerate(self._befores):
                alike = self._lines[index].baseline.alike
                for value, change in befores.items():
                    stored = self._texts.get(value)
                    if stored is None or value in alike:
                        continue
                    shape = self._current.codes.facts(stored).shape
                    if shape:
                        self._by_shape.setdefault(shape, []).append((index, change))
        return self._by_shape

    def now(self, key: Key) -> str | None:
        """Return the current cell that continues a traced cell, if known."""

        if key.code is None:
            same_kernel = self._lines[key.line_index].kernel == self._kernel
            if same_kernel and (
                key.cell_id in self._current.cells or not self._current.complete
            ):
                return key.cell_id
            return None
        end = self.chain(key)[0].end
        if end.current is not None:
            return end.current.id
        # A cell of this kernel that the snapshot omitted keeps its ID.
        if end.now is None and end.last.kernel == self._kernel:
            return end.last.cell_id
        return None

    def version(self, index: int, cell_id: str, value: str | None) -> Code:
        stored = self._texts.get(value) if value is not None else None
        change = self._changes[index].get(cell_id)
        pointed = next(
            (cell for cell in traced(self._lines[index]) if cell.cell_id == cell_id),
            None,
        )
        named = change.name if change else None
        if named is None and pointed is not None:
            named = pointed.name
        return Code(
            self._lines[index].kernel,
            cell_id,
            value,
            stored,
            pointed.defines
            if stored is None and pointed is not None and pointed.code == value
            else _defined(self._current.codes, stored),
            cell_name(named),
        )


def traced(line: ResolvedLine | EditLine) -> tuple[RecordCell, ...]:
    """The cells a line pointed at. An edit points at none."""

    return line.trace.cells if isinstance(line, ResolvedLine) else ()


def row_id(line: ResolvedLine | EditLine) -> str:
    """What a row names a line by: a resolution by its request, an edit as `edit-` and its event."""

    if isinstance(line, ResolvedLine):
        return line.request
    return f"edit-{line.id.removeprefix('e-')}"


def _defined(codes: CodeTable, text: str | None) -> tuple[str, ...]:
    """The names `text` defines, sorted."""

    if text is None:
        return ()
    return tuple(sorted(frozenset[str]().union(*codes.facts(text).defines.values())))
