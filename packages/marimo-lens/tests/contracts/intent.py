"""The `IntentSource` contract, run against every intent source adapter.

A test module subclasses `IntentContract` and provides a `source`
fixture: the adapter, the cells to ask about, and the IDs of those it holds
items for.
"""

from __future__ import annotations

from collections.abc import Sequence

from marimo_lens._core.ports import CellCode, IntentSource

Known = tuple[IntentSource, Sequence[CellCode], set[str]]


class IntentContract:
    def test_gives_items_for_the_cells_it_knows(self, source: Known) -> None:
        intent, cells, known = source

        assert {item.cell_id for item in intent.items(cells)} == known

    def test_lists_each_cell_s_items_newest_first(self, source: Known) -> None:
        intent, cells, _known = source
        items = list(intent.items(cells))

        for cell in cells:
            times = [item.at for item in items if item.cell_id == cell.id]
            assert times == sorted(times, reverse=True)

    def test_gives_nothing_for_a_cell_it_does_not_know(self, source: Known) -> None:
        intent, _cells, _known = source

        assert list(intent.items([CellCode("elsewhere", "never = written")])) == []

    def test_gives_the_same_items_while_its_revision_holds(self, source: Known) -> None:
        intent, cells, _known = source
        revision = intent.revision()

        first, second = list(intent.items(cells)), list(intent.items(cells))

        assert revision is not None
        assert intent.revision() == revision
        assert first == second
