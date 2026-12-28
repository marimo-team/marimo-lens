"""Find the cells that hold a recorded change.

The record keeps an edit outside a request for these cells alone, because
only their edits can alter the status of a recorded change or who changed it.
The test follows cells as `status.chain` does, so an edit it leaves out is
one no chain would step on.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from ..bounds import parse_timestamp
from ..notebook.document import CellChange, Document
from ..notebook.statements import Shape
from .cells import CodeTable
from .lines import code_address
from .read import RecordRead


class HeldChanges:
    """The cells that hold a recorded change, from the lines of one read.

    A line of the running `kernel` names a cell by its ID. marimo assigns
    IDs when it loads a notebook, so the cell a line of another kernel changed
    is the one cell that holds the code the newest such line left in it, or
    the same statements, since saving can reformat code.
    """

    __slots__ = ("_cells", "_codes", "_left", "_read", "_shapes")

    def __init__(self, read: RecordRead, *, kernel: str, codes: CodeTable) -> None:
        self._read = read
        self._codes = codes
        # Since when each cell of this kernel holds a recorded change.
        self._cells: dict[str, datetime] = {}
        left: dict[tuple[str, str], str | None] = {}
        timed = [
            (parse_timestamp(line.at), line) for line in (*read.resolved, *read.edits)
        ]
        for at, line in sorted(timed, key=lambda pair: pair[0]):
            for change in line.changes:
                if line.kernel == kernel:
                    self._cells.setdefault(change.cell_id, at)
                else:
                    left[line.kernel, change.cell_id] = change.after
        self._left = frozenset(code for code in left.values() if code is not None)
        self._shapes: frozenset[Shape] | None = None

    def __bool__(self) -> bool:
        return bool(self._cells or self._left)

    def among(
        self, changes: Sequence[CellChange], before: Document, at: str
    ) -> set[str]:
        """Return the cells of `changes` that held a recorded change when they changed.

        `before` is the document the changes start from, and `at` the time
        of the last one. A cell that a later resolution changed held none yet.
        """

        when = parse_timestamp(at)
        return {
            change.cell_id
            for change in changes
            if (
                since <= when
                if (since := self._cells.get(change.cell_id)) is not None
                else self._continues(change.before, before)
            )
        }

    def _continues(self, code: str | None, before: Document) -> bool:
        """Whether `code` is what another kernel left in a cell, and names one cell alone."""

        if not self._left or code is None or not code.strip():
            return False
        starts = [cell.code for cell in before.cells.values() if cell.code is not None]
        address = code_address(code)
        if address in self._left:
            return sum(code_address(start) == address for start in starts) == 1
        shape = self._codes.facts(code).shape
        return (
            bool(shape)
            and shape in self._left_shapes()
            and sum(self._codes.facts(start).shape == shape for start in starts) == 1
        )

    def _left_shapes(self) -> frozenset[Shape]:
        if self._shapes is None:
            texts = (self._read.code(address) for address in self._left)
            self._shapes = frozenset(
                self._codes.facts(text).shape for text in texts if text is not None
            )
        return self._shapes
