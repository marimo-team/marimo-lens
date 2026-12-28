"""The analyst selects a cell's code, or lines of it, and agents read that code."""

from __future__ import annotations

import pathlib
from typing import Any

import pytest
from marimo_lens._core.notebook.code_lines import follow_lines

from tests.support.browser import BrowserLens
from tests.support.factories import record_lines, selection
from tests.support.kernel import FakeNotebook

DATA = "rows = read()\nsales = rows[rows.kind == 'sale']\nrefunds = rows[rows.kind == 'refund']"


def _code(
    lines: dict[str, Any] | None = None, *, cell_id: str = "cell-data"
) -> dict[str, Any]:
    target: dict[str, Any] = {
        "kind": "code",
        "cellIds": [cell_id],
        "documentId": "document-1",
        "documentPath": "/",
    }
    if lines is not None:
        target["lines"] = lines
    request = selection(output_cell_id=cell_id, target=target)
    request["anchor"] = {"kind": "rect", "x": 0.05, "y": 0, "width": 0.95, "height": 1}
    del request["domHint"]
    return request


SALES_LINE = {"start": 2, "end": 2, "text": "sales = rows[rows.kind == 'sale']"}


@pytest.fixture
def data(notebook: FakeNotebook) -> FakeNotebook:
    notebook.set("cell-data", DATA)
    return notebook


def test_a_whole_cell_selection_covers_every_line_of_its_code(
    data: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(_code())

    [request] = lens.requests

    assert request.mark is not None
    assert (request.cells, request.mark.lines, request.mark.unavailable) == (
        ("cell-data",),
        (1, 3),
        None,
    )


def test_selected_lines_follow_an_edit_that_moves_them(data: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(_code(SALES_LINE))

    data.set("cell-data", "# Point-of-sale rows\n" + DATA)
    [request] = lens.requests

    assert request.mark is not None
    assert request.mark.lines == (3, 3)


def test_selected_lines_that_are_deleted_leave_the_target_unavailable(
    data: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(_code(SALES_LINE))

    data.set(
        "cell-data",
        "rows = read()\nprint(rows)\nrefunds = rows[rows.kind == 'refund']\n",
    )
    [request] = lens.requests

    assert request.mark is not None
    assert request.mark.lines is None
    assert (
        request.mark.unavailable == "The selected lines are gone from the cell's code."
    )


def test_the_brief_names_the_selected_lines_and_where_they_are_now(
    data: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(_code(SALES_LINE))
    data.set("cell-data", "# Point-of-sale rows\n" + DATA)

    brief = lens.brief()

    assert "Part: line 2 of its cell's code, now line 3." in brief


def test_the_text_shows_the_selected_lines_of_the_code(data: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(_code(SALES_LINE))

    text = lens.text()

    assert "### S1 (current) on notebook cell code" in text
    assert "- Attention: the selected code" in text
    assert (
        "- Selected code: line 2\n```python\nsales = rows[rows.kind == 'sale']\n```"
        in text
    )


def test_a_code_request_shows_its_receipt_below_the_code(data: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(_code(SALES_LINE))
    data.set("cell-data", DATA.replace("'sale'", "'sale' and rows.amount > 0"))
    lens.resolve(lens.requests["selection-1"], summary="Kept positive sales.")

    [reply] = lens.synced_requests()

    assert reply["receipt"] == {"cellId": "cell-data", "at": "code"}


def test_the_record_keeps_the_code_target_with_its_lines(
    tmp_path: pathlib.Path, data: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(_code(SALES_LINE))
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")

    assert line["trace"]["target"]["kind"] == "code"
    assert line["trace"]["target"]["lines"] == SALES_LINE


@pytest.mark.parametrize(
    "lines",
    [
        {"start": 3, "end": 2, "text": "x"},
        {"start": 1, "end": 2, "text": "one line"},
    ],
    ids=["end-before-start", "text-with-other-line-count"],
)
def test_a_code_target_refuses_lines_that_do_not_match_their_text(
    notebook: FakeNotebook, lines: dict[str, Any]
) -> None:
    lens = BrowserLens()

    assert lens.refused("selection.put", _put(lens, _code(lines))) == "invalid_request"


def _put(lens: BrowserLens, request: dict[str, Any]) -> dict[str, Any]:
    return {
        "selection": request,
        "imageAction": "clear",
        "commit": False,
        "expectedRevision": lens.revision,
    }


CODE = "import polars as pl\n\nsales = load()\nnet = sales.sum()\nnet"
SELECTED = {"start": 3, "end": 4, "text": "sales = load()\nnet = sales.sum()"}


@pytest.mark.parametrize(
    ("code", "lines", "found"),
    [
        (CODE, SELECTED, (3, 4)),
        ("# Sales\n# by region\n" + CODE, SELECTED, (5, 6)),
        (
            "\n".join([SELECTED["text"], "pass", "pass", SELECTED["text"]]),
            {**SELECTED, "start": 6, "end": 7},
            (5, 6),
        ),
        (CODE.replace("net = sales.sum()", "net = sales.sum() * 2"), SELECTED, (3, 4)),
        ("import polars as pl\n\nnet\nprint(net)\ndone", SELECTED, None),
        ("import polars as pl", SELECTED, None),
    ],
    ids=["kept", "moved", "nearest", "edited-inside", "deleted", "shorter"],
)
def test_lines_follow_by_the_rule_the_browser_follows(
    code: str, lines: dict[str, Any], found: tuple[int, int] | None
) -> None:
    assert follow_lines(code, lines) == found
