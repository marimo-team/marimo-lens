"""A notebook held in memory that a script edits as its host would.

`ScriptedNotebook` is the host and the kernel at once. `open` is an
`OpenStream` whose changes carry the cause a script gives them, and the notebook answers `NotebookReads` from its
own cells, with the dataflow that their code defines and reads. Tests, the headless
composition, and the scenario runner use it in place of marimo. A read
parses each cell's code once and reuses the cells while they stay equal.
"""

from __future__ import annotations

import ast
import functools
import hashlib
from collections.abc import Sequence
from dataclasses import replace

from ..._core.notebook.document import Document, DocumentCell
from ..._core.notebook.normal import parse
from ..._core.notebook.snapshot import (
    RuntimeCell,
    RuntimeCellStatus,
    RuntimeSnapshot,
    WithheldCell,
)
from ..._core.notebook.statements import code_facts
from ..._core.ports import (
    UNKNOWN_CAUSE,
    Cause,
    Clock,
    Deliver,
    DocumentChanged,
    Lost,
    NotebookStream,
    Reset,
    RunCompleted,
)


def fingerprint(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:16]


class ScriptedNotebook:
    """A notebook whose host and kernel a script plays.

    `cells` are the cells in order, each an `(id, code)` or
    `(id, code, name)`. Every cell starts as having run its code.
    """

    def __init__(
        self,
        cells: Sequence[tuple[str, str] | tuple[str, str, str | None]],
        *,
        clock: Clock,
        filename: str = "notebook.py",
    ) -> None:
        self._clock = clock
        self.filename = filename
        self._version = 0
        # The runtime cells of the last read, kept while the cells stay equal.
        self._read: tuple[tuple[DocumentCell, ...], dict[str, RuntimeCell]] = ((), {})
        self._cells: dict[str, DocumentCell] = {}
        for cell in cells:
            cell_id, code = cell[0], cell[1]
            name = cell[2] if len(cell) == 3 else None
            self._cells[cell_id] = DocumentCell(
                id=cell_id,
                code=code,
                name=name,
                etag=fingerprint(f"{cell_id}:{code}"),
                fingerprint=fingerprint(code),
                ran=fingerprint(code),
            )
        self._streams: list[Deliver] = []
        self._dropped: list[Deliver] = []

    @property
    def document(self) -> Document:
        return Document(cells=dict(self._cells), version=self._version)

    def open(self, deliver: Deliver) -> NotebookStream:
        """Start a stream that delivers this notebook's changes to `deliver`."""

        self._streams.append(deliver)
        deliver(Reset(self.document, self._clock()))
        return _Stream(self, deliver)

    def edit(
        self,
        cell_id: str,
        code: str,
        *,
        cause: Cause = UNKNOWN_CAUSE,
        name: str | None = None,
    ) -> None:
        """Change a cell's code, or add the cell, without running it."""

        cell = self._cells.get(cell_id)
        self._cells[cell_id] = (
            DocumentCell(
                id=cell_id,
                code=code,
                name=name,
                etag=fingerprint(f"{cell_id}:{code}"),
                fingerprint=fingerprint(code),
            )
            if cell is None
            else replace(
                cell,
                code=code,
                name=cell.name if name is None else name,
                etag=fingerprint(f"{cell_id}:{code}"),
                fingerprint=fingerprint(code),
            )
        )
        self._changed(cause)

    def delete(self, cell_id: str, *, cause: Cause = UNKNOWN_CAUSE) -> None:
        del self._cells[cell_id]
        self._changed(cause)

    def run(self) -> None:
        """Run every cell whose code changed, and complete the run."""

        self._cells = {
            cell_id: replace(cell, ran=cell.fingerprint)
            for cell_id, cell in self._cells.items()
        }
        event = RunCompleted(self.document, self._clock())
        for deliver in tuple(self._streams):
            deliver(event)

    def drop(self, reason: str) -> None:
        """Drop every stream's connection: deliver `Lost`, then nothing until `resume()`."""

        dropped, self._streams = self._streams, []
        self._dropped.extend(dropped)
        for deliver in dropped:
            deliver(Lost(reason))

    def resume(self) -> None:
        """Reconnect every dropped stream with a `Reset` that holds the notebook now."""

        resumed, self._dropped = self._dropped, []
        self._streams.extend(resumed)
        for deliver in resumed:
            deliver(Reset(self.document, self._clock()))

    def _changed(self, cause: Cause) -> None:
        self._version += 1
        event = DocumentChanged(self.document, cause, self._clock())
        for deliver in tuple(self._streams):
            deliver(event)

    def _stop(self, deliver: Deliver) -> None:
        for streams in (self._streams, self._dropped):
            if deliver in streams:
                streams.remove(deliver)

    def snapshot(self, output_cell_ids: Sequence[str]) -> RuntimeSnapshot:
        return self.notebook(output_cell_ids)

    def notebook(self, cell_ids: Sequence[str] = ()) -> RuntimeSnapshot:
        held = tuple(self._cells.values())
        if self._read[0] != held:
            self._read = (held, _runtime_cells(held))
        cells = self._read[1]
        first = [cells[cell_id] for cell_id in cell_ids if cell_id in cells]
        ordered = (*first, *(cell for cell in cells.values() if cell not in first))
        return RuntimeSnapshot(
            available=True,
            filename=self.filename,
            reason="",
            available_cell_ids=frozenset(cells),
            cells=ordered,
            controls=(),
            complete=len(cells) == len(held),
            withheld=tuple(
                WithheldCell(id=cell.id, name=cell.name)
                for cell in held
                if cell.code is None
            ),
        )

    def cell_status(self, cell_id: str) -> RuntimeCellStatus:
        return "available" if cell_id in self._cells else "missing"


class _Stream:
    def __init__(self, notebook: ScriptedNotebook, deliver: Deliver) -> None:
        self._notebook = notebook
        self._deliver = deliver

    def read_now(self) -> Document | None:
        return self._notebook.document

    def stop(self) -> None:
        self._notebook._stop(self._deliver)


def _runtime_cells(cells: Sequence[DocumentCell]) -> dict[str, RuntimeCell]:
    sources = [(cell, cell.code) for cell in cells if cell.code is not None]
    defs = {cell.id: _defines(code) for cell, code in sources}
    position = {cell.id: index for index, (cell, _code) in enumerate(sources)}
    definers: dict[str, list[str]] = {}
    for cell, _code in sources:
        for name in defs[cell.id]:
            definers.setdefault(name, []).append(cell.id)
    found: dict[str, RuntimeCell] = {}
    for cell, code in sources:
        refs = _reads(code) - defs[cell.id]
        upstream = {
            other
            for name in refs
            for other in definers.get(name, ())
            if other != cell.id
        }
        found[cell.id] = RuntimeCell(
            id=cell.id,
            code=code,
            defs=tuple(sorted(defs[cell.id])),
            refs=tuple(sorted(refs)),
            upstream_cell_ids=tuple(sorted(upstream, key=position.__getitem__)),
            language="python",
            name=cell.name,
            runtime_state="idle",
            run_result_status="success" if not cell.failed else "exception",
            stale=cell.edited,
        )
    return found


@functools.lru_cache(maxsize=4096)
def _defines(code: str) -> frozenset[str]:
    return frozenset().union(*code_facts(code).defines.values())


@functools.lru_cache(maxsize=4096)
def _reads(code: str) -> frozenset[str]:
    try:
        tree = parse(code)
    except SyntaxError:
        return frozenset()
    return frozenset(
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    )
