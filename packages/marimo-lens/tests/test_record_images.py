from __future__ import annotations

import copy
import hashlib
import pathlib
from typing import Any

import pytest
from marimo_lens._adapters.files import record_file as files

from tests.support.browser import BrowserLens
from tests.support.factories import png, record_lines, requested, selection
from tests.support.kernel import SALES, FakeNotebook


def _put_with_image(lens: BrowserLens, data: bytes, **values: Any) -> dict[str, Any]:
    response = lens.put(selection(output_cell_id="cell-chart", **values), image=data)
    return response["payload"]["selection"]


def _lens_folder(tmp_path: pathlib.Path) -> pathlib.Path:
    return tmp_path / "__marimo__" / "lens"


def test_resolve_stores_the_image_beside_the_record_and_links_it(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    data = png()
    _put_with_image(lens, data)

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    sha256 = hashlib.sha256(data).hexdigest()
    stored = _lens_folder(tmp_path) / "images" / f"{sha256}.png"
    assert stored.read_bytes() == data
    [line] = record_lines(tmp_path / "sales.py")
    assert line["trace"]["image"] == {
        "sha256": sha256,
        "width": 2,
        "height": 2,
        "capturedAt": "2026-07-14T11:58:00Z",
        "outdated": False,
    }
    [row] = requested(lens.history())
    assert row["image"] is not None
    assert row["image"]["path"] == str(stored)
    [entry] = lens.synced_requests()
    assert entry["image"] == line["trace"]["image"]
    response = lens.command("image.get", {"sha256": entry["image"]["sha256"]})
    assert response["payload"] == {"sha256": sha256}
    assert lens.sent[-1][1] == [data]


def test_a_moved_selection_records_its_image_as_outdated(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    data = png()
    moved = copy.deepcopy(_put_with_image(lens, data))
    moved["anchor"]["x"] = 0.5
    moved["snapshot"]["status"] = "outdated"
    lens.command(
        "selection.put",
        {
            "selection": moved,
            "expectedRevision": lens.revision,
            "imageAction": "preserve",
            "commit": False,
        },
    )

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [row] = requested(lens.history())
    assert row["image"] is not None
    assert row["image"]["outdated"] is True


def test_an_image_is_written_before_the_line_that_names_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    data = png()
    _put_with_image(lens, data)
    append_lines = files._append_lines
    locked = True

    # While the record files are locked, the image lands and the line does not.
    def locked_files(path: pathlib.Path, lines: Any, **options: Any) -> None:
        if locked:
            raise OSError("record file locked by the backup tool")
        append_lines(path, lines, **options)

    monkeypatch.setattr(files, "_append_lines", locked_files)
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    folder = _lens_folder(tmp_path)
    assert [path.name for path in (folder / "images").iterdir()] == [
        f"{hashlib.sha256(data).hexdigest()}.png"
    ]
    assert record_lines(tmp_path / "sales.py") == []
    locked = False

    [row] = requested(lens.history())

    assert len(record_lines(tmp_path / "sales.py")) == 1
    assert row["image"] is not None
    assert row["image"]["path"] is not None


def test_a_record_line_outlives_its_missing_or_damaged_image(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    first, second = png(), png(width=3)
    _put_with_image(lens, first)
    _put_with_image(lens, second, selection_id="s2", label="S2")
    lens.resolve(lens.requests["selection-1"], lens.requests["s2"], summary="Done.")
    images = _lens_folder(tmp_path) / "images"
    (images / f"{hashlib.sha256(first).hexdigest()}.png").unlink()
    (images / f"{hashlib.sha256(second).hexdigest()}.png").write_bytes(b"not a png")

    rows = requested(lens.history())
    diagnostics = lens.check()

    assert [row["id"] for row in rows] == ["selection-1", "s2"]
    assert [row["image"]["path"] if row["image"] else "" for row in rows] == [
        None,
        None,
    ]
    assert [item["code"] for item in diagnostics] == ["LR004", "LR004"]


def test_browser_learns_when_a_recorded_image_is_gone(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()

    missing = lens.refused("image.get", {"sha256": "0" * 64})
    malformed = lens.refused("image.get", {"sha256": "../../secrets"})

    assert missing == "image_not_found"
    assert malformed == "invalid_request"


def test_an_unsaved_notebook_keeps_images_with_its_waiting_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeNotebook(monkeypatch, None, dict(SALES))
    lens = BrowserLens()
    data = png()
    _put_with_image(lens, data)
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    [entry] = lens.synced_requests()

    lens.command("image.get", {"sha256": entry["image"]["sha256"]})

    assert lens.sent[-1][1] == [data]
    [row] = requested(lens.history())
    assert row["image"] is not None
    assert row["image"]["path"] is None


def test_identical_images_share_one_file(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    data = png()
    _put_with_image(lens, data)
    _put_with_image(lens, data, selection_id="s2", label="S2")

    lens.resolve(lens.requests["selection-1"], lens.requests["s2"], summary="Done.")

    assert [path.name for path in (_lens_folder(tmp_path) / "images").iterdir()] == [
        f"{hashlib.sha256(data).hexdigest()}.png"
    ]


@pytest.mark.parametrize("record", ["notebook", "session"])
def test_an_open_selection_serves_its_image_by_digest(
    notebook: FakeNotebook, record: str
) -> None:
    lens = BrowserLens(record=record)
    data = png()
    lens.put(selection(output_cell_id="cell-chart"), image=data)

    response = lens.command("image.get", {"sha256": hashlib.sha256(data).hexdigest()})

    assert response["payload"] == {"sha256": hashlib.sha256(data).hexdigest()}
    assert lens.sent[-1][1] == [data]
