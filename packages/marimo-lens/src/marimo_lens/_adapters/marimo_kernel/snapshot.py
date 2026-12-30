"""Snapshot the notebook's cells and dataflow graph from the running marimo kernel."""

from __future__ import annotations

import ast
import threading
import weakref
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import lru_cache
from typing import Any

from ..._core.notebook.document import CellAnalysis, Document, DocumentCell
from ..._core.notebook.normal import parse
from ..._core.notebook.snapshot import (
    MAX_NOTEBOOK_CELLS,
    MAX_REPORTED_OMITTED_CELL_IDS,
    RuntimeCell,
    RuntimeCellStatus,
    RuntimeSnapshot,
    WithheldCell,
    upstream_order,
)
from .controls import collect_controls
from .kernel import (
    RuntimeReadError,
    notebook_filename,
    read_runtime_attribute,
    runtime_context,
    runtime_globals,
)


def collect_runtime_snapshot(
    output_cell_ids: Sequence[str],
    *,
    document: Document | None,
    controls: bool = True,
) -> RuntimeSnapshot:
    """Read the notebook's cells, lineage, and relevant controls.

    With the host `document`, the cells are every document cell in its
    order with its code, and a cell whose source the host withholds is in
    `withheld`. Each cell's names and parents come from the document's
    analysis when the host supplies one, and otherwise from the kernel's
    graph while the kernel compiled the code the notebook holds. A cell
    whose names or parents neither source describes has them unknown. A
    cell is stale when marimo marks it so, its kernel compiled other code,
    or the host judges its result outdated, and its staleness is unknown
    when the host cannot vouch for its result. Without a document the cells
    are the ones the graph registered.

    The snapshot keeps up to `MAX_NOTEBOOK_CELLS` cells: the requested output
    cells and their upstream closure first, then the remaining cells in
    notebook order. Controls are read only for the requested output cells.
    """

    from marimo._runtime.context.types import ContextNotInitializedError

    try:
        context = runtime_context()
    except RuntimeReadError as error:
        if not isinstance(error.source, ContextNotInitializedError):
            return _unavailable(str(error))
        return _unavailable("not running in a marimo kernel")

    graph = context.graph
    namespace, namespace_complete = runtime_globals(context)
    filename = notebook_filename(context, namespace)
    with graph.lock:
        registered = {
            str(cell_id): cell for cell_id, cell in tuple(graph.cells.items())
        }
        order = list(document.cells) if document is not None else list(registered)
        present = set(order)
        cell_order = {cell_id: index for index, cell_id in enumerate(order)}
        found = graph_parents(
            graph, [cell_id for cell_id in order if cell_id in registered], cell_order
        )
        analysis = document.analysis if document is not None else None
        coherent = {
            cell_id
            for cell_id in order
            if document is None or _coherent(document.cells[cell_id], registered)
        }
        # marimo leaves code that does not parse out of its graph, so such a
        # cell depends on nothing. Its names stay unknown: the code names
        # what it means to bind only once it parses.
        unparsed = {
            cell_id
            for cell_id in order
            if document is not None
            and (code := document.cells[cell_id].code) is not None
            and _tree(code) is None
        }
        kernel_current = document is None or _kernel_current(
            document, registered, coherent
        )
        parents = {
            cell_id: _parents(
                cell_id,
                analysis,
                found,
                cell_order,
                kernel=kernel_current and cell_id in coherent,
                unparsed=cell_id in unparsed,
            )
            for cell_id in order
        }
        walk = {cell_id: value or () for cell_id, value in parents.items()}
        requested_output_ids = _unique_existing_ids(
            output_cell_ids, available_ids=present
        )
        closure = upstream_order(requested_output_ids, walk)
        priority = [*closure, *(i for i in order if i not in closure)]
        retained_id_set = set(priority[:MAX_NOTEBOOK_CELLS])
        omitted_ids = priority[MAX_NOTEBOOK_CELLS:]
        known = _known_names(context.ui_element_registry)
        cells: list[RuntimeCell] = []
        withheld: list[WithheldCell] = []
        for cell_id in order:
            if cell_id not in retained_id_set:
                continue
            entry = document.cells[cell_id] if document is not None else None
            names = (
                analysis.get(cell_id)
                if analysis is not None and entry is not None
                else None
            )
            if entry is not None and entry.code is None:
                withheld.append(
                    _withheld(
                        entry,
                        registered.get(cell_id),
                        names,
                        parents=parents[cell_id],
                        coherent=cell_id in coherent,
                        known=known,
                    )
                )
                continue
            cells.append(
                _cell(
                    cell_id,
                    registered.get(cell_id),
                    entry,
                    names,
                    parents=parents[cell_id],
                    coherent=cell_id in coherent,
                    known=known,
                )
            )
        if len(known) > len(registered):
            for cell_id in known.keys() - registered.keys():
                del known[cell_id]
        omitted_id_set = set(omitted_ids)
        cell_truncated_output_ids = frozenset(
            output_id
            for output_id in requested_output_ids
            if _closure_intersects(output_id, walk, omitted_id_set)
        )
    retained_output_ids = tuple(
        output_id for output_id in requested_output_ids if output_id in retained_id_set
    )
    if controls:
        (
            runtime_controls,
            control_truncated_output_ids,
            control_incomplete_output_ids,
        ) = collect_controls(
            namespace,
            _definitions(cells),
            cells=cells,
            output_cell_ids=retained_output_ids,
        )
    else:
        runtime_controls, control_truncated_output_ids = (), frozenset()
        control_incomplete_output_ids = frozenset()
    return RuntimeSnapshot(
        available=True,
        filename=filename,
        reason="",
        available_cell_ids=frozenset(requested_output_ids),
        cells=tuple(cells),
        complete=document is not None
        and not any(cell.code is None for cell in document.cells.values()),
        withheld=tuple(withheld),
        controls=runtime_controls,
        omitted_cell_ids=tuple(omitted_ids[:MAX_REPORTED_OMITTED_CELL_IDS]),
        omitted_cell_count=len(omitted_ids),
        cell_truncated_output_ids=cell_truncated_output_ids,
        control_truncated_output_ids=control_truncated_output_ids,
        control_incomplete_output_ids=(
            control_incomplete_output_ids
            if namespace_complete or not controls
            else frozenset(retained_output_ids)
        ),
    )


def _coherent(cell: DocumentCell, registered: Mapping[str, Any]) -> bool:
    """Whether the kernel compiled the code the document cell holds now.

    A withheld cell shows no code to compare, so it is coherent when its
    latest execution ran the code it holds.
    """

    compiled = registered.get(cell.id)
    if compiled is None:
        return False
    if cell.code is None:
        return cell.ran is not None and cell.ran == cell.fingerprint
    return str(getattr(compiled, "code", "") or "") == cell.code


def _kernel_current(
    document: Document, registered: Mapping[str, Any], coherent: set[str]
) -> bool:
    """Whether the kernel's edges describe the document's current code.

    A cell's parents follow from every cell's names, so one cell whose names
    changed can add or remove another cell's parents. A cell the kernel
    holds other code for counts only when that code or the document's binds
    a name the notebook shares.
    """

    for cell_id, cell in document.cells.items():
        if cell_id in coherent:
            continue
        compiled = registered.get(cell_id)
        if cell.code is None or not _binds_nothing(cell.code):
            return False
        if compiled is not None and _kernel_defs(compiled):
            return False
    return not any(
        _kernel_defs(compiled)
        for cell_id, compiled in registered.items()
        if cell_id not in document.cells
    )


def _parents(
    cell_id: str,
    analysis: Mapping[str, CellAnalysis] | None,
    found: Mapping[str, tuple[str, ...]],
    cell_order: Mapping[str, int],
    *,
    kernel: bool,
    unparsed: bool,
) -> tuple[str, ...] | None:
    """The cell's direct parents in the current notebook, or None when unknown."""

    entry = analysis.get(cell_id) if analysis is not None else None
    if entry is not None and entry.parents is not None:
        return tuple(
            sorted(
                {parent for parent in entry.parents if parent in cell_order},
                key=cell_order.__getitem__,
            )
        )
    if unparsed:
        return ()
    if kernel:
        return tuple(parent for parent in found[cell_id] if parent in cell_order)
    return None


def _cell(
    cell_id: str,
    registered: Any,
    document: DocumentCell | None,
    analysis: CellAnalysis | None,
    *,
    parents: tuple[str, ...] | None,
    coherent: bool,
    known: _KnownNames,
) -> RuntimeCell:
    """Join one document cell with what the analysis and the kernel hold for it."""

    if registered is None:
        assert document is not None and document.code is not None
        stale = _result_stale(document)
        cell = RuntimeCell(
            id=cell_id,
            code=document.code,
            defs=(),
            refs=(),
            upstream_cell_ids=(),
            language="python",
            name=document.name,
            runtime_state=_unregistered_state(document, stale),
            run_result_status="exception" if document.failed else None,
            stale=stale,
        )
    else:
        cell = runtime_cell(
            cell_id,
            registered,
            name=document.name if document is not None else None,
            upstream_cell_ids=(),
            known=known,
        )
    if document is None:
        return replace(cell, upstream_cell_ids=parents or ())
    assert document.code is not None
    defs, refs, names_known = _names(cell, analysis, coherent=coherent)
    return replace(
        cell,
        code=document.code,
        defs=defs,
        refs=refs,
        names_known=names_known,
        upstream_cell_ids=parents or (),
        parents_known=parents is not None,
        stale=_stale(
            bool(cell.stale) or (registered is not None and not coherent),
            _result_stale(document),
        ),
    )


def _withheld(
    document: DocumentCell,
    registered: Any,
    analysis: CellAnalysis | None,
    *,
    parents: tuple[str, ...] | None,
    coherent: bool,
    known: _KnownNames,
) -> WithheldCell:
    """A cell whose source the host withholds, with the run the kernel reported."""

    if registered is None:
        stale = _result_stale(document)
        return WithheldCell(
            id=document.id,
            name=document.name,
            defs=() if analysis is None else tuple(sorted(analysis.defs)),
            refs=() if analysis is None else tuple(sorted(analysis.refs)),
            upstream_cell_ids=parents or (),
            runtime_state=_unregistered_state(document, stale),
            run_result_status="exception" if document.failed else None,
            stale=stale,
            names_known=analysis is not None,
            parents_known=parents is not None,
        )
    ran = runtime_cell(
        document.id,
        registered,
        name=document.name,
        upstream_cell_ids=(),
        known=known,
    )
    defs, refs, names_known = _names(ran, analysis, coherent=coherent)
    return WithheldCell(
        id=document.id,
        name=document.name,
        defs=defs,
        refs=refs,
        upstream_cell_ids=parents or (),
        runtime_state=ran.runtime_state,
        run_result_status=ran.run_result_status,
        stale=_stale(bool(ran.stale) or not coherent, _result_stale(document)),
        names_known=names_known,
        parents_known=parents is not None,
    )


def _result_stale(cell: DocumentCell) -> bool | None:
    """Whether the cell's output is older than its code or the values it read.

    None when Lens cannot tell. A document whose source judges no results
    compares the code alone. A cell holding only constant Markdown shows the
    text of its code, which marimo renders when it starts with no execution,
    so its output is current before it runs.
    """

    freshness = cell.freshness
    if freshness is None:
        return cell.edited
    if freshness == "unknown":
        if cell.ran is None and cell.code is not None and _markdown(cell.code):
            return False
        return None
    return freshness != "current"


def _stale(kernel: bool, result: bool | None) -> bool | None:
    """A cell's staleness: stale when either source says so, else what the result shows."""

    return True if kernel or result else result


def _unregistered_state(document: DocumentCell, stale: bool | None) -> str | None:
    """The run state of a cell the kernel never compiled.

    It is idle when its output can be judged, and None, a cell no kernel ran,
    when the host holds no result Lens can compare it with.
    """

    return None if stale is None and document.ran is None else "idle"


def _markdown(code: str) -> bool:
    from marimo._ast.compiler import extract_markdown

    # marimo's extraction parses the code again and lets a parse failure
    # other than a syntax error escape.
    return _tree(code) is not None and extract_markdown(code) is not None


def _names(
    cell: RuntimeCell, analysis: CellAnalysis | None, *, coherent: bool
) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    """The names the cell's current code binds and reads, and whether they are known."""

    if analysis is not None:
        return tuple(sorted(analysis.defs)), tuple(sorted(analysis.refs)), True
    if coherent:
        return cell.defs, cell.refs, True
    return (), (), False


def _kernel_defs(cell: Any) -> bool:
    return bool(getattr(cell, "defs", ()) or ())


def _binds_nothing(code: str) -> bool:
    """Whether `code` can give no other cell a parent or take one away.

    marimo leaves code that does not parse out of its graph. Parsed code
    counts when it binds, deletes, or declares a global name, or runs SQL,
    which can create tables. A name with a leading underscore is private to
    its cell, and a comprehension's or lambda's names stay inside it.
    """

    tree = _tree(code)
    if tree is None:
        return True
    # Code nested past the recursion limit, such as a long method chain,
    # parses but cannot be walked, so it may bind anything.
    try:
        return not _binds(tree)
    except RecursionError:
        return False


@lru_cache(maxsize=1024)
def _tree(code: str) -> ast.Module | None:
    try:
        return parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return None


_SCOPES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.Lambda)
_BINDERS = (
    ast.Import,
    ast.ImportFrom,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Global,
    ast.Nonlocal,
    ast.MatchAs,
    ast.MatchStar,
    ast.MatchMapping,
)


def _binds(node: ast.AST) -> bool:
    if isinstance(node, _SCOPES):
        # Only an assignment expression or SQL reaches out of these scopes.
        return any(
            (isinstance(inner, ast.NamedExpr) and _public(inner.target)) or _sql(inner)
            for inner in ast.walk(node)
        )
    if (
        isinstance(node, _BINDERS)
        or (
            isinstance(node, ast.Name)
            and not isinstance(node.ctx, ast.Load)
            and _public(node)
        )
        or (isinstance(node, ast.ExceptHandler) and node.name is not None)
        or _sql(node)
    ):
        return True
    return any(_binds(child) for child in ast.iter_child_nodes(node))


def _public(node: ast.expr) -> bool:
    return not (isinstance(node, ast.Name) and node.id.startswith("_"))


def _sql(node: ast.AST) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "sql") or (
        isinstance(node, ast.Name) and node.id == "sql"
    )


_SCOPE_STATE_LOCK = threading.Lock()


def _unique_existing_ids(
    values: Sequence[str],
    *,
    available_ids: set[str],
) -> tuple[str, ...]:
    result: list[str] = []
    for value in values:
        cell_id = str(value)
        if cell_id in available_ids and cell_id not in result:
            result.append(cell_id)
    return tuple(result)


def _closure_intersects(
    output_cell_id: str,
    parents: Mapping[str, tuple[str, ...]],
    targets: set[str],
) -> bool:
    if not targets:
        return False
    visited: set[str] = set()
    stack = [output_cell_id]
    while stack:
        cell_id = stack.pop()
        if cell_id in visited:
            continue
        if cell_id in targets:
            return True
        visited.add(cell_id)
        stack.extend(parents.get(cell_id, ()))
    return False


def runtime_cell_status(cell_id: str) -> RuntimeCellStatus:
    """Return exact cell membership from the active marimo graph."""

    try:
        graph = runtime_context().graph
    except RuntimeReadError:
        return "unavailable"
    with graph.lock:
        return "available" if cell_id in graph.cells else "missing"


_KnownNames = dict[str, tuple[object, tuple[str, ...], tuple[str, ...]]]

_KNOWN_NAMES: weakref.WeakKeyDictionary[object, _KnownNames] = (
    weakref.WeakKeyDictionary()
)


def _known_names(scope: object | None) -> _KnownNames:
    """Return one kernel's sorted defs and refs, kept per compiled cell."""

    if scope is None:
        return {}
    with _SCOPE_STATE_LOCK:
        return _KNOWN_NAMES.setdefault(scope, {})


def runtime_cell(
    cell_id: str,
    cell: Any,
    *,
    name: str | None,
    upstream_cell_ids: tuple[str, ...],
    known: _KnownNames | None = None,
) -> RuntimeCell:
    code = str(getattr(cell, "code", "") or "")
    # marimo compiles new code into a new cell object, so one object keeps
    # its names. Sorting them for every cell dominated a large snapshot.
    entry = known.get(cell_id) if known is not None else None
    if entry is not None and entry[0] is cell:
        defs, refs = entry[1], entry[2]
    else:
        defs = tuple(sorted(str(name) for name in getattr(cell, "defs", ()) or ()))
        refs = tuple(sorted(str(name) for name in getattr(cell, "refs", ()) or ()))
        if known is not None:
            known[cell_id] = (cell, defs, refs)
    return RuntimeCell(
        id=cell_id,
        name=name,
        code=code,
        defs=defs,
        refs=refs,
        upstream_cell_ids=upstream_cell_ids,
        language=str(getattr(cell, "language", "python") or "python"),
        runtime_state=_optional_runtime_text(cell, "runtime_state"),
        run_result_status=_optional_runtime_text(cell, "run_result_status"),
        stale=_runtime_stale(cell),
    )


def _optional_runtime_text(cell: Any, name: str) -> str | None:
    # Runtime cells are host-owned and may expose descriptors that raise.
    try:
        value = read_runtime_attribute(cell, name)
    except RuntimeReadError:
        return None
    return str(value) if value is not None else None


def _runtime_stale(cell: Any) -> bool | None:
    # Runtime cells are host-owned and may expose descriptors that raise.
    try:
        value = read_runtime_attribute(cell, "stale")
    except RuntimeReadError:
        return None
    return value if isinstance(value, bool) else None


def _definitions(cells: Sequence[RuntimeCell]) -> dict[str, tuple[str, ...]]:
    result: dict[str, list[str]] = {}
    for cell in cells:
        for name in cell.defs:
            result.setdefault(name, []).append(cell.id)
    return {name: tuple(cell_ids) for name, cell_ids in result.items()}


def graph_parents(
    graph: Any,
    cell_ids: Sequence[str],
    cell_order: Mapping[str, int],
) -> dict[str, tuple[str, ...]]:
    fallback_order = len(cell_order)
    return {
        cell_id: tuple(
            sorted(
                (str(parent) for parent in graph.parents.get(cell_id, ())),
                key=lambda parent: (cell_order.get(parent, fallback_order), parent),
            )
        )
        for cell_id in cell_ids
    }


def _unavailable(reason: str) -> RuntimeSnapshot:
    return RuntimeSnapshot(
        available=False,
        filename="",
        reason=reason,
        available_cell_ids=frozenset(),
        cells=(),
        controls=(),
    )
