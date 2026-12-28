"""The related requests the requests sheet reads for an open selection through `related.get`."""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest

from tests.support.browser import BrowserLens
from tests.support.factories import selection
from tests.support.kernel import FakeNotebook


def _related(lens: BrowserLens, selection_id: str) -> dict[str, Any]:
    response = lens.command("related.get", {"selectionId": selection_id})
    return response["payload"]["related"]


def _on_part(
    selection_id: str,
    *,
    output: str,
    cell: str = "cell-chart",
    note: str = "",
) -> dict[str, Any]:
    value = selection(
        selection_id=selection_id,
        label=f"S{selection_id[1:]}",
        note=note or f"Note {selection_id}",
        output_cell_id=cell,
    )
    value["output"] = output
    return value


def _resolve(lens: BrowserLens, *values: dict[str, Any]) -> None:
    for value in values:
        lens.put(value)
        lens.resolve(lens.requests[value["id"]], summary="Done.")


def test_related_lists_requests_on_this_part_and_its_producing_cell_newest_first(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(
        lens,
        _on_part("s1", output="revenue", note="Drop refunds"),
        _on_part("s2", output="cost"),
        _on_part("s3", output="revenue", cell="cell-net"),
    )
    lens.resolve(
        lens.open_request("Explain the dip", cells=["cell-chart"], requester="Ana"),
        summary="Done.",
    )
    lens.put(_on_part("s4", output="revenue"))

    related = _related(lens, "s4")

    assert [(row["note"], row["asker"]) for row in related["requests"]] == [
        ("Explain the dip", "Ana"),
        ("Drop refunds", "Analyst"),
    ]
    assert related["requests"][1]["label"] == "S1"
    assert related["history"] == "complete"
    assert related["omitted"] == 0


def test_related_shows_the_latest_matching_reply_for_a_reopened_request(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, _on_part("s1", output="revenue"))
    [first] = lens.synced_requests()
    lens.command(
        "selection.reopen",
        {
            "selectionId": "s1",
            "opening": first["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": lens.revision,
        },
    )
    lens.resolve(lens.requests["s1"], summary="Checked again.")
    lens.put(_on_part("s2", output="revenue"))

    [related] = _related(lens, "s2")["requests"]
    assert related["label"] == "S1"
    [reply] = lens.synced_requests()
    assert related["resolvedAt"] == reply["resolvedAt"]


def test_related_carries_no_cells_actors_or_standing_and_bounds_the_note(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, _on_part("s1", output="revenue", note="refunds " * 80))
    lens.state_standing("s1", "confirmed")
    lens.put(_on_part("s2", output="revenue"))

    related = _related(lens, "s2")

    (row,) = related["requests"]
    assert set(row) == {"id", "label", "note", "asker", "resolvedAt"}
    assert len(row["note"]) == 500
    assert row["note"].endswith("...")
    sent = json.dumps(related)
    assert "cell-chart" not in sent
    assert "confirmed" not in sent


def test_related_says_when_lens_read_only_the_newest_part_of_the_record(
    notebook: FakeNotebook, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    from marimo_lens._adapters.files import record_file

    lens = BrowserLens()
    _resolve(
        lens,
        *(_on_part(f"s{index}", output="revenue") for index in range(1, 4)),
    )
    # A record file replaced on disk is read afresh, from its newest bytes.
    path = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    copy = path.with_suffix(".copy")
    copy.write_bytes(path.read_bytes())
    copy.replace(path)
    monkeypatch.setattr(record_file, "MAX_READ_BYTES", 700)
    lens.put(_on_part("s9", output="revenue"))

    assert _related(lens, "s9")["history"] == "partial"


def test_related_lists_sixteen_requests_and_counts_the_rest(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(
        lens,
        *(_on_part(f"s{index}", output="revenue") for index in range(1, 19)),
    )
    lens.put(_on_part("s99", output="revenue"))

    related = _related(lens, "s99")

    assert len(related["requests"]) == 16
    assert related["requests"][0]["label"] == "S18"
    assert related["omitted"] == 2


def test_related_refuses_a_closed_selection_and_an_agent_mark(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    mark = lens.mark("cell-net", "Net filters refunds.")
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    assert lens.refused("related.get", {"selectionId": "selection-1"}) == (
        "selection_not_found"
    )
    assert lens.refused("related.get", {"selectionId": mark.id}) == (
        "selection_not_found"
    )
