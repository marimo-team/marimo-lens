"""Earlier requests relate to the open request by the part they pointed at.

Two selections on one cell's whole output, or on one value of a cell, are on
the same thing in any document. An authored `data-marimo-lens-output`
identity tells apart the several things one cell or value draws, and a
`data-marimo-lens-part` identity names one part within that output. Within
one rendering the element under the mark compares too, and equal text alone
never proves two marks sat on one element.
"""

from __future__ import annotations

from typing import Any

import pytest
from marimo_lens import evaluation

from tests.support.browser import BrowserLens
from tests.support.factories import selection
from tests.support.kernel import FakeNotebook

REPORT = {
    "kind": "dom",
    "cellIds": ["cell-chart"],
    "sources": [{"cellId": "cell-chart", "selector": None}],
    "documentId": "document-app",
    "documentPath": "/app",
    "domSelector": "#revenue",
}


def _pointed(
    selection_id: str,
    *,
    output: str | None = None,
    part: str | None = None,
    path: str | None = None,
    text: str | None = None,
    target: dict[str, Any] | None = None,
    cell: str = "cell-chart",
) -> dict[str, Any]:
    """A selection on `cell` whose mark sat on the element at `path` showing `text`."""

    value = selection(
        selection_id=selection_id,
        label=f"S{selection_id[1:]}",
        note=f"Note {selection_id}",
        output_cell_id=cell,
        target=target,
    )
    if path is not None:
        frame: dict[str, Any] = {
            "path": path,
            "bounds": {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0},
        }
        if text is not None:
            frame["text"] = text
        value["anchor"] = {**value["anchor"], "frame": frame}
    if output is not None:
        value["output"] = output
    if part is not None:
        value["part"] = part
    return value


def _resolved(lens: BrowserLens, *values: dict[str, Any]) -> None:
    for value in values:
        lens.put(value)
        lens.resolve(lens.requests[value["id"]], summary="Done.")


def _relations(lens: BrowserLens) -> dict[str, str | None]:
    cut = evaluation.cut(lens)
    assert cut is not None
    assert cut["earlier"] is not None
    return {row["id"]: row["relation"] for row in cut["earlier"]}


def test_one_authored_part_is_one_part_across_documents_and_targets(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(
        lens,
        _pointed("s1", part="revenue-chart", path="div > canvas"),
        _pointed("s2", part="cost-chart", path="div > canvas"),
    )
    lens.put(_pointed("s3", part="revenue-chart", path="canvas", target=REPORT))

    assert _relations(lens) == {"s1": "same-part", "s2": "other-part"}


def test_one_part_id_in_two_outputs_of_a_cell_names_two_parts(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        _pointed("s1", output="revenue", part="2012", path="div > svg > rect"),
        _pointed("s2", output="cost", part="2012", path="div > svg > rect"),
    )
    lens.put(_pointed("s3", output="revenue", part="2012", path="div > svg > rect"))

    assert _relations(lens) == {"s1": "same-part", "s2": "other-part"}
    current, rows = lens.brief().split("Earlier requests on these cells and upstream")
    assert 'Output ID: "revenue"' in current
    assert 'Part ID: "2012"' in current
    assert 'on another part, the part "2012" of the output "cost"' in rows


def test_one_output_in_a_report_and_the_notebook_is_one_part(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(
        lens,
        _pointed("s1", output="revenue", path="div > canvas"),
        _pointed("s2", output="cost", path="div > canvas"),
    )
    lens.put(_pointed("s3", output="revenue", path="canvas", target=REPORT))

    assert _relations(lens) == {"s1": "same-part", "s2": "other-part"}


def test_other_parts_of_one_output_are_other_parts(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(lens, _pointed("s1", output="revenue", part="2013", path="rect"))
    lens.put(_pointed("s2", output="revenue", part="2012", path="rect", target=REPORT))

    assert _relations(lens) == {"s1": "other-part"}
    rows = lens.brief().split("Earlier requests on these cells and upstream")[1]
    assert 'the part "2013" of the output "revenue"' in rows


def test_a_whole_output_beside_a_part_of_it_is_uncertain(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", output="revenue", path="div > canvas"))
    lens.put(_pointed("s2", output="revenue", part="2012", path="div > canvas"))

    assert _relations(lens) == {"s1": "uncertain"}


def test_a_part_id_with_an_output_on_one_side_only_is_uncertain(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", part="2012", path="rect"))
    lens.put(_pointed("s2", output="revenue", part="2012", path="rect"))

    assert _relations(lens) == {"s1": "uncertain"}


def _cell(document: str = "/print") -> dict[str, Any]:
    """The whole output of `cell-chart` in the page at `document`."""

    return {
        "kind": "notebook",
        "cellIds": ["cell-chart"],
        "documentId": f"document{document}",
        "documentPath": document,
    }


def _value(*selectors: str | None, document: str = "/app") -> dict[str, Any]:
    """A page element that shows `selectors` of `cell-chart`."""

    return {
        **REPORT,
        "sources": [
            {"cellId": "cell-chart", "selector": selector} for selector in selectors
        ],
        "documentId": f"document{document}",
        "documentPath": document,
    }


def _related(lens: BrowserLens) -> list[str]:
    """The earlier requests the sheet lists as related to the open one."""

    current = lens.requests.current
    assert current is not None
    response = lens.command("related.get", {"selectionId": current.id})
    return [row["id"] for row in response["payload"]["related"]["requests"]]


def test_a_cells_output_is_one_part_in_the_notebook_and_a_page(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        _pointed("s1", path="div > svg > rect", target=_cell()),
        _pointed("s2", path="table > tr", text="North 40", target=_cell()),
        _pointed("s3", path="table > tr", text="South 12", target=_cell()),
    )
    lens.put(_pointed("s4", path="section > tr", text="North 40"))

    # Marks on elements that show other text may sit on two rows of one table.
    assert _relations(lens) == {"s1": "same-part", "s2": "same-part", "s3": "uncertain"}
    assert _related(lens) == ["s2", "s1"]


def test_a_host_page_at_the_editors_path_is_another_rendering(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    page = {**_cell(document="/"), "hostPage": True}
    _resolved(
        lens,
        _pointed("s1", path="p", text="January 42", target=page),
        _pointed("s2", path="svg > rect", target=page),
    )
    lens.put(_pointed("s3", path="div > section", text="Revenue by month"))

    assert _relations(lens) == {"s1": "uncertain", "s2": "same-part"}


def test_a_value_is_one_part_wherever_a_page_shows_it(notebook: FakeNotebook) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    print_page = _value("summary.orders", document="/print")
    _resolved(
        lens,
        _pointed("s1", path="strong", target=print_page),
        _pointed("s2", path="strong", target=_value("summary.revenue")),
        _pointed("s3", path="td", target=_value("summary")),
        _pointed("s4", target=_value("summary.orders", "summary.revenue")),
    )
    lens.put(_pointed("s5", path="b", target=_value("summary.orders")))

    # `summary` holds `summary.orders`, and s4 draws on it among others.
    assert _relations(lens) == {
        "s1": "same-part",
        "s2": "other-part",
        "s3": "uncertain",
        "s4": "uncertain",
    }


@pytest.mark.parametrize(
    ("code", "relation"),
    [
        ("chart = plot(net)\nchart", "same-part"),
        ("chart, table = plot(net)\ntable", "other-part"),
        ("chart = plot(net)\nmo.vstack([chart, net])", "uncertain"),
        ("chart = plot(net)", "uncertain"),
        ("chart = plot(net\nchart", "uncertain"),
    ],
    ids=["shows-it", "shows-another", "shows-both", "shows-nothing", "unreadable"],
)
def test_a_cells_output_is_the_value_its_code_ends_with(
    notebook: FakeNotebook, code: str, relation: str
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(lens, _pointed("s1", path="svg > rect", target=_value("chart")))
    notebook.type("cell-chart", code)
    lens.put(_pointed("s2", path="div > svg > rect"))

    assert _relations(lens) == {"s1": relation}


def test_an_output_named_on_one_side_only_is_uncertain(notebook: FakeNotebook) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(lens, _pointed("s1", output="bars", target=_value("summary")))
    lens.put(_pointed("s2", target=_value("summary")))

    assert _relations(lens) == {"s1": "uncertain"}


def test_one_part_id_in_two_values_names_two_parts(notebook: FakeNotebook) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(lens, _pointed("s1", part="2012", target=_value("cost")))
    lens.put(_pointed("s2", part="2012", target=_value("revenue")))

    assert _relations(lens) == {"s1": "other-part"}


def test_equal_labels_under_different_part_identities_are_different_parts(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", part="north", path="table > tr", text="Total"))
    lens.put(_pointed("s2", part="south", path="table > tr", text="Total"))

    assert _relations(lens) == {"s1": "other-part"}


def test_equal_text_at_another_path_cannot_prove_the_same_part(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        _pointed("s1", path="table:nth-of-type(1) > tr", text="Total"),
        _pointed("s2", path="table:nth-of-type(1) > tr", text="Revenue"),
    )
    lens.put(_pointed("s3", path="table:nth-of-type(2) > tr", text="Total"))

    assert _relations(lens) == {"s1": "uncertain", "s2": "other-part"}
    rows = lens.brief().split("Earlier requests on these cells and upstream")[1]
    assert 'the element showing "Total", which may or may not be this part' in rows


def test_one_element_of_one_rendering_is_the_same_part_without_an_identity(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        _pointed("s1", path="table > tr:nth-of-type(2)", text="Central 40"),
        _pointed("s2", path="table > tr:nth-of-type(2)", text="West 10"),
    )
    lens.put(_pointed("s3", path="table > tr:nth-of-type(2)", text="Central 40"))

    # The row at that path shows other text now, a reorder or a new value.
    assert _relations(lens) == {"s1": "same-part", "s2": "uncertain"}


def test_an_earlier_row_on_an_element_with_no_id_names_no_locator(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    drawing = {
        **_value("summary.orders", "summary.revenue"),
        "domSelector": '[data-marimo-lens-target-id="11-22"]',
    }
    _resolved(lens, _pointed("s1", target=drawing))
    lens.put(_pointed("s2", path="div > svg"))

    assert _relations(lens) == {"s1": "uncertain"}
    rows = lens.brief().split("Earlier requests on these cells and upstream")[1]
    assert "on an element with no unique id, which may or may not be this part" in rows
    assert "target-id" not in rows


def test_one_named_view_on_two_pages_is_one_rendering(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    named = {**REPORT, "viewKey": "report", "sourceKey": "sales.py"}
    moved = {**named, "documentId": "document-print", "documentPath": "/print"}
    _resolved(lens, _pointed("s1", path="canvas", target=moved))
    lens.put(_pointed("s2", path="canvas", target=named))

    assert _relations(lens) == {"s1": "same-part"}


@pytest.mark.parametrize(
    "keys",
    [
        {"viewKey": "summary", "sourceKey": "sales.py"},
        {"viewKey": "report", "sourceKey": "costs.py"},
        {},
    ],
    ids=["other-view", "other-source", "unnamed"],
)
def test_an_identical_selector_in_another_view_proves_nothing(
    notebook: FakeNotebook, keys: dict[str, str]
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    drawing = _value("summary.orders", "summary.revenue")
    named = {**drawing, "viewKey": "report", "sourceKey": "sales.py"}
    _resolved(lens, _pointed("s1", path="canvas", target={**drawing, **keys}))
    lens.put(_pointed("s2", path="canvas", target=named))

    assert _relations(lens) == {"s1": "uncertain"}


def test_a_rerendered_part_keeps_its_identity_where_its_element_moved(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", part="revenue-chart", path="div > canvas"))
    lens.put(_pointed("s2", part="revenue-chart", path="section > div > canvas"))

    assert _relations(lens) == {"s1": "same-part"}


def test_a_part_identity_on_one_side_only_leaves_the_relation_uncertain(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", path="div > canvas"))
    lens.put(_pointed("s2", part="revenue-chart", path="div > canvas"))

    assert _relations(lens) == {"s1": "uncertain"}


def test_one_identity_shared_by_a_dom_target_of_several_cells_is_one_part(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#revenue")
    _resolved(lens, _pointed("s1", part="revenue-chart", path="div > canvas"))
    lens.put(
        _pointed(
            "s2",
            part="revenue-chart",
            target={
                **REPORT,
                "cellIds": ["cell-chart", "cell-net"],
                "sources": [
                    {"cellId": "cell-chart", "selector": None},
                    {"cellId": "cell-net", "selector": "net"},
                ],
            },
        )
    )

    assert _relations(lens) == {"s1": "same-part"}


def test_identities_name_one_part_only_on_shared_producing_cells(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", part="chart", path="canvas", cell="cell-net"))
    lens.put(_pointed("s2", part="chart", path="canvas"))

    assert _relations(lens) == {"s1": "upstream"}


def test_requests_without_a_part_relate_by_their_cells(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.open_request("Check the totals", cells=["cell-chart"])
    notebook.set("cell-chart", "chart(net, log=True)")
    current = lens.requests.current
    assert current is not None
    lens.resolve(current, summary="Done.")
    lens.put(_pointed("s2", part="revenue-chart"))

    relations = _relations(lens)

    assert set(relations.values()) == {"same-producer"}


def test_a_request_naming_no_cells_relates_no_row(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    _resolved(lens, _pointed("s1", part="revenue-chart"))
    lens.open_request("What changed?")

    assert _relations(lens) == {"s1": None}


def test_the_brief_leads_with_this_part_then_rows_it_cannot_place(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        _pointed("s1", part="revenue-chart"),
        _pointed("s2", part="cost-chart"),
        _pointed("s3"),
    )
    lens.put(_pointed("s4", part="revenue-chart"))

    rows = (
        lens.brief()
        .split("those on this part first, then those that feed this request:\n")[1]
        .splitlines()
    )

    assert rows[0].startswith("- S1 (selection, ")
    assert " on this part: " in rows[0]
    assert rows[1].startswith("- S3 (selection, ")
    assert "which may or may not be this part" in rows[1]
    assert rows[2].startswith("- S2 (selection, ")
    assert 'on another part, the part "cost-chart"' in rows[2]


def test_the_record_keeps_the_output_and_part_and_reopen_restores_them(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(
        lens,
        _pointed("s1", output="revenue", part="revenue-chart", path="div > canvas"),
    )

    [row] = [row for row in lens.history() if row["channel"] != "edit"]
    assert row["part"] == {
        "on": "output",
        "output": "revenue",
        "id": "revenue-chart",
        "document": "/",
        "values": [None],
        "view": None,
        "source": None,
        "hostPage": False,
        "selector": None,
        "element": "div > canvas",
        "text": None,
        "at": [0.25, 0.75],
    }

    [entry] = lens.synced_requests()
    lens.command(
        "selection.reopen",
        {
            "selectionId": "s1",
            "opening": entry["opening"],
            "documentId": "document-reloaded",
            "documentPath": "/notebook",
            "expectedRevision": lens.revision,
        },
    )

    [reopened] = lens.synced_selections()
    assert reopened["output"] == "revenue"
    assert reopened["part"] == "revenue-chart"
    assert reopened["target"]["documentPath"] == "/notebook"


def test_a_part_identity_must_be_nonblank_and_bounded() -> None:
    lens = BrowserLens()

    blank = lens.refused(
        "selection.put",
        {
            "selection": _pointed("s1", part="   "),
            "expectedRevision": lens.revision,
            "imageAction": "clear",
            "commit": False,
        },
    )
    long = lens.refused(
        "selection.put",
        {
            "selection": _pointed("s1", part="p" * 129),
            "expectedRevision": lens.revision,
            "imageAction": "clear",
            "commit": False,
        },
    )

    assert blank == long == "invalid_request"
