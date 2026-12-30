"""A cut's dataflow describes the notebook's current code, and says where it cannot.

The kernel's graph holds the code each cell last compiled. The host's analysis,
when it sends one, describes the document revision Lens follows. These tests
read the kernel through marimo's runtime context and project the cut that
`evaluation.cut()` returns.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping

import pytest
from marimo_lens._adapters.marimo_kernel.snapshot import collect_runtime_snapshot
from marimo_lens._core.context.calls import LIVE_READER
from marimo_lens._core.context.cut import BriefRequest, gather
from marimo_lens._core.context.text import standalone_text
from marimo_lens._core.notebook.document import (
    CellAnalysis,
    Document,
    DocumentCell,
    Freshness,
)
from marimo_lens._core.notebook.snapshot import RuntimeSnapshot
from marimo_lens.evaluation import Cut

from tests.support.controls import cell, install_context, runtime_context
from tests.support.factories import selection

KERNEL = {
    "cell-data": ("sales = load()", {"sales"}, {"load"}),
    "cell-net": ("net = sales[sales.amount > 0]", {"net"}, {"sales"}),
    "cell-chart": ("chart(net)", set(), {"chart", "net"}),
}
EDGES = {"cell-data": set(), "cell-net": {"cell-data"}, "cell-chart": {"cell-net"}}


@pytest.fixture(autouse=True)
def kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    install_context(
        monkeypatch,
        runtime_context(
            cells={
                cell_id: cell(code, defs=defs, refs=refs)
                for cell_id, (code, defs, refs) in KERNEL.items()
            },
            definitions={},
            parents=EDGES,
            globals={},
        ),
    )


def _document(
    codes: Mapping[str, str | None] | None = None,
    *,
    analysis: Mapping[str, CellAnalysis] | None = None,
    ran: Mapping[str, str] | None = None,
    freshness: Mapping[str, Freshness] | None = None,
) -> Document:
    """The host document: the kernel's code, with `codes` edited in.

    With `freshness` the host judges every result, each current unless named.
    """

    compiled = {cell_id: code for cell_id, (code, _defs, _refs) in KERNEL.items()}
    ran = {**compiled, **(ran or {})}
    current: dict[str, str | None] = {**compiled, **(codes or {})}
    return Document(
        cells={
            cell_id: DocumentCell(
                cell_id,
                code,
                None,
                fingerprint=KERNEL[cell_id][0] if code is None else code,
                ran=ran.get(cell_id),
                freshness=None
                if freshness is None
                else freshness.get(cell_id, "current"),
            )
            for cell_id, code in current.items()
        },
        version=7,
        etag="rev-7",
        analysis=analysis,
    )


def _cut(snapshot: RuntimeSnapshot, *cell_ids: str) -> Cut:
    request = BriefRequest(id="chat-1", channel="chat", note="", cell_ids=cell_ids)
    cut = gather(request, snapshot, reader=LIVE_READER)
    assert json.loads(json.dumps(cut)) == cut
    return cut


def _parents(cut: Cut) -> dict[str, list[str] | None]:
    return {step["id"]: step["parents"] for step in cut["dataflow"]}


def test_a_kernel_that_compiled_the_notebook_supplies_its_parents() -> None:
    snapshot = collect_runtime_snapshot(["cell-chart"], document=_document())

    cut = _cut(snapshot, "cell-chart")

    assert _parents(cut) == {
        "cell-chart": ["cell-net"],
        "cell-net": ["cell-data"],
        "cell-data": [],
    }


def test_an_edit_that_renames_a_definition_leaves_parents_unknown() -> None:
    document = _document({"cell-data": "raw = load()"})
    snapshot = collect_runtime_snapshot(["cell-chart"], document=document)

    cut = _cut(snapshot, "cell-chart")
    cells = {cell["id"]: cell for cell in cut["cells"]}

    assert _parents(cut) == {"cell-chart": None}
    assert (cells["cell-chart"]["defines"], cells["cell-chart"]["reads"]) == (
        [],
        ["chart", "net"],
    )


def test_an_edited_cell_shows_no_names_from_the_code_it_ran() -> None:
    document = _document({"cell-net": "net = sales.dropna()"})
    snapshot = collect_runtime_snapshot(["cell-net"], document=document)

    cut = _cut(snapshot, "cell-net")
    net = next(cell for cell in cut["cells"] if cell["id"] == "cell-net")

    assert (net["defines"], net["reads"], net["state"]) == (None, None, "stale")
    assert _parents(cut) == {"cell-net": None}


def test_an_edit_that_binds_no_name_keeps_the_other_cells_parents() -> None:
    document = _document({"cell-chart": "chart(net, title='Net')"})
    snapshot = collect_runtime_snapshot(["cell-net"], document=document)

    cut = _cut(snapshot, "cell-net")

    assert _parents(cut) == {"cell-net": ["cell-data"], "cell-data": []}


def test_the_host_analysis_supplies_the_graph_of_the_current_document() -> None:
    document = _document(
        {"cell-net": "net = raw[raw.amount > 0]", "cell-data": "raw = load()"},
        analysis={
            "cell-data": CellAnalysis(("raw",), ("load",), ()),
            "cell-net": CellAnalysis(("net",), ("raw",), ("cell-data",)),
            "cell-chart": CellAnalysis((), ("chart", "net"), ("cell-net",)),
        },
    )
    snapshot = collect_runtime_snapshot(["cell-chart"], document=document)

    cut = _cut(snapshot, "cell-chart")
    cells = {cell["id"]: cell for cell in cut["cells"]}

    assert _parents(cut) == {
        "cell-chart": ["cell-net"],
        "cell-net": ["cell-data"],
        "cell-data": [],
    }
    assert cells["cell-net"]["reads"] == ["raw"]
    assert cells["cell-net"]["state"] == "stale"


def test_analysis_without_a_graph_names_the_cells_and_leaves_parents_to_the_kernel() -> (
    None
):
    document = _document(
        {"cell-net": "net = sales.dropna()"},
        analysis={
            "cell-data": CellAnalysis(("sales",), ("load",), None),
            "cell-net": CellAnalysis(("net",), ("sales",), None),
            "cell-chart": CellAnalysis((), ("chart", "net"), None),
        },
    )
    snapshot = collect_runtime_snapshot(["cell-net"], document=document)

    cut = _cut(snapshot, "cell-net")
    net = next(cell for cell in cut["cells"] if cell["id"] == "cell-net")

    assert (net["defines"], net["reads"]) == (["net"], ["sales"])
    assert _parents(cut) == {"cell-net": None}


def test_a_cycle_in_the_analysis_ends_the_walk_once_each_cell_is_seen() -> None:
    document = _document(
        analysis={
            "cell-data": CellAnalysis(("sales",), ("net",), ("cell-net",)),
            "cell-net": CellAnalysis(("net",), ("sales",), ("cell-data",)),
            "cell-chart": CellAnalysis((), ("net",), ("cell-net",)),
        },
    )
    snapshot = collect_runtime_snapshot(["cell-chart"], document=document)

    cut = _cut(snapshot, "cell-chart")

    assert [(step["id"], step["distance"]) for step in cut["dataflow"]] == [
        ("cell-chart", 0),
        ("cell-net", 1),
        ("cell-data", 2),
    ]
    assert _parents(cut)["cell-data"] == ["cell-net"]


def test_a_withheld_cell_stays_in_the_notebook_without_source() -> None:
    snapshot = collect_runtime_snapshot(
        ["cell-chart"], document=_document({"cell-net": None})
    )

    cut = _cut(snapshot, "cell-chart")
    cells = {cell["id"]: cell for cell in cut["cells"]}

    assert "cell-net" not in snapshot.notebook_cells()
    assert snapshot.complete is False
    assert cells["cell-net"]["withheld"] is True
    assert cells["cell-net"]["defines"] == ["net"]
    assert _parents(cut) == {
        "cell-chart": ["cell-net"],
        "cell-net": ["cell-data"],
        "cell-data": [],
    }


def test_a_withheld_cell_edited_since_it_ran_has_unknown_names_and_parents() -> None:
    document = _document({"cell-net": None}, ran={"cell-net": "net = sales"})
    snapshot = collect_runtime_snapshot(["cell-net"], document=document)

    cut = _cut(snapshot, "cell-net")
    net = next(cell for cell in cut["cells"] if cell["id"] == "cell-net")

    assert (net["withheld"], net["defines"], net["state"]) == (True, None, "stale")
    assert _parents(cut) == {"cell-net": None}


def test_standalone_text_marks_withheld_source_and_unknown_upstream_ids() -> None:
    document = _document({"cell-net": None, "cell-chart": "chart(net, title='Net')"})
    snapshot = collect_runtime_snapshot(["cell-net", "cell-chart"], document=document)

    text = standalone_text(
        snapshot,
        [
            selection(selection_id="s1", output_cell_id="cell-net"),
            selection(selection_id="s2", output_cell_id="cell-chart"),
        ],
        "s2",
    )

    assert "`cell-net` (source withheld)" in text
    assert "marimo withholds the source of `cell-net`" in text
    assert "- Upstream IDs: unknown" in text
    assert "Upstream IDs are unknown for `cell-chart`" in text


@pytest.mark.parametrize("reason", ["replaced", "updated"])
def test_a_result_the_host_judges_outdated_is_stale_though_its_code_is_unchanged(
    reason: Freshness,
) -> None:
    document = _document(freshness={"cell-net": reason, "cell-chart": reason})
    snapshot = collect_runtime_snapshot(["cell-chart"], document=document)

    cut = _cut(snapshot, "cell-chart")
    states = {cell["id"]: cell["state"] for cell in cut["cells"]}

    assert states == {"cell-chart": "stale", "cell-net": "stale", "cell-data": "idle"}


@pytest.mark.parametrize(
    ("code", "state"),
    [
        pytest.param('mo.md("## Sales by month")', "idle", id="markdown"),
        pytest.param("total = net.sum()", "unrun", id="python"),
    ],
)
def test_a_cell_with_no_result_has_run_only_when_it_shows_its_markdown(
    code: str, state: str
) -> None:
    # marimo renders constant Markdown when it starts, with no execution and
    # before the kernel compiles the cell.
    document = _document(freshness={})
    added = DocumentCell("cell-new", code, None, fingerprint=code, freshness="unknown")
    document = dataclasses.replace(
        document, cells={**document.cells, "cell-new": added}
    )
    snapshot = collect_runtime_snapshot(["cell-new"], document=document)

    cut = _cut(snapshot, "cell-new")
    new = next(cell for cell in cut["cells"] if cell["id"] == "cell-new")

    assert new["state"] == state
