"""Keep the journal of a notebook runtime, and what Lens last computed from it.

A `RecordStore` joins one journal with the parse of the code it holds. It
gives the status of the recorded changes, and decides which edits outside a
request the record needs: those to cells that hold a recorded change, and to
cells its code moved into. No other edit can alter a status or who changed it.
"""

from __future__ import annotations

import re
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

from ..bounds import MAX_SELECTION_LABEL
from ..notebook.document import CellChange, Document
from ..notebook.snapshot import RuntimeCell, RuntimeSnapshot
from ..ports import Ids, Journal
from ..record import standing as standings
from ..record.build import build_edit
from ..record.cells import CodeTable
from ..record.held import HeldChanges
from ..record.lines import EditLine, RecordActor, Written, event_id
from ..record.read import RecordRead
from ..record.status.chain import row_id
from ..record.status.rows import RecordStatus

LABEL = re.compile(r"^S([1-9][0-9]*)$")


@dataclass(frozen=True, slots=True)
class Uncovered:
    """Changes no resolution covers, for the writer to keep where the record needs them.

    They lead from `before` to `after`, the document when they settled.
    """

    changes: tuple[CellChange, ...]
    before: Document
    after: Document
    started_at: str
    at: str
    serving: tuple[str, ...] = ()
    actor: RecordActor | None = None
    run: str | None = None


class RecordStore:
    """One journal of a notebook runtime and what was last computed from it.

    Callers hold the runtime lock.
    """

    __slots__ = ("_held", "_holds", "_kernel", "_status", "codes", "journal")

    def __init__(self, journal: Journal, *, kernel: str) -> None:
        self.journal = journal
        self._kernel = kernel
        # The parse of every code text the record and the notebook hold.
        self.codes = CodeTable()
        self._status: tuple[tuple[object, ...], object, RecordStatus] | None = None
        self._held: tuple[tuple[object, ...], HeldChanges] | None = None
        # Whether a read ever showed a recorded change, None before the first.
        # The writer reads outside the lock, so an older read can come last.
        self._holds: bool | None = None

    @property
    def follows_edits(self) -> bool:
        """Whether an edit may matter: False while every read showed no recorded change."""

        return self._holds is not False

    def held(self, read: RecordRead) -> HeldChanges:
        """Return the cells that hold a recorded change, reused while the lines hold."""

        parts = _parts(read)
        if self._held is None or not _same(self._held[0], parts):
            self._held = (
                parts,
                HeldChanges(read, kernel=self._kernel, codes=self.codes),
            )
            self._holds = bool(self._holds) or bool(self._held[1])
        return self._held[1]

    def edit(self, read: RecordRead, edit: Uncovered, *, ids: Ids) -> Written | None:
        """Return the line for the changes of `edit` that the record needs, or None.

        They are the changes to cells that hold a recorded change, and to cells
        that recorded code moved into from those.
        """

        held = self.held(read)
        if not held:
            return None
        cells = held.among(edit.changes, edit.before, edit.at)
        if not cells:
            return None
        event = event_id(ids)
        if len(cells) < len(edit.changes):
            cells |= self._moved(read, edit, cells, event)
        return self._build(edit, cells, event)

    def _moved(
        self, read: RecordRead, edit: Uncovered, held: set[str], event: str
    ) -> frozenset[str]:
        """Return the cells of `edit` that recorded code moved into from the `held` ones.

        The status that `history()` shows decides it, from a line that has
        every change of the edit and is never written.
        """

        everything = {change.cell_id for change in edit.changes}
        written = self._build(edit, everything, event, first=held)
        [line] = written.lines
        assert isinstance(line, EditLine)
        status = RecordStatus(
            read.resolved,
            _snapshot(edit.after, self.codes),
            edits=(*read.edits, line),
            texts={**read.codes, **written.codes},
            kernel=self._kernel,
            codes=self.codes,
        )
        return status.moved_by(row_id(line)) & everything

    def _build(
        self,
        edit: Uncovered,
        cells: AbstractSet[str],
        event: str,
        *,
        first: AbstractSet[str] = frozenset(),
    ) -> Written:
        return build_edit(
            sorted(
                (change for change in edit.changes if change.cell_id in cells),
                key=lambda change: change.cell_id not in first,
            ),
            edit.before,
            event=event,
            kernel=self._kernel,
            started_at=edit.started_at,
            at=edit.at,
            serving=edit.serving,
            actor=edit.actor,
            run=edit.run,
            shape=self.shape,
        )

    def status(self, read: RecordRead, snapshot: RuntimeSnapshot) -> RecordStatus:
        """Return the status of a read, reused while its lines and the cells hold."""

        self.held(read)
        inputs = RecordStatus.inputs(snapshot)
        if self._status is not None:
            last_parts, last_inputs, status = self._status
            if last_inputs == inputs and _same(last_parts, _parts(read)):
                return status
        self.codes.keep(
            set(read.codes.values())
            | {cell.code for cell in snapshot.notebook_cells().values()}
        )
        status = RecordStatus(
            read.resolved,
            snapshot,
            edits=read.edits,
            texts=read.codes,
            kernel=self._kernel,
            codes=self.codes,
            standings=read.standings,
            proposals=tuple(standings.pending(read).values()),
            deliveries=read.deliveries,
            reads=read.reads,
        )
        self._status = (_parts(read), inputs, status)
        return status

    def shape(self, code: str) -> object:
        """The statements of `code` without their formatting."""

        return self.codes.facts(code).shape

    def highest_label(self) -> int:
        read = self.journal.read()
        return max(
            (
                number
                for line in (*read.resolved, *read.opened)
                if line.label
                and (match := LABEL.match(line.label))
                and (number := int(match.group(1))) <= MAX_SELECTION_LABEL
            ),
            default=0,
        )


def _snapshot(document: Document, codes: CodeTable) -> RuntimeSnapshot:
    """The cells of `document` with the names they define, and no dataflow."""

    cells = tuple(
        RuntimeCell(
            id=cell.id,
            code=cell.code,
            defs=tuple(
                sorted(frozenset[str]().union(*codes.facts(cell.code).defines.values()))
            ),
            refs=(),
            upstream_cell_ids=(),
            language="python",
            name=cell.name,
        )
        for cell in document.cells.values()
        if cell.code is not None
    )
    return RuntimeSnapshot(
        available=True,
        filename="",
        reason="",
        available_cell_ids=frozenset(document.cells),
        cells=cells,
        controls=(),
        complete=len(cells) == len(document.cells),
    )


def _same(last: tuple[object, ...], parts: tuple[object, ...]) -> bool:
    return all(old is new for old, new in zip(last, parts, strict=True))


def _parts(read: RecordRead) -> tuple[object, ...]:
    """The parts of a read that status depends on, which a journal reuses while unchanged."""

    return (
        read.resolved,
        read.edits,
        read.standings,
        read.proposals,
        read.reads,
        read.deliveries,
        read.codes,
    )
