"""The record Lens 0.2.6 wrote reads as history, and its file stays as it was."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

import marimo_lens

from tests.support.browser import BrowserLens
from tests.support.factories import png, requested
from tests.support.kernel import FakeNotebook
from tests.support.record_1 import AFTER, BEFORE, address, old_line


def _record(notebook: pathlib.Path, *lines: dict[str, Any]) -> pathlib.Path:
    path = notebook.parent / "__marimo__" / "lens" / f"{notebook.name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines),
        newline="\n",
    )
    return path


def test_history_reads_a_0_2_6_line_and_follows_its_code(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    path = _record(tmp_path / "sales.py", old_line())
    written = path.read_bytes()
    lens = BrowserLens()

    [row] = requested(lens.history())

    assert (row["id"], row["label"], row["note"], row["summary"]) == (
        "selection-old",
        "S4",
        "Keep the refunds out",
        "Kept amounts above zero.",
    )
    assert (row["openedAt"], row["resolvedAt"]) == (
        "2026-11-02T10:00:00+00:00",
        "2026-11-02T10:05:00+00:00",
    )
    assert row["cellIds"] == ["cell-chart"]
    assert row["concurrent"] == ["chat-other"]
    [change] = row["changes"]
    assert (change["cellId"], change["status"]) == ("cell-net", "present")
    assert (row["author"], row["resolvedBy"], row["state"]) == (None, None, "replied")
    assert lens.check() == []

    notebook.set("cell-net", "net = sales")
    [row] = requested(lens.history())
    assert row["changes"][0]["status"] == "rewritten"
    assert path.read_bytes() == written


def test_each_resolution_keeps_its_ids_between_reads(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    again = old_line(
        openedAt="2026-11-03T10:00:00+00:00", resolvedAt="2026-11-03T10:05:00+00:00"
    )
    # A merge of two branches can hold a line twice.
    _record(tmp_path / "sales.py", old_line(), again, old_line())
    lens = BrowserLens()
    openings = {row["opening"] for row in requested(lens.history())}
    assert len(openings) == len(requested(lens.history())) == 2

    [reply] = lens.synced_requests()
    lens.command("request.read", {"opening": reply["opening"]})
    lens.close()

    states = {
        row["opening"]: row["state"] for row in requested(marimo_lens.mount().history())
    }
    assert states.keys() == openings
    assert states[reply["opening"]] == "read"


def test_a_line_whose_code_does_not_match_its_hash_stays_unreadable(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    codes = [{"hash": address(BEFORE), "text": AFTER, "defs": []}]
    _record(tmp_path / "sales.py", old_line(codes=codes))
    lens = BrowserLens()

    assert lens.history() == []
    assert [found["code"] for found in lens.check()] == ["LR001"]


def test_an_old_line_and_its_image_move_with_the_notebook(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    data = png()
    digest = hashlib.sha256(data).hexdigest()
    line = old_line()
    line["trace"]["image"] = {
        "sha256": digest,
        "width": 2,
        "height": 1,
        "capturedAt": "2026-11-02T10:01:00+00:00",
        "outdated": False,
    }
    path = _record(tmp_path / "sales.py", line)
    (path.parent / "images").mkdir()
    (path.parent / "images" / f"{digest}.png").write_bytes(data)
    written = path.read_bytes()
    lens = BrowserLens()
    [row] = requested(lens.history())
    assert row["image"] is not None

    (tmp_path / "moved").mkdir()
    notebook.context.globals["__file__"] = str(tmp_path / "moved" / "renamed.py")
    [row] = requested(lens.history())

    moved = tmp_path / "moved" / "__marimo__" / "lens"
    assert (moved / "renamed.py.jsonl").read_bytes() == written
    assert row["image"] is not None
    assert row["image"]["path"] == str(moved / "images" / f"{digest}.png")
