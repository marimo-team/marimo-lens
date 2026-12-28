from __future__ import annotations

import pathlib
import sys
from typing import Any

import pytest
from marimo_lens import Author, files
from marimo_lens.__main__ import main
from marimo_lens.files import ChatRequest, Selection
from marimo_lens.types import RecordedRequest

from tests.support.browser import BrowserLens
from tests.support.factories import requested, selection
from tests.support.files import SALES, kernel_cells, start_kernel

FILTERED = SALES.replace("sales[sales.amount > 0]", "sales[sales.amount > 100]")
INSERTED = FILTERED.replace(
    "@app.cell\ndef net(sales):",
    "@app.cell\ndef threshold():\n    limit = 100\n    return (limit,)\n\n\n"
    "@app.cell\ndef net(sales):",
)


def _write(folder: pathlib.Path, name: str, source: str) -> pathlib.Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(source)
    return path


def _changes(row: RecordedRequest) -> list[tuple[str | None, str]]:
    return [(change["name"], change["status"]) for change in row["changes"]]


@pytest.mark.parametrize("channel", ["selection", "chat"])
def test_a_recorded_request_reads_as_one_resolved_through_a_live_lens(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, channel: str
) -> None:
    notebook = _write(tmp_path / "live", "sales.py", SALES)
    kernel = start_kernel(monkeypatch, notebook)
    net_id = kernel_cells(notebook)["net"][0]
    lens = BrowserLens()
    pointed = {
        **selection(selection_id="r1", note="Drop small sales", output_cell_id=net_id),
        # The widget describes a plain output by its cell's name.
        "description": {"label": "net"},
    }
    if channel == "selection":
        lens.put(pointed)
        request = lens.requests["r1"]
        recorded_request: Selection | ChatRequest = Selection(
            cell="net",
            note="Drop small sales",
            at=(0.25, 0.75),
            dom_hint=pointed["domHint"],
            id="r1",
        )
    else:
        request = lens.open_request(
            "Drop small sales", cells=[net_id], requester="Barbara"
        )
        recorded_request = ChatRequest(
            "Drop small sales", cells=("net",), id=request.id, requester="Barbara"
        )
    kernel.set(net_id, "net = sales[sales.amount > 100]")
    lens.resolve(request, summary="Raised the cut.")
    notebook.write_text(FILTERED)
    live = requested(files.read(notebook).history())
    from_files = tmp_path / "files" / "record.jsonl"

    request_id = files.resolve(
        _write(tmp_path / "files", "before.py", SALES),
        _write(tmp_path / "files", "after.py", FILTERED),
        recorded_request,
        summary="Raised the cut.",
        resolved_at=live[0]["resolvedAt"],
        opened_at=live[0]["openedAt"],
        record=from_files,
    )
    recorded = requested(files.read(notebook, record=from_files).history())

    assert request_id == request.id
    assert (live[0]["state"], live[0]["readAt"]) == ("replied", None)
    assert (live[0]["channel"], _changes(live[0])) == (channel, [("net", "present")])
    # Each independent resolution has its own opening.
    assert recorded[0]["opening"] != live[0]["opening"]
    expected = live[0].copy()
    expected["opening"] = recorded[0]["opening"]
    if expected["part"] is not None:
        assert expected["part"]["document"] == "/"
        expected["part"] = {**expected["part"], "document": None}
    assert recorded == [expected]


@pytest.mark.parametrize("cache_prefix", [False, True], ids=["beside", "cache-prefix"])
def test_a_recorded_request_reads_back_from_the_record_beside_the_notebook(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, cache_prefix: bool
) -> None:
    if cache_prefix:
        monkeypatch.setattr(sys, "pycache_prefix", str(tmp_path / "cache"))
    notebook = _write(tmp_path / "work", "sales.py", FILTERED)

    files.resolve(
        _write(tmp_path / "states", "before.py", SALES),
        notebook,
        ChatRequest("Drop small sales", cells=("net",), id="c1"),
        summary="Raised the cut.",
        resolved_at="2026-09-02T10:12:00Z",
    )
    start_kernel(monkeypatch, notebook)
    lens = BrowserLens()

    assert [row["id"] for row in files.read(notebook).history()] == ["c1"]
    assert [row["id"] for row in lens.history()] == ["c1"]
    [reply] = lens.synced_requests()
    assert (reply["id"], reply["channel"], reply["state"]) == ("c1", "chat", "replied")
    lens.command("request.read", {"opening": reply["opening"]})
    [read] = requested(files.read(notebook).history())
    assert (read["state"], read["readAt"]) == (
        "read",
        lens.synced_requests()[0]["readAt"],
    )
    assert (notebook.parent / "__marimo__").exists() is not cache_prefix
    lens.close()


def test_the_brief_and_cli_history_name_who_made_each_request(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _write(tmp_path, "sales.py", FILTERED)
    record = tmp_path / "record.jsonl"
    files.resolve(
        _write(tmp_path / "states", "before.py", SALES),
        _write(tmp_path / "states", "after.py", FILTERED),
        ChatRequest("Drop small sales", cells=("net",), id="c1", requester="Barbara"),
        summary="Raised the cut.",
        resolved_at="2026-09-02T10:12:00Z",
        record=record,
    )

    brief = files.read(notebook, Selection(cell="net"), record=record).brief()
    assert (
        main(
            [
                "context",
                str(notebook),
                "--cell",
                "net",
                "--record",
                str(record),
                "--format",
                "history",
            ]
        )
        == 0
    )
    history = capsys.readouterr().out

    assert (
        "- c1 (chat, 2026-09-02 10:12, by Barbara, resolved by Agent, standing unset) "
        '"Drop small sales"'
    ) in brief
    assert history.startswith(
        "## c1 (chat, 2026-09-02 10:12)\n"
        "Asked by: Barbara. Resolved by: Agent.\n"
        "Standing: unset.\n"
    )


@pytest.mark.parametrize(
    ("requester", "error", "message"),
    [
        ("  ", ValueError, "name must hold 1 to 64 characters"),
        ("a" * 65, ValueError, "name must hold 1 to 64 characters"),
        (7, TypeError, "requester must be a person's name"),
        (Author("Claude"), ValueError, "A requester is the person who asked"),
    ],
)
def test_a_requester_names_a_person(
    tmp_path: pathlib.Path, requester: Any, error: type[Exception], message: str
) -> None:
    notebook = _write(tmp_path, "sales.py", SALES)

    with pytest.raises(error, match=message):
        files.read(notebook, ChatRequest("Why?", cells=("net",), requester=requester))


@pytest.mark.parametrize(
    ("author", "recorded"),
    [
        pytest.param(
            {},
            {"kind": "agent", "source": "name", "id": "agent", "name": "Agent"},
            id="default",
        ),
        pytest.param(
            {"author": None},
            {"kind": "agent", "source": "name", "id": "agent", "name": "Agent"},
            id="none",
        ),
        pytest.param(
            {"author": "Codex"},
            {"kind": "agent", "source": "name", "id": "codex", "name": "Codex"},
            id="agent-name",
        ),
        pytest.param(
            {"author": Author("Codex", color="cyan")},
            {"kind": "agent", "source": "name", "id": "codex", "name": "Codex"},
            id="agent",
        ),
        pytest.param(
            {"author": Author("Arianna", kind="person")},
            {"kind": "person", "source": "name", "id": "arianna", "name": "Arianna"},
            id="person",
        ),
    ],
)
def test_a_request_resolved_on_files_names_its_author_as_a_live_resolve_does(
    tmp_path: pathlib.Path, author: dict[str, Any], recorded: object
) -> None:
    record = tmp_path / "record.jsonl"
    files.resolve(
        _write(tmp_path / "states", "before.py", SALES),
        _write(tmp_path / "states", "after.py", FILTERED),
        ChatRequest("Drop small sales", cells=("net",), id="c1", requester="Barbara"),
        resolved_at="2026-09-02T10:12:00Z",
        record=record,
        summary="Raised the cut.",
        **author,
    )

    [row] = requested(
        files.read(_write(tmp_path, "sales.py", FILTERED), record=record).history()
    )
    assert row["resolvedBy"] == recorded


def test_an_added_cell_is_new_and_an_edited_cell_keeps_its_id(
    tmp_path: pathlib.Path,
) -> None:
    after = _write(tmp_path, "after.py", INSERTED)
    record = tmp_path / "record.jsonl"

    files.resolve(
        _write(tmp_path, "before.py", SALES),
        after,
        Selection(cell="net", note="Drop small sales"),
        summary="Moved the cut into its own cell.",
        resolved_at="2026-09-02T10:12:00Z",
        record=record,
    )

    [row] = requested(files.read(after, record=record).history())
    assert sorted(_changes(row)) == [("net", "present"), ("threshold", "present")]
    assert row["label"] == "S1"
    assert row["resolvedAt"] == "2026-09-02T10:12:00Z"


def test_a_later_request_that_restores_the_code_removes_a_change(
    tmp_path: pathlib.Path,
) -> None:
    original = _write(tmp_path, "original.py", SALES)
    filtered = _write(tmp_path, "filtered.py", FILTERED)
    record = tmp_path / "record.jsonl"

    files.resolve(
        original,
        filtered,
        Selection(cell="net", note="Drop small sales", id="r1"),
        resolved_at="2026-09-02T10:12:00Z",
        record=record,
        summary="Done.",
    )
    files.resolve(
        filtered,
        original,
        Selection(cell="revenue_chart", note="Show every sale again", id="r2"),
        resolved_at="2026-09-03T09:00:00Z",
        record=record,
        summary="Done.",
    )

    first, second = requested(files.read(original, record=record).history())
    assert [first["label"], second["label"]] == ["S1", "S2"]
    assert first["changes"][0]["status"] == "removed"
    assert first["changes"][0]["changedBy"] == "r2"
    assert _changes(second) == [("net", "present")]


def _cells(**cells: str) -> str:
    """A marimo notebook file with one cell of `code` per `name`."""

    body = "".join(
        f"@app.cell\ndef {name}():\n    {code}\n    return\n\n\n"
        for name, code in cells.items()
    )
    return f"import marimo\n\napp = marimo.App()\n\n\n{body}"


def _edited(
    tmp_path: pathlib.Path, before: str, after: str, edited: str, *, cell: str
) -> dict[str | None, tuple[str, str | None]]:
    """Record one chat request on `cell` from `before` to `after`, then read `edited`."""

    record = tmp_path / "record.jsonl"
    files.resolve(
        _write(tmp_path, "before.py", before),
        _write(tmp_path, "after.py", after),
        ChatRequest("Change it", cells=(cell,), id="r1"),
        resolved_at="2026-09-02T10:12:00Z",
        record=record,
        summary="Done.",
    )
    [row] = files.read(_write(tmp_path, "edited.py", edited), record=record).history()
    return {
        change["name"]: (change["status"], change["changedBy"])
        for change in row["changes"]
    }


UNFILTERED = 'counts.select(date=pl.col("date"), value=pl.col("value")).sort("date")'
YEAR_FILTER = 'counts.filter(pl.col("year") >= 2012).select(date=pl.col("date"), value=pl.col("value")).sort("date")'


@pytest.mark.parametrize(
    ("edited", "status"),
    [
        pytest.param(
            YEAR_FILTER.replace(">= 2012", "< 2012"),
            ("rewritten", "unrecorded"),
            id="inverts-the-added-comparison",
        ),
        pytest.param(
            YEAR_FILTER.replace(">= 2012", ">= 2000"),
            ("unknown", "unrecorded"),
            id="moves-the-added-threshold",
        ),
        pytest.param(
            YEAR_FILTER.replace(
                'pl.col("year") >= 2012',
                'pl.col("year") >= 2012, pl.col("value").is_not_null()',
            ),
            ("unknown", "unrecorded"),
            id="adds-a-second-condition",
        ),
    ],
)
def test_an_edit_to_an_added_filter_reads_by_the_comparison_it_keeps(
    tmp_path: pathlib.Path, edited: str, status: tuple[str, str | None]
) -> None:
    def notebook(values: str) -> str:
        return _cells(setup="import polars as pl", values=f"year_values = {values}")

    changes = _edited(
        tmp_path,
        notebook(UNFILTERED),
        notebook(YEAR_FILTER),
        notebook(edited),
        cell="values",
    )

    assert changes["values"] == status


def test_an_edit_that_stops_reading_the_name_an_added_cell_wired_in_is_unknown(
    tmp_path: pathlib.Path,
) -> None:
    before = _cells(height="height = 400")
    after = _cells(
        height="height = 400",
        margin="margin = 10",
        values="size = (960 - 2 * margin, height - 2 * margin)",
    )
    edited = _cells(
        height="height = 400",
        margin="margin = 10",
        values="size = (960 - 2 * 10, height - 2 * 10)",
    )

    changes = _edited(tmp_path, before, after, edited, cell="height")

    assert changes == {
        "margin": ("present", None),
        "values": ("unknown", "unrecorded"),
    }


def test_a_cell_rewritten_in_full_is_found_by_its_name(tmp_path: pathlib.Path) -> None:
    def notebook(text: str) -> str:
        return _cells(intro_text=f'mo.md("{text}")', total="total = 1")

    edited = _write(tmp_path, "edited.py", notebook("Sources of every sector."))
    record = tmp_path / "record.jsonl"
    files.resolve(
        _write(tmp_path, "before.py", notebook("Annual emissions of each sector.")),
        _write(tmp_path, "after.py", notebook("Emissions per capita of each sector.")),
        ChatRequest("Show per capita", cells=("intro_text",), id="r1"),
        resolved_at="2026-09-02T10:12:00Z",
        record=record,
        summary="Done.",
    )

    [row] = files.read(edited, record=record).history()
    [change] = row["changes"]
    assert (change["name"], change["status"], change["changedBy"]) == (
        "intro_text",
        "rewritten",
        "unrecorded",
    )
    assert change["cellId"] == kernel_cells(edited)["intro_text"][0]


@pytest.mark.parametrize(
    ("times", "message"),
    [
        ({"resolved_at": "yesterday"}, "resolved_at must be an ISO 8601 time"),
        (
            {
                "resolved_at": "2026-09-02T10:00:00Z",
                "opened_at": "2026-09-02T11:00:00Z",
            },
            "comes after resolved_at",
        ),
    ],
)
def test_request_times_must_be_ordered_iso_times(
    tmp_path: pathlib.Path, times: dict[str, Any], message: str
) -> None:
    before = _write(tmp_path, "before.py", SALES)
    record = tmp_path / "record.jsonl"

    with pytest.raises(ValueError, match=message):
        files.resolve(
            before,
            before,
            Selection(cell="net"),
            record=record,
            **times,
            summary="Done.",
        )
    assert not record.exists()


def test_a_request_is_recorded_once_per_resolution(tmp_path: pathlib.Path) -> None:
    notebook = _write(tmp_path, "sales.py", SALES)
    record = tmp_path / "record.jsonl"
    request = ChatRequest("Is the cut right?", cells=("net",), id="c1")
    files.resolve(
        notebook,
        notebook,
        request,
        record=record,
        resolved_at="2026-09-02T10:12:00Z",
        summary="Done.",
    )

    with pytest.raises(ValueError, match="already holds request 'c1'"):
        files.resolve(
            notebook,
            notebook,
            request,
            record=record,
            resolved_at="2026-09-02T10:12:00+00:00",
            summary="Done.",
        )
    files.resolve(
        notebook,
        notebook,
        request,
        record=record,
        resolved_at="2026-09-03T10:12:00Z",
        summary="Done.",
    )
    rows = files.read(notebook, record=record).history()
    assert [row["id"] for row in rows] == ["c1", "c1"]


def test_a_record_lens_cannot_write_fails_the_request(tmp_path: pathlib.Path) -> None:
    before = _write(tmp_path, "before.py", SALES)
    # A directory stands where the record file belongs.
    unwritable = tmp_path / "record.jsonl"
    unwritable.mkdir()

    with pytest.raises(OSError, match="could not write the record"):
        files.resolve(
            before,
            before,
            ChatRequest("Why?"),
            resolved_at="2026-09-02T10:12:00Z",
            record=unwritable,
            summary="Done.",
        )
