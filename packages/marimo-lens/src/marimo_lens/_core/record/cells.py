"""Find the current notebook cells that continue recorded code.

Within the kernel that wrote a line, its cell ID names the cell. marimo
assigns cell IDs by position when it loads a notebook, so across kernels a
recorded cell is followed by its code: the current cell with the same code,
or the cell that holds the most of its statements, defines the same names,
or keeps its ID. A cell whose code changed past all of these, such as a
Markdown cell rewritten in full, is followed by its name.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

from ..notebook.held import Held
from ..notebook.snapshot import RuntimeCell, RuntimeSnapshot, cell_name
from ..notebook.statements import CodeFacts, code_facts, code_held
from .lines import code_address


@dataclass(frozen=True, slots=True)
class Code:
    """One observed version of a cell.

    `hash` is None when the cell does not exist. `text` is None when the
    record did not keep the code for `hash`. `kernel` is None for the
    notebook's current code when no recorded kernel is running. `name` is
    the cell's name in the notebook file, or None for an unnamed cell.
    """

    kernel: str | None
    cell_id: str
    hash: str | None
    text: str | None
    defs: tuple[str, ...] = ()
    name: str | None = None

    @property
    def unknown(self) -> bool:
        return self.hash is not None and self.text is None


class CodeTable:
    """The parse of each code text a record and its notebook hold.

    Recorded code never changes, and the record's status rebuilds after
    every resolution, so each text parses once for as long as the record or
    the notebook holds it. `keep` drops the texts neither holds any more.
    """

    __slots__ = ("_facts", "_held")

    def __init__(self) -> None:
        self._facts: dict[str, CodeFacts] = {}
        self._held: dict[str, Mapping[str, Held]] = {}

    def facts(self, code: str | None) -> CodeFacts:
        """The statements and imports of `code`."""

        text = code or ""
        parsed = self._facts.get(text)
        if parsed is None:
            parsed = self._facts[text] = code_facts(text)
        return parsed

    def held(self, code: str | None) -> Mapping[str, Held]:
        """What each statement of `code` holds, by the statement's key."""

        text = code or ""
        found = self._held.get(text)
        if found is None:
            found = self._held[text] = code_held(text)
        return found

    def keep(self, texts: AbstractSet[str]) -> None:
        """Drop the parse of every text outside `texts`."""

        for table in (self._facts, self._held):
            for text in [text for text in table if text not in texts]:
                del table[text]


class CurrentCells:
    """The notebook's cells in one snapshot, indexed to follow recorded code.

    `complete` is true when the snapshot lists every cell, so a cell that
    is missing is deleted. `unparsed` names the cells whose code does not
    parse, which no recorded code can be matched to by its statements.
    `kernel` is None when no recorded kernel is running, so every recorded
    cell is followed by its code.
    """

    __slots__ = (
        "_by_defs",
        "_by_hash",
        "_by_name",
        "_definers",
        "_follows",
        "_holders",
        "cells",
        "codes",
        "complete",
        "kernel",
        "order",
        "parents",
        "unparsed",
    )

    def __init__(
        self, snapshot: RuntimeSnapshot, *, kernel: str | None, codes: CodeTable
    ) -> None:
        self.kernel = kernel
        self.codes = codes
        self.cells: Mapping[str, RuntimeCell] = snapshot.notebook_cells()
        self.order = {cell.id: index for index, cell in enumerate(snapshot.cells)}
        self.parents: Mapping[str, Sequence[str]] = {
            cell_id: cell.upstream_cell_ids for cell_id, cell in self.cells.items()
        }
        self.complete = (
            snapshot.available and snapshot.complete and not snapshot.omitted_cell_count
        )
        self.unparsed = frozenset(
            cell.id for cell in snapshot.cells if not codes.facts(cell.code).parses
        )
        self._by_hash: dict[str, list[RuntimeCell]] | None = None
        self._by_name: dict[str, list[RuntimeCell]] | None = None
        self._holders: dict[str, dict[str, int]] | None = None
        self._definers: dict[str, set[str]] | None = None
        self._by_defs: dict[frozenset[str], set[str]] | None = None
        self._follows: dict[
            tuple[str, bool, str, str | None], tuple[RuntimeCell | None, bool]
        ] = {}

    def follow(self, code: Code) -> tuple[RuntimeCell | None, bool]:
        """Return the current cell that continues `code`, if one does.

        The flag is true when several current cells match equally, so the cell
        may continue in either of them.
        """

        if code.kernel == self.kernel:
            return self.cells.get(code.cell_id), False
        if code.hash is None:
            return None, False
        key = (code.hash, code.text is None, code.cell_id, code.name)
        if key not in self._follows:
            self._follows[key] = self._match(code)
        return self._follows[key]

    def _match(self, code: Code) -> tuple[RuntimeCell | None, bool]:
        """Find the current cell that continues `code` from another kernel.

        A cell with the same code wins. Otherwise the cell that holds the most
        recorded statements wins. Among cells that hold equally many, the one
        cell that defines the same names or keeps the recorded cell ID wins.
        A restarted editor keeps cell IDs, and a fresh load may give an ID to
        another cell, so two cells that each carry one of those signals are
        ambiguous. A candidate holds at least half the statements or defines
        the same names. With no candidate, the one current cell with the
        recorded cell's name continues it, since a notebook file keeps cell
        names through any rewrite of their code.
        """

        if self._by_hash is None:
            self._by_hash = {}
            for cell in self.cells.values():
                self._by_hash.setdefault(code_address(cell.code), []).append(cell)
        exact = self._by_hash.get(code.hash or "", [])
        if exact:
            if len(exact) == 1:
                return exact[0], False
            same = [cell for cell in exact if cell.id == code.cell_id]
            return (same[0], False) if same else (None, True)
        holders, _definers, by_defs = self._cell_index()
        recorded = (
            Counter(self.codes.facts(code.text).statements.counts)
            if code.text
            else Counter()
        )
        total = sum(recorded.values())
        shared: Counter[str] = Counter()
        for key, count in recorded.items():
            for cell_id, held in holders.get(key, {}).items():
                shared[cell_id] += min(count, held)
        named = by_defs.get(frozenset(code.defs), set()) if code.defs else set()
        candidates = {
            cell_id for cell_id, held in shared.items() if held * 2 >= total
        } | named
        if not candidates:
            return self._named(code.name), False
        most = max(shared[cell_id] for cell_id in candidates)
        top = [cell_id for cell_id in candidates if shared[cell_id] == most]
        if len(top) > 1:
            top = [
                cell_id
                for cell_id in top
                if cell_id in named or cell_id == code.cell_id
            ]
        if len(top) != 1:
            return None, True
        return self.cells[top[0]], False

    def _named(self, name: str | None) -> RuntimeCell | None:
        if name is None:
            return None
        if self._by_name is None:
            self._by_name = {}
            for cell in self.cells.values():
                if (named := cell_name(cell.name)) is not None:
                    self._by_name.setdefault(named, []).append(cell)
        found = self._by_name.get(name, [])
        return found[0] if len(found) == 1 else None

    def moved_to(
        self,
        current: RuntimeCell | None,
        statement: str,
        names: AbstractSet[str],
    ) -> list[str]:
        """Return other cells that hold `statement` or define its lost `names`.

        A name counts as lost when the current cell no longer defines it.
        """

        holders, definers, _by_defs = self._cell_index()
        lost_names = names - set(current.defs if current else ())
        moved = {
            *holders.get(statement, {}),
            *(cell_id for name in lost_names for cell_id in definers.get(name, ())),
        }
        if current is not None:
            moved.discard(current.id)
        return sorted(moved, key=lambda cell_id: self.order[cell_id])

    def _cell_index(
        self,
    ) -> tuple[
        dict[str, dict[str, int]], dict[str, set[str]], dict[frozenset[str], set[str]]
    ]:
        if self._holders is None or self._definers is None or self._by_defs is None:
            self._holders, self._definers, self._by_defs = {}, {}, {}
            for cell in self.cells.values():
                for key, count in self.codes.facts(cell.code).statements.counts.items():
                    self._holders.setdefault(key, {})[cell.id] = count
                for name in cell.defs:
                    self._definers.setdefault(name, set()).add(cell.id)
                self._by_defs.setdefault(frozenset(cell.defs), set()).add(cell.id)
        return self._holders, self._definers, self._by_defs

    def unparsed_may_hold(self, code: Code) -> bool:
        """Return whether a cell whose code does not parse may continue `code`."""

        if code.kernel == self.kernel:
            return code.cell_id in self.unparsed
        return bool(self.unparsed)
