"""Where a Lens keeps its record, and how a person stops it writing to disk."""

from __future__ import annotations

import pathlib
import threading
from typing import Any

import pytest
from marimo_lens import mount

from tests.support.browser import BrowserLens
from tests.support.factories import png, record_lines, requested, selection
from tests.support.kernel import SALES, FakeNotebook


def _settings(folder: pathlib.Path, table: str) -> None:
    (folder / "pyproject.toml").write_text(f"[tool.marimo-lens]\n{table}\n")


def _disk(folder: pathlib.Path) -> dict[str, bytes]:
    """Every file under the notebook's folder, byte for byte."""

    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _shown(lens: BrowserLens) -> dict[str, Any]:
    """What the sheet and `history()` show."""

    return {
        "requests": lens.synced_requests(),
        "history": lens.history(),
        "check": lens.check(),
    }


def test_a_lens_writes_its_record_beside_the_notebook(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    path = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    assert lens.record == path
    assert path.is_file()
    assert lens.synced_record() == {
        "keeps": "notebook",
        "path": str(path.relative_to(tmp_path)),
    }


def test_an_unsaved_notebook_has_a_record_with_no_file_yet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeNotebook(monkeypatch, None, dict(SALES))
    lens = BrowserLens()

    assert lens.record is None
    assert lens.synced_record() == {"keeps": "notebook", "path": None}


def test_a_session_record_keeps_requests_and_writes_nothing(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    _settings(tmp_path, 'record = "session"')
    before = _disk(tmp_path)
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"), image=png(), commit=True)
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    assert lens.record is None
    assert lens.synced_record() == {"keeps": "session"}
    assert [row["id"] for row in lens.history()] == ["selection-1"]
    assert _disk(tmp_path) == before


def test_record_without_images_writes_lines_that_name_no_png(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    _settings(tmp_path, "record_images = false")
    lens = BrowserLens()
    data = png()
    lens.put(selection(output_cell_id="cell-chart"), image=data)
    assert lens.marks["selection-1"].image == data

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    assert line["trace"]["image"] is None
    assert not (tmp_path / "__marimo__" / "lens" / "images").exists()
    [entry] = lens.synced_requests()
    assert entry["id"] == "selection-1"
    assert "image" not in entry
    [row] = requested(lens.history())
    assert row["image"] is None


def test_the_next_resolution_follows_a_changed_image_setting(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    for number, setting in ((1, "true"), (2, "false")):
        _settings(tmp_path, f"record_images = {setting}")
        mount()
        name = f"selection-{number}"
        lens.put(selection(selection_id=name), image=png(), commit=True)
        lens.resolve(lens.requests[name], summary="Done.")

    images = [line["trace"]["image"] for line in record_lines(tmp_path / "sales.py")]
    assert [image is not None for image in images] == [True, False]


def test_a_drawing_the_analyst_deletes_leaves_no_file(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.command(
        "selection.delete",
        {"selectionId": "selection-1", "expectedRevision": lens.revision},
    )

    assert not (tmp_path / "__marimo__").exists()


def test_a_saved_request_keeps_the_place_its_mark_moved_to(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    drawn = selection(note="Drop the refunds", output_cell_id="cell-chart")
    lens.put(drawn, commit=True)
    lens.put(drawn)
    moved = {"kind": "point", "x": 0.5, "y": 0.5}
    lens.put({**drawn, "anchor": moved})

    first, last = record_lines(tmp_path / "sales.py", "opened")
    assert first["opening"] == last["opening"] == lens.requests["selection-1"].opening
    assert (first["anchor"]["x"], last["anchor"]["x"]) == (0.25, 0.5)


def test_mount_with_unchanged_settings_publishes_nothing(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    published: list[str] = []
    lens.observe(
        lambda change: published.append(change["name"]),
        names=["_state", "_requests", "_selector", "_record"],
    )

    mount()

    assert published == []


def _worked(notebook: FakeNotebook, lens: BrowserLens) -> None:
    """Leave one resolved request with an image and an edit, and one open, in the record."""

    lens.put(selection(output_cell_id="cell-chart"), image=png(), commit=True)
    notebook.set("cell-net", "net = sales")
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    notebook.set("cell-net", "net = sales - 1")
    lens.put(selection(selection_id="selection-2", label="S2"), commit=True)


def test_stopping_writes_nothing_more_to_disk_and_keeps_what_lens_showed(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _worked(notebook, lens)
    shown, disk = _shown(lens), _disk(tmp_path)
    [entry] = lens.synced_requests()

    lens.command("record.stop", {})

    assert lens.record is None
    assert lens.synced_record() == {"keeps": "session"}
    assert _shown(lens) == shown
    lens.command("image.get", {"sha256": entry["image"]["sha256"]})
    assert lens.sent[-1][1] == [png()]

    # Every kind of line: a resolution, an edit, an opening, a close, a mark
    # read, and a standing.
    notebook.set("cell-net", "net = sales - 2")
    lens.resolve(lens.requests["selection-2"], summary="Also done.")
    notebook.set("cell-net", "net = 0")
    lens.put(selection(selection_id="selection-3", label="S3"), commit=True)
    lens.command(
        "selection.delete",
        {"selectionId": "selection-3", "expectedRevision": lens.revision},
    )
    lens.state_standing("selection-1", "confirmed")
    replies = {row["id"]: row for row in lens.synced_requests()}
    assert replies["selection-1"]["state"] == "read"
    lens.command("request.read", {"opening": replies["selection-2"]["opening"]})
    lens.open_request("Explain the dip")

    assert [row["id"] for row in requested(lens.history())] == [
        "selection-1",
        "selection-2",
    ]
    lens.close()
    assert _disk(tmp_path) == disk


def test_a_line_waiting_for_a_write_when_the_record_stops_never_reaches_disk(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    folder = tmp_path / "__marimo__"
    # A file where the folder belongs fails every write.
    folder.write_text("in the way")
    lens.put(selection(output_cell_id="cell-chart"), image=png(), commit=True)
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    folder.unlink()

    lens.command("record.stop", {})

    [row] = requested(lens.history())
    assert row["id"] == "selection-1"
    assert row["image"] is not None
    lens.command("image.get", {"sha256": row["image"]["sha256"]})
    assert lens.sent[-1][1] == [png()]
    assert _disk(tmp_path) == {}


def test_saving_or_renaming_the_notebook_after_a_stop_moves_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    notebook = FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))
    lens = BrowserLens()
    _worked(notebook, lens)
    lens.command("record.stop", {})
    disk = _disk(tmp_path)

    notebook.context.globals["__file__"] = str(tmp_path / "revenue.py")
    [row] = requested(lens.history())
    lens.resolve(lens.requests["selection-2"], summary="Done.")

    assert row["image"] is not None
    assert (path := row["image"]["path"]) is not None
    assert pathlib.Path(path).read_bytes() == png()
    assert _disk(tmp_path) == disk


def test_a_stopped_record_stays_stopped_until_the_kernel_restarts(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _worked(notebook, lens)
    lens.command("record.stop", {})
    shown = _shown(lens)
    lens.command("record.stop", {})
    assert _shown(lens) == shown

    _settings(tmp_path, 'record = "notebook"\ndom_selector = "#report"')
    disk = _disk(tmp_path)
    assert mount() is lens
    assert lens.dom_selector == "#report"
    lens.close()
    # The Lens after it belongs to the same kernel.
    again = BrowserLens()
    again.resolve(again.open_request("Explain the dip"), summary="Done.")

    assert again.synced_record() == {"keeps": "session"}
    assert _disk(tmp_path) == disk


def test_a_session_setting_stops_a_mounted_lens_from_writing(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _worked(notebook, lens)
    shown = _shown(lens)
    _settings(tmp_path, 'record = "session"')
    disk = _disk(tmp_path)

    mount()

    assert lens.synced_record() == {"keeps": "session"}
    assert _shown(lens) == shown
    lens.resolve(lens.requests["selection-2"], summary="Done.")
    assert _disk(tmp_path) == disk


def test_a_write_under_way_ends_before_the_record_stops(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    from marimo_lens._adapters.files.journal import FileJournal

    lens = BrowserLens()
    _worked(notebook, lens)
    lens.resolve(lens.requests["selection-2"], summary="Done.")
    writing, finish = threading.Event(), threading.Event()
    accept = FileJournal.accept

    def slow(journal: FileJournal, lines: Any, **keywords: Any) -> Any:
        writing.set()
        assert finish.wait(10)
        return accept(journal, lines, **keywords)

    monkeypatch.setattr(FileJournal, "accept", slow)
    # An edit settles on the thread that follows the notebook.
    writer = threading.Thread(target=notebook.set, args=("cell-net", "net = 5"))
    writer.start()
    assert writing.wait(10)
    stopper = threading.Thread(target=lens.command, args=("record.stop", {}))
    stopper.start()
    stopper.join(0.2)
    assert stopper.is_alive()
    finish.set()
    writer.join(10)
    stopper.join(10)
    disk = _disk(tmp_path)

    notebook.set("cell-net", "net = 6")

    changed = [
        [change["cellId"] for change in row["changes"]]
        for row in lens.history()
        if row["channel"] == "edit"
    ]
    assert changed == [["cell-net"]] * 3
    assert _disk(tmp_path) == disk


def test_remount_applies_a_session_setting_before_any_more_writes(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    first = mount()
    first.resolve(first.open_request("Previous question"), summary="Answered.")
    first.close()
    _settings(tmp_path, 'record = "session"')
    disk = _disk(tmp_path)

    second = mount()
    second.resolve(second.open_request("Private question"), summary="Private reply.")

    assert _disk(tmp_path) == disk
    assert second.record is None
    assert [row["summary"] for row in requested(second.history())] == [
        "Answered.",
        "Private reply.",
    ]
