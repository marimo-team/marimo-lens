"""Lens records an edit outside a request only where a recorded change lives."""

from __future__ import annotations

import pathlib

import pytest

from tests.support.browser import BrowserLens
from tests.support.factories import record_codes, record_lines, requested, selection
from tests.support.kernel import SALES, FakeNotebook

REFUNDS = 'net = sales[sales.kind != "refund"]'
SECRET = "sk-live-4242"


def _edits(path: pathlib.Path) -> list[dict]:
    return record_lines(path, "edit")


def _changes(
    notebook: pathlib.Path, line: dict
) -> list[tuple[str, str | None, str | None]]:
    codes = record_codes(notebook)
    return [
        (change["cellId"], codes.get(change["before"]), codes.get(change["after"]))
        for change in line["changes"]
    ]


def _written(folder: pathlib.Path) -> bytes:
    """Every byte Lens wrote beside the notebooks in `folder`."""

    return b"".join(
        path.read_bytes()
        for path in sorted((folder / "__marimo__").rglob("*"))
        if path.is_file()
    )


def _drop_refunds(
    lens: BrowserLens, notebook: FakeNotebook, *, code: str = REFUNDS
) -> None:
    """Resolve a request that writes `code` in `cell-net`, which holds a recorded change from then on."""

    request = lens.open_request("Drop the refunds")
    notebook.set("cell-net", code)
    lens.resolve(request, summary="Refunds are out.")


def _status(lens: BrowserLens) -> tuple[str, str | None, list[str]]:
    """The first request's change: its status, what changed it, and where its code moved."""

    [change] = requested(lens.history())[0]["changes"]
    moved = [cell for item in change["statements"] for cell in item["movedTo"]]
    return change["status"], change["changedBy"], moved


def _named(edit: dict) -> str:
    """How `changedBy` names an edit line."""

    return edit["id"].replace("e-", "edit-", 1)


def test_a_notebook_nobody_asked_about_leaves_no_file(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    notebook.set("cell-data", f'key = "{SECRET}"')
    notebook.set("cell-data", SALES["cell-data"])
    notebook.set("cell-new", "total = 1")
    notebook.delete("cell-new")
    notebook.disconnect()
    lens.close()

    assert not (tmp_path / "__marimo__").exists()


def test_a_secret_typed_and_deleted_elsewhere_reaches_no_byte(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    # Typed and deleted before a run, across one, and beside a recorded cell.
    notebook.type("cell-data", f'key = "{SECRET}"')
    notebook.type("cell-data", SALES["cell-data"])
    notebook.set("cell-data", f'key = "{SECRET}"')
    notebook.type("cell-net", "net = sales")
    notebook.set("cell-data", SALES["cell-data"])
    # A request that points at the cell and changes nothing.
    notebook.set("cell-data", f'key = "{SECRET}"')
    lens.put(selection(output_cell_id="cell-data"), commit=True)
    lens.resolve(lens.requests["selection-1"], summary="It loads the sales.")
    # A request the analyst deletes, and a drawing beside it.
    lens.put(selection(selection_id="selection-2", label="S2"), commit=True)
    lens.put(selection(selection_id="selection-3", label="S3"))
    notebook.set("cell-data", f'key = "{SECRET}2"')
    notebook.set("cell-data", SALES["cell-data"])
    notebook.set("cell-chart", f'chart(net, key="{SECRET}")')
    for selection_id in ("selection-2", "selection-3"):
        lens.command(
            "selection.delete",
            {"selectionId": selection_id, "expectedRevision": lens.revision},
        )
    notebook.set("cell-chart", SALES["cell-chart"])
    lens.close()

    assert SECRET.encode() not in _written(tmp_path)
    assert [
        change["cellId"]
        for edit in _edits(tmp_path / "sales.py")
        for change in edit["changes"]
    ] == ["cell-net"]


def test_an_edit_of_a_recorded_change_names_what_removed_it(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.set("cell-net", "net = sales[sales.amount > 1]")
    notebook.set("cell-net", "net = sales[sales.amount > 2]")

    first, second = _edits(tmp_path / "sales.py")
    assert _changes(tmp_path / "sales.py", first) == [
        ("cell-net", REFUNDS, "net = sales[sales.amount > 1]")
    ]
    assert _changes(tmp_path / "sales.py", second) == [
        (
            "cell-net",
            "net = sales[sales.amount > 1]",
            "net = sales[sales.amount > 2]",
        )
    ]
    assert _status(lens)[:2] == ("rewritten", _named(first))


def test_typing_without_a_run_waits_and_a_run_writes_one_edit(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.type("cell-net", "net = sales[sales.amount > 1]")
    notebook.type("cell-net", "net = sales[sales.amount > 10]")
    waiting = _edits(tmp_path / "sales.py")

    notebook.set("cell-net", "net = sales[sales.amount > 100]")

    [edit] = _edits(tmp_path / "sales.py")
    assert waiting == []
    assert edit["serving"] == []
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales[sales.amount > 100]")
    ]


def test_typing_back_to_the_starting_code_records_nothing(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.type("cell-net", "net = sales[sales.amount > 10]")
    notebook.set("cell-net", REFUNDS)

    assert _edits(tmp_path / "sales.py") == []


@pytest.mark.parametrize(
    "reloaded", [REFUNDS, "net = sales[\n    sales.kind != 'refund'\n]"]
)
def test_a_restart_keeps_who_removed_a_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, reloaded: str
) -> None:
    path = tmp_path / "sales.py"
    first = FakeNotebook(monkeypatch, path, dict(SALES))
    lens = BrowserLens()
    _drop_refunds(lens, first)
    lens.close()
    # marimo numbers the cells anew when it loads the notebook.
    second = FakeNotebook(
        monkeypatch,
        path,
        {"a": SALES["cell-data"], "b": reloaded, "c": SALES["cell-chart"]},
    )
    lens = BrowserLens()
    second.set("a", f'sales = load("{SECRET}")')
    second.set("b", "net = sales")

    [edit] = _edits(path)
    assert _changes(path, edit) == [("b", reloaded, "net = sales")]
    assert _status(lens)[:2] == ("removed", _named(edit)) or _status(lens)[:2] == (
        "rewritten",
        _named(edit),
    )
    assert SECRET.encode() not in _written(tmp_path)


def test_a_new_cell_with_recorded_starting_code_is_no_recorded_cell(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    path = tmp_path / "sales.py"
    first = FakeNotebook(monkeypatch, path, dict(SALES))
    lens = BrowserLens()
    _drop_refunds(lens, first, code="")
    lens.close()
    second = FakeNotebook(monkeypatch, path, {"a": SALES["cell-data"], "b": ""})
    BrowserLens()
    second.set("c", "")
    second.set("c", f'key = "{SECRET}"')

    assert _edits(path) == []


def _split(notebook: FakeNotebook) -> None:
    notebook.type("cell-net", "rows = sales")
    notebook.set("cell-split", REFUNDS)


def _merge(notebook: FakeNotebook) -> None:
    notebook.type("cell-chart", f"{REFUNDS}\nchart(net)")
    notebook.remove("cell-net")
    notebook.complete_run()


def _helper(notebook: FakeNotebook) -> None:
    notebook.type(
        "cell-helper",
        'def drop_refunds(rows):\n    return rows[sales.kind != "refund"]',
    )
    notebook.set("cell-net", "net = drop_refunds(sales)")


@pytest.mark.parametrize(
    ("move", "cell_id"),
    [(_split, "cell-split"), (_merge, "cell-chart"), (_helper, "cell-helper")],
)
def test_the_cell_a_recorded_change_moves_into_is_recorded_with_it(
    tmp_path: pathlib.Path, notebook: FakeNotebook, move, cell_id: str
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.type("cell-data", f'sales = load("{SECRET}")')
    move(notebook)

    [edit] = _edits(tmp_path / "sales.py")
    assert {change["cellId"] for change in edit["changes"]} == {"cell-net", cell_id}
    assert _status(lens) == ("rewritten", _named(edit), [cell_id])
    assert SECRET.encode() not in _written(tmp_path)

    # The cell the code moved into holds the recorded change from here on.
    notebook.set(cell_id, "moved = 1")
    assert [
        [change["cellId"] for change in line["changes"]]
        for line in _edits(tmp_path / "sales.py")[1:]
    ] == [[cell_id]]


def test_an_edit_before_a_resolution_keeps_its_starting_code_out(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    notebook.set("cell-net", f'net = sales  # "{SECRET}"')
    lens = BrowserLens()
    notebook.type("cell-net", "net = sales")
    _drop_refunds(lens, notebook)
    notebook.set("cell-net", "net = sales[:10]")

    [edit] = _edits(tmp_path / "sales.py")
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales[:10]")
    ]
    assert SECRET.encode() not in _written(tmp_path)


def test_a_change_made_while_a_request_is_open_is_that_request_s_alone(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales")
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    assert _edits(tmp_path / "sales.py") == []
    assert _status(lens)[1] == "selection-1"


def test_a_request_removed_unresolved_records_its_changes_to_recorded_cells(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    lens.put(selection(output_cell_id="cell-chart"), commit=True)
    notebook.set("cell-net", "net = sales")
    notebook.set("cell-chart", "chart(net, title='Net')")
    lens.command(
        "selection.delete",
        {"selectionId": "selection-1", "expectedRevision": lens.revision},
    )

    [edit] = _edits(tmp_path / "sales.py")
    assert edit["serving"] == ["selection-1"]
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales")
    ]


def test_a_deleted_drawing_names_no_request_on_the_edit_it_leaves(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales")
    lens.command(
        "selection.delete",
        {"selectionId": "selection-1", "expectedRevision": lens.revision},
    )

    [edit] = _edits(tmp_path / "sales.py")
    assert edit["serving"] == []


def test_the_last_lens_closing_writes_the_waiting_edits(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.type("cell-net", "net = sales")

    lens.close()

    [edit] = _edits(tmp_path / "sales.py")
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales")
    ]


def test_history_shows_an_edit_as_a_row_with_no_request_and_no_author(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.set("cell-net", "net = sales")

    _request, edit = lens.history()

    assert edit["channel"] == "edit"
    assert edit["serving"] == []
    assert edit["cellIds"] == ["cell-net"]
    assert [(change["cellId"], change["status"]) for change in edit["changes"]] == [
        ("cell-net", "present")
    ]
    assert "author" not in edit


def test_an_edit_changed_later_names_what_changed_it(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.set("cell-net", "net = sales[:10]")
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    _first, edit, request = lens.history()

    assert request["channel"] == "selection"
    assert [change["changedBy"] for change in edit["changes"]] == ["selection-1"]


def test_a_lens_that_cannot_follow_records_no_edits_and_keeps_its_requests(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    notebook = FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES), host=False)
    lens = BrowserLens()
    lens.put(selection(note="Central looks off", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["selection-1"], summary="Dropped refunds.")

    [line] = record_lines(tmp_path / "sales.py")
    assert (line["note"], line["summary"], line["changes"]) == (
        "Central looks off",
        "Dropped refunds.",
        [],
    )
    assert line["baseline"]["reason"].startswith(
        "Lens could not follow the notebook's changes"
    )


def test_a_resolution_records_an_edit_the_stream_has_not_delivered_yet(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.lagging = True
    notebook.set("cell-net", REFUNDS)

    lens.resolve(lens.requests["selection-1"], summary="Done.")
    notebook.deliver()
    notebook.set("cell-net", "net = sales")

    [resolved] = record_lines(tmp_path / "sales.py")
    [edit] = _edits(tmp_path / "sales.py")
    assert _changes(tmp_path / "sales.py", resolved) == [
        ("cell-net", SALES["cell-net"], REFUNDS)
    ]
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales")
    ]


def test_an_unresolved_request_leaves_out_what_a_request_beside_it_recorded(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"), commit=True)
    _drop_refunds(lens, notebook)
    notebook.set("cell-net", "net = sales")
    lens.command(
        "selection.delete",
        {"selectionId": "selection-1", "expectedRevision": lens.revision},
    )

    [edit] = _edits(tmp_path / "sales.py")
    assert edit["serving"] == ["selection-1"]
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales")
    ]


def test_withheld_source_is_no_change_to_the_cell(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _drop_refunds(lens, notebook)
    notebook.withhold("cell-net")
    notebook.complete_run()
    notebook.reveal("cell-net")
    notebook.set("cell-net", "net = sales")

    [edit] = _edits(tmp_path / "sales.py")
    assert _changes(tmp_path / "sales.py", edit) == [
        ("cell-net", REFUNDS, "net = sales")
    ]


def test_a_request_that_only_points_keeps_no_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    notebook.set("cell-data", f'sales = load("{SECRET}")')
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-data"), commit=True)
    lens.resolve(lens.requests["selection-1"], summary="It loads the sales.")
    lens.close()

    assert SECRET.encode() not in _written(tmp_path)
    # A new kernel still finds the cell, under its new ID.
    FakeNotebook(
        monkeypatch,
        tmp_path / "sales.py",
        {"a": SALES["cell-net"], "b": f'sales = load("{SECRET}")'},
    )
    lens = BrowserLens()
    [row] = lens.history("b")
    assert row["cellIds"] == ["b"]
    [entry] = lens.synced_requests()
    assert entry["selection"]["target"]["cellIds"] == ["b"]
