"""A Lens composed from in-memory adapters runs a request's whole life."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from marimo_lens import Author, LensError, evaluation
from marimo_lens._adapters.ids import SequentialIds
from marimo_lens._adapters.memory.journal import MemoryJournal
from marimo_lens._adapters.memory.notebook import ScriptedNotebook
from marimo_lens._compose.headless import (
    ANALYST,
    HeadlessLens,
    headless,
    ticking_clock,
)
from marimo_lens._core.notebook.snapshot import RuntimeSnapshot
from marimo_lens._core.ports import (
    Cause,
    CellCode,
    Deliver,
    IntentItem,
    NotebookStream,
)

from tests.contracts.reads import ReadsContract, Served
from tests.contracts.stream import StreamContract

CLAUDE = Author("Claude", color="crimson")
SALES = (
    ("load", "sales = [120, 95, -30]", "load_sales"),
    ("net", "net = sum(sales)", "net_sales"),
)


def test_a_headless_lens_marks_without_a_view() -> None:
    lens = headless(SALES)

    mark = lens.mark("net", "Refunds drop here.", at=(0.4, 0.3), author=CLAUDE)
    with pytest.raises(LensError) as raised:
        lens.mark("net", "Here.", at=(0.5, 0.3), view="studio:sales")

    assert mark.target == {"kind": "notebook", "cellIds": ["net"]}
    assert raised.value.code == "browser_unavailable"


def test_a_headless_lens_resolves_an_agent_s_edit_into_its_record() -> None:
    lens = headless(SALES)
    request = lens.select("net", "Drop the refunds")

    lens.notebook.edit(
        "net",
        "net = sum(sale for sale in sales if sale > 0)",
        cause=Cause(run="run-1"),
    )
    lens.resolve(lens.requests[request.id], summary="Refunds are out.", author=CLAUDE)

    [row] = lens.history()
    assert row["channel"] == "selection"
    assert (row["id"], row["note"], row["summary"]) == (
        request.id,
        "Drop the refunds",
        "Refunds are out.",
    )
    assert [(change["cellId"], change["status"]) for change in row["changes"]] == [
        ("net", "present")
    ]
    [reply] = lens.published["requests"]
    assert (reply["id"], reply["state"], reply["receipt"]) == (
        request.id,
        "replied",
        {"cellId": "net"},
    )


class ScriptedDriver:
    cell_id = "net"

    def __init__(self) -> None:
        self.notebook = ScriptedNotebook(SALES, clock=ticking_clock())

    def open(self, deliver: Deliver) -> NotebookStream:
        return self.notebook.open(deliver)

    def edit(self, cell_id: str, code: str) -> None:
        self.notebook.edit(cell_id, code)

    def drop(self, stream: NotebookStream) -> None:
        self.notebook.drop("the connection dropped")
        self.notebook.resume()


class TestScriptedNotebookStreamContract(StreamContract):
    @pytest.fixture
    def driver(self) -> ScriptedDriver:
        return ScriptedDriver()


class TestScriptedNotebookReadsContract(ReadsContract):
    @pytest.fixture
    def served(self) -> Served:
        return ScriptedNotebook(SALES, clock=ticking_clock()), {
            cell_id: code for cell_id, code, _name in SALES
        }


class _CountedNotebook(ScriptedNotebook):
    reads = 0

    def notebook(self, cell_ids: Sequence[str] = ()) -> RuntimeSnapshot:
        self.reads += 1
        return super().notebook(cell_ids)


class _CountedSource:
    """An intent source that counts how often a Lens asks for its revision."""

    name = "counted"

    def __init__(self) -> None:
        self.probes = 0

    def revision(self) -> str | None:
        self.probes += 1
        return "r1"

    def items(self, cells: Sequence[CellCode]) -> Sequence[IntentItem]:
        return ()


def _counted() -> tuple[HeadlessLens, _CountedNotebook, _CountedSource]:
    clock = ticking_clock()
    notebook, source = _CountedNotebook(SALES, clock=clock), _CountedSource()
    lens = HeadlessLens(
        notebook,
        journal=MemoryJournal(),
        clock=clock,
        ids=SequentialIds(),
        analyst=ANALYST,
        intent=(source,),
    )
    return lens, notebook, source


def test_an_idle_brief_reads_no_notebook_and_asks_no_intent_source() -> None:
    lens, notebook, source = _counted()
    notebook.reads = 0

    assert lens.brief().startswith("No open request.")
    assert evaluation.cut(lens) is None

    assert (notebook.reads, source.probes) == (0, 0)


def test_a_brief_reads_the_notebook_once() -> None:
    lens, notebook, source = _counted()
    lens.select("net", "Drop the refunds")
    notebook.reads = 0

    assert lens.brief().startswith("# Request S1 (selection)")

    assert (notebook.reads, source.probes) == (1, 1)
