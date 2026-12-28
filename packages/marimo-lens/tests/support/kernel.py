"""A notebook kernel that Lens reads through marimo's runtime context."""

from __future__ import annotations

import ast
import hashlib
import pathlib
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from marimo_lens._adapters.marimo_host.stream import Bound
from marimo_lens._core.bounds import utcnow
from marimo_lens._core.notebook.document import Document, DocumentCell
from marimo_lens._core.notebook.snapshot import cell_name
from marimo_lens._core.ports import (
    UNKNOWN_CAUSE,
    Deliver,
    DocumentChanged,
    Lost,
    NotebookStream,
    Reset,
    RunCompleted,
)

SALES = {
    "cell-data": "sales = load()",
    "cell-net": "net = sales[sales.amount > 0]",
    "cell-chart": "chart(net)",
}
"""A three-cell notebook: data feeds a filter that feeds a chart."""


def no_ui_ids() -> str:
    """Refuse a UI element ID, as marimo's context does outside `provide_ui_ids`."""

    from marimo._plugins.ui._core.ids import NoIDProviderException

    raise NoIDProviderException


@dataclass(frozen=True)
class CodeModeCell:
    """A cell as marimo's code mode returns it from `ctx.cells[...]`."""

    id: str


class FakeNotebook:
    """A marimo editor session as Lens sees it: the host document and the kernel's graph.

    The host document holds every cell, and every Lens follows it: each edit
    reaches them as marimo's notebook stream publishes it. The kernel's graph holds
    the code each cell last ran. `set` edits a cell and runs it, `type`
    only edits it, as typing in the editor does, and a cell whose code does not
    parse leaves the graph. With `host` False the session publishes no
    stream, as a marimo app or Pyodide does.
    """

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        filename: pathlib.Path | None,
        cells: dict[str, str] | None = None,
        *,
        mode: str = "edit",
        host: bool = True,
    ) -> None:
        self.cells: dict[str, SimpleNamespace] = {}
        self.document: dict[str, str] = {}
        self.ran: dict[str, str] = {}
        self.names: dict[str, str] = {}
        # Cells whose source the host withholds from Lens.
        self.withheld: set[str] = set()
        self.statuses: dict[str, tuple[str | None, str | None, bool | None]] = {}
        self.scope = _Scope()
        self.filename = filename
        self.host = host
        self.observers: list[Deliver] = []
        self.version = 0
        # While true, changes reach the host but not yet the stream, as when
        # an agent's edit is still on its way back.
        self.lagging = False
        self.unsent: list[Any] = []
        # Called each time Lens reads the host's document now.
        self.on_catch_up: Callable[[], None] = lambda: None
        for cell_id, code in (cells or {}).items():
            self.set(cell_id, code)
        self.context = SimpleNamespace(
            graph=SimpleNamespace(
                cells=self.cells, parents={}, definitions={}, lock=threading.Lock()
            ),
            globals={} if filename is None else {"__file__": str(filename)},
            filename=None if filename is None else str(filename),
            session_mode=mode,
            ui_element_registry=self.scope,
            execution_context=None,
            cell_lifecycle_registry=_LifecycleRegistry(),
            take_id=no_ui_ids,
            # marimo's Html counts the virtual files its text names.
            virtual_file_registry=SimpleNamespace(filenames=lambda: ()),
            virtual_files_supported=False,
            parent=None,
            # marimo's editor server gives each session's kernel an agent
            # connection, and other sessions run without one.
            _kernel=SimpleNamespace(
                app_metadata=SimpleNamespace(
                    agent_connection=object() if mode == "edit" else None
                )
            ),
        )
        self._refresh()

        import marimo._runtime.context as context_module

        monkeypatch.setattr(context_module, "get_context", lambda: self.context)
        monkeypatch.setattr("marimo_lens._compose.kernel.open_stream", self._open)

    def set(self, cell_id: str, code: str) -> None:
        """Edit a cell and run it."""

        self.document[cell_id] = code
        self.ran[cell_id] = code
        self._run(cell_id, code)
        self._publish(settled=True)

    def type(self, cell_id: str, code: str) -> None:
        """Edit a cell without running it."""

        self.document[cell_id] = code
        self._publish(settled=False)

    def complete_run(self) -> None:
        """Publish a completed run, as the notebook stream does after each run."""

        self._publish(settled=True)

    def render_markdown(self, cell_id: str, code: str) -> None:
        """Hold a cell that only calls `mo.md`, as marimo does when it starts.

        marimo renders such a cell's output with no execution and leaves it
        out of the graph until it runs.
        """

        self.document[cell_id] = code
        self._publish(settled=False)

    def delete(self, cell_id: str) -> None:
        self.cells.pop(cell_id, None)
        self.document.pop(cell_id, None)
        self.ran.pop(cell_id, None)
        self._refresh()
        self._publish(settled=True)

    def remove(self, cell_id: str) -> None:
        """Delete a cell from the document before the kernel hears of it."""

        self.document.pop(cell_id, None)
        self._publish(settled=False)

    def withhold(self, cell_id: str) -> None:
        """Publish the cell with its source withheld, its etag and fingerprint unchanged."""

        self.withheld.add(cell_id)
        self._publish(settled=False)

    def reveal(self, cell_id: str) -> None:
        """Publish the cell with its source again."""

        self.withheld.discard(cell_id)
        self._publish(settled=False)

    def disconnect(self) -> None:
        """End the stream, as a stopped server does."""

        for deliver in self.observers:
            deliver(Lost("the marimo server stopped"))
        self.observers.clear()

    def mark(
        self,
        cell_id: str,
        *,
        runtime_state: str | None = "idle",
        run_result_status: str | None = "success",
        stale: bool | None = False,
    ) -> None:
        self.statuses[cell_id] = (runtime_state, run_result_status, stale)
        self._run(cell_id, self.cells[cell_id].code)

    def code(self, cell_id: str) -> str:
        return self.document[cell_id]

    def etag(self, cell_id: str) -> str:
        """The host's etag for the cell's code now."""

        return self._document().cells[cell_id].etag or ""

    def _run(self, cell_id: str, code: str) -> None:
        try:
            ast.parse(code)
        except SyntaxError:
            self.cells.pop(cell_id, None)
            if hasattr(self, "context"):
                self._refresh()
            return
        defs, refs = _names(code)
        state, result, stale = self.statuses.get(cell_id, ("idle", "success", False))
        self.cells[cell_id] = SimpleNamespace(
            code=code,
            defs=defs,
            refs=refs,
            language="python",
            runtime_state=state,
            run_result_status=result,
            stale=stale,
        )
        if hasattr(self, "context"):
            self._refresh()

    def _document(self) -> Document:
        return Document(
            version=self.version,
            cells={
                cell_id: DocumentCell(
                    id=cell_id,
                    code=None if cell_id in self.withheld else code,
                    name=cell_name(self.names.get(cell_id)),
                    etag=hashlib.sha256(f"{cell_id}\n{code}".encode()).hexdigest()[:16],
                    fingerprint=code,
                    ran=self.ran.get(cell_id),
                    failed=cell_id in self.ran and cell_id not in self.cells,
                )
                for cell_id, code in self.document.items()
            },
        )

    def deliver(self) -> None:
        """Send the documents a lagging stream held back, oldest first."""

        self.lagging, unsent, self.unsent = False, self.unsent, []
        for document in unsent:
            for deliver in tuple(self.observers):
                deliver(DocumentChanged(document, UNKNOWN_CAUSE, utcnow()))

    def _publish(self, *, settled: bool) -> None:
        self.version += 1
        if self.lagging:
            self.unsent.append(self._document())
            return
        document = self._document()
        for deliver in tuple(self.observers):
            deliver(
                RunCompleted(document, utcnow())
                if settled
                else DocumentChanged(document, UNKNOWN_CAUSE, utcnow())
            )

    def _open(self, deliver: Deliver, *, identity: str, bound: Bound) -> NotebookStream:
        notebook = self

        class Stream:
            def stop(self) -> None:
                if deliver in notebook.observers:
                    notebook.observers.remove(deliver)

            def read_now(self) -> Document | None:
                if not notebook.host:
                    return None
                notebook.on_catch_up()
                return notebook._document()

        if not self.host:
            deliver(Lost("Lens follows a notebook only in a local marimo editor"))
            return Stream()
        self.observers.append(deliver)
        deliver(Reset(self._document(), utcnow()))
        return Stream()

    def _refresh(self) -> None:
        definitions: dict[str, set[str]] = {}
        for cell_id, cell in self.cells.items():
            for name in cell.defs:
                definitions.setdefault(name, set()).add(cell_id)
        self.context.graph.definitions = definitions
        self.context.graph.parents = {
            cell_id: {
                parent
                for name in cell.refs
                for parent in definitions.get(name, set())
                if parent != cell_id
            }
            for cell_id, cell in self.cells.items()
        }


class _LifecycleRegistry:
    """Runs cell lifecycle items as marimo does outside a cell."""

    def __init__(self) -> None:
        self.registry: dict[str, set[Any]] = {}

    def add(self, item: Any) -> None:
        item.create(None)

    def inject(self, cell_id: str, item: Any) -> None:
        self.registry.setdefault(cell_id, set()).add(item)


class _Scope:
    """Stands in for marimo's UI element registry, which identifies a runtime."""


def _names(code: str) -> tuple[set[str], set[str]]:
    """Approximate marimo's definitions and references for test cells."""

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set(), set()
    defs: set[str] = set()
    loads: set[str] = set()
    for node in tree.body:
        for target in _bound(node):
            defs.add(target)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            loads.add(node.id)
    return defs, loads - defs


def _bound(node: ast.stmt) -> Sequence[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [(alias.asname or alias.name).partition(".")[0] for alias in node.names]
    targets: list[Any] = []
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        targets = [node.target]
    # `df["x"] = 1` and `obj.attr = 1` change `df` and `obj` and bind
    # no name, as in marimo.
    return [
        name.id
        for target in targets
        for name in ast.walk(target)
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
    ]
