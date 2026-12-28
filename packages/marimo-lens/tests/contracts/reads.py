"""The `NotebookReads` contract, run against every reads adapter.

A test module subclasses `ReadsContract` and provides a `notebook`
fixture: the adapter and the cells it serves, by ID, with their code, in
notebook order.
"""

from __future__ import annotations

from collections.abc import Mapping

from marimo_lens._core.ports import NotebookReads

Served = tuple[NotebookReads, Mapping[str, str]]


class ReadsContract:
    def test_lists_every_cell_with_its_code(self, served: Served) -> None:
        reads, cells = served

        snapshot = reads.notebook()

        assert snapshot.available
        assert {cell.id: cell.code for cell in snapshot.cells} == dict(cells)

    def test_says_which_cells_the_notebook_has(self, served: Served) -> None:
        reads, cells = served

        assert {reads.cell_status(cell_id) for cell_id in cells} == {"available"}
        assert reads.cell_status("no-such-cell") != "available"

    def test_a_snapshot_holds_the_output_cell(self, served: Served) -> None:
        reads, cells = served
        output = list(cells)[-1]

        snapshot = reads.snapshot([output])

        assert output in snapshot.notebook_cells()
