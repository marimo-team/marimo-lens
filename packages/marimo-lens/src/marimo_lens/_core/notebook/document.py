"""The notebook document as marimo's host publishes it, and what changed between two."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

Freshness = Literal["current", "replaced", "updated", "edited", "unknown"]
"""How a cell's result stands against the notebook, as marimo's host defines it.

`current`: the result ran the cell's code against the variable revisions
the notebook still holds, each bound by a current result. `replaced`: a
value it read was bound again or a name it found unbound is bound now.
`updated`: a value it read changed in place since, as a UI element or
state setter changes it. `edited`: the cell's code changed since. A result
whose value came from an outdated result is outdated for the same reason.
`unknown`: the cell has no result, or the host's records leave out what
the verdict needs, such as the execution that bound a value it read.
"""


@dataclass(frozen=True, slots=True)
class DocumentCell:
    """One cell of the notebook document.

    `code` is None when the host withholds the cell's source, which is
    apart from `""`, an empty cell. `etag` is the host's name for this
    exact cell, live while the host serves the notebook, and None for a
    document Lens read from a file. `ran` is the `code_fingerprint` of
    the cell's latest execution, or None when the cell has no result to
    compare, such as a cell that never ran. `failed` says that execution
    raised.

    `freshness` is the host's verdict on that result, and None for a
    document whose source judges no results, such as a notebook file or a
    document Lens derived.
    """

    id: str
    code: str | None
    name: str | None
    etag: str | None = None
    fingerprint: str | None = None
    ran: str | None = None
    failed: bool = False
    freshness: Freshness | None = None

    @property
    def edited(self) -> bool:
        """Whether the cell's result came from other code than it holds now."""

        return self.ran is not None and self.ran != self.fingerprint


@dataclass(frozen=True, slots=True)
class CellAnalysis:
    """What the host's analysis says about one cell of a document revision.

    `defs` are the names the cell defines and `refs` the names it reads
    from other cells. `parents` are the IDs of the cells it depends on
    directly, unordered and possibly part of a cycle. None when the host
    provides no dependency graph, since names alone miss some edges, such
    as a cell that deletes a variable another cell reads.
    """

    defs: tuple[str, ...]
    refs: tuple[str, ...]
    parents: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class Document:
    """Every cell of the notebook in order.

    `version` counts the host document's changes, so of two documents from
    one notebook the higher version is the newer. None for a notebook file.
    `etag` is the host's name for this exact document, and None for a
    notebook file or a document Lens derived.

    `analysis` holds each cell's `CellAnalysis` when the host analyzed
    this exact document, and None otherwise: for a host that publishes no
    analysis, before the analysis of this revision arrives, and for a
    document Lens derived. It never describes another revision.
    """

    cells: Mapping[str, DocumentCell]
    version: int | None = None
    etag: str | None = None
    analysis: Mapping[str, CellAnalysis] | None = None


@dataclass(frozen=True, slots=True)
class CellChange:
    """One cell's code before and after, None where the cell did not exist."""

    cell_id: str
    name: str | None
    before: str | None
    after: str | None


def document_changes(before: Document, after: Document) -> tuple[CellChange, ...]:
    """Return the cells whose code differs between two documents, in document order.

    A cell whose source the host withholds in either document has no code to
    compare, so it shows no change.
    """

    found: list[CellChange] = []
    for cell_id in dict.fromkeys((*after.cells, *before.cells)):
        old, new = before.cells.get(cell_id), after.cells.get(cell_id)
        if _withheld(old) or _withheld(new) or _code(old) == _code(new):
            continue
        named = new or old
        found.append(
            CellChange(
                cell_id=cell_id,
                name=named.name if named else None,
                before=_code(old),
                after=_code(new),
            )
        )
    return tuple(found)


def with_code(document: Document, codes: Mapping[str, str | None]) -> Document:
    """Return `document` with each of `codes` as its cell's code, None deleting it.

    The result is a document Lens derived, so it keeps no host etag or analysis.
    """

    cells = dict(document.cells)
    for cell_id, code in codes.items():
        cell = cells.get(cell_id)
        if code is None:
            cells.pop(cell_id, None)
        elif cell is None:
            cells[cell_id] = DocumentCell(cell_id, code, None)
        else:
            cells[cell_id] = DocumentCell(cell_id, code, cell.name)
    return Document(cells=cells, version=document.version)


def merge_changes(
    earlier: Mapping[str, CellChange], later: tuple[CellChange, ...]
) -> dict[str, CellChange]:
    """Fold `later` into `earlier`, keeping each cell's first `before`.

    A cell whose code ends where it started drops out.
    """

    merged = dict(earlier)
    for change in later:
        first = merged.get(change.cell_id)
        before = first.before if first else change.before
        if before == change.after:
            merged.pop(change.cell_id, None)
        else:
            merged[change.cell_id] = CellChange(
                change.cell_id, change.name, before, change.after
            )
    return merged


def _code(cell: DocumentCell | None) -> str | None:
    return None if cell is None else cell.code


def _withheld(cell: DocumentCell | None) -> bool:
    return cell is not None and cell.code is None
