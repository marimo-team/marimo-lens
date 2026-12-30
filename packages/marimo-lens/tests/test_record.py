from __future__ import annotations

import pathlib
import sys

import pytest

from tests.support.browser import BrowserLens
from tests.support.factories import (
    record_codes,
    record_lines,
    selection,
)
from tests.support.kernel import SALES, FakeNotebook


def test_resolve_writes_one_line_with_the_request_and_its_changes(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Central looks off", output_cell_id="cell-chart"))
    notebook.set(
        "cell-net", 'net = sales[(sales.amount > 0) & (sales.kind != "refund")]'
    )

    lens.resolve(lens.requests["selection-1"], summary="Dropped refunds.")

    [line] = record_lines(tmp_path / "sales.py")
    assert line["request"] == "selection-1"
    assert line["channel"] == "selection"
    assert line["label"] == "S1"
    assert line["note"] == "Central looks off"
    assert line["summary"] == "Dropped refunds."
    assert line["revision"] == 2
    assert [cell["cellId"] for cell in line["trace"]["cells"]] == ["cell-chart"]
    assert line["trace"]["target"]["cellIds"] == ["cell-chart"]
    assert line["trace"]["anchor"] == {"kind": "point", "x": 0.25, "y": 0.75}
    [change] = line["changes"]
    codes = record_codes(tmp_path / "sales.py")
    assert change["cellId"] == "cell-net"
    assert codes[change["before"]] == "net = sales[sales.amount > 0]"
    assert codes[change["after"]].endswith('(sales.kind != "refund")]')
    assert line["concurrent"] == []
    assert line["baseline"] == {
        "status": "complete",
        "reason": None,
        "repeated": [],
        "alike": [],
    }


def test_batch_resolve_writes_one_line_per_selection_naming_each_other(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    first = selection(selection_id="selection-1", label="S1", note="Too high")
    second = selection(selection_id="selection-2", label="S2", note="Too low")
    lens.put(first, commit=True)
    lens.put(second, commit=True)

    lens.resolve(
        lens.requests["selection-1"],
        lens.requests["selection-2"],
        summary="Checked both.",
    )

    lines = record_lines(tmp_path / "sales.py")
    assert [(line["request"], line["note"]) for line in lines] == [
        ("selection-1", "Too high"),
        ("selection-2", "Too low"),
    ]
    assert [line["concurrent"] for line in lines] == [["selection-2"], ["selection-1"]]
    assert {line["revision"] for line in lines} == {3}


def test_changes_include_added_deleted_and_edited_cells(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales[sales.amount >= 0]")
    notebook.set("cell-refunds", "refunds = sales[sales.amount < 0]")
    notebook.delete("cell-data")

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    changes = {
        change["cellId"]: (change["before"] is None, change["after"] is None)
        for change in line["changes"]
    }
    assert changes == {
        "cell-data": (False, True),
        "cell-net": (False, False),
        "cell-refunds": (True, False),
    }


def test_reopened_selection_takes_a_fresh_baseline(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales")
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    [entry] = lens.synced_requests()
    lens.command(
        "selection.reopen",
        {
            "selectionId": "selection-1",
            "opening": entry["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": lens.revision,
        },
    )
    notebook.set("cell-data", "sales = load(fresh=True)")

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    first, second = record_lines(tmp_path / "sales.py")
    assert [change["cellId"] for change in first["changes"]] == ["cell-net"]
    assert [change["cellId"] for change in second["changes"]] == ["cell-data"]


def test_record_follows_the_python_cache_prefix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    prefix = tmp_path / "cache"
    monkeypatch.setattr(sys, "pycache_prefix", str(prefix))
    notebook = tmp_path / "work" / "sales.py"
    FakeNotebook(monkeypatch, notebook, {"cell-chart": "chart()"})
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    relative = notebook.parent.relative_to(notebook.anchor)
    path = prefix / relative / "__marimo__" / "lens" / "sales.py.jsonl"
    assert path.read_text(encoding="utf-8").count("marimo-lens.resolved/2") == 1
    assert not (notebook.parent / "__marimo__").exists()


def test_failed_write_keeps_the_resolution_and_retries_with_the_next_one(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    blocker = tmp_path / "__marimo__"
    blocker.write_text("a file where the folder belongs")
    lens = BrowserLens()
    lens.put(selection(selection_id="selection-1", label="S1"))

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    assert [row["id"] for row in lens.history()] == ["selection-1"]
    blocker.unlink()
    lens.put(selection(selection_id="selection-2", label="S2"))
    lens.resolve(lens.requests["selection-2"], summary="Done.")

    assert [line["request"] for line in record_lines(tmp_path / "sales.py")] == [
        "selection-1",
        "selection-2",
    ]


def test_unsaved_notebook_keeps_lines_until_it_has_a_file_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    notebook = FakeNotebook(monkeypatch, None, {"cell-chart": "chart()"})
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    saved = tmp_path / "untitled.py"
    notebook.context.globals["__file__"] = str(saved)

    lens.history()

    assert [line["request"] for line in record_lines(saved)] == ["selection-1"]


def test_a_lens_that_cannot_follow_the_notebook_says_so_in_each_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    notebook = FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES), host=False)
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales")

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    assert line["changes"] == []
    assert line["baseline"]["status"] == "incomplete"
    assert line["baseline"]["reason"] == (
        "Lens could not follow the notebook's changes: Lens follows a notebook "
        "only in a local marimo editor"
    )


def test_a_cell_added_while_a_request_is_open_belongs_to_it(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.type("cell-broken", "y = (")

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    codes = record_codes(tmp_path / "sales.py")
    assert [
        (change["cellId"], change["before"], codes[change["after"]])
        for change in line["changes"]
    ] == [("cell-broken", None, "y = (")]


def test_an_edit_that_breaks_a_cell_records_its_text(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    # marimo drops a cell from its graph when new code fails to compile.
    notebook.set("cell-net", "net = sales[")

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    [change] = line["changes"]
    codes = record_codes(tmp_path / "sales.py")
    assert change["cellId"] == "cell-net"
    assert codes[change["after"]] == "net = sales["


def test_names_beyond_the_record_bound_do_not_block_the_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    long_name = "n" * 300
    FakeNotebook(monkeypatch, tmp_path / "sales.py", {"cell-chart": f"{long_name} = 1"})
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    assert line["trace"]["cells"][0]["defines"] == ["n" * 256]


def test_a_cell_nested_past_the_recursion_limit_still_records_and_reports(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    notebook.set("cell-steps", "steps = sales" + ".pipe(step)" * 300)
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-steps", "steps = sales" + ".pipe(step)" * 301)

    lens.resolve(lens.requests["selection-1"], summary="One more step.")

    [line] = record_lines(tmp_path / "sales.py")
    assert [change["cellId"] for change in line["changes"]] == ["cell-steps"]
    [row] = lens.history()
    assert [change["status"] for change in row["changes"]] == ["present"]
    assert lens.check() == []


def test_a_code_text_past_its_bound_is_named_but_left_out(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = '" + "x" * (256 * 1024) + "'")

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    [change] = line["changes"]
    codes = record_codes(tmp_path / "sales.py")
    assert codes[change["before"]] == "net = sales[sales.amount > 0]"
    assert change["after"] is not None and change["after"] not in codes
    assert (
        line["baseline"]["reason"] == "code longer than 262,144 characters was left out"
    )
