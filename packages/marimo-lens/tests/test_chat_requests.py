from __future__ import annotations

import pathlib
from collections.abc import Sequence
from typing import Any, cast

import pytest
from marimo_lens import Author, LensError
from marimo_lens._adapters.marimo_kernel.reads import KernelReads
from marimo_lens._core.notebook.snapshot import RuntimeSnapshot

from tests.support.browser import BrowserLens
from tests.support.factories import record_codes, record_lines, requested, selection
from tests.support.kernel import CodeModeCell, FakeNotebook


def test_a_chat_request_opens_in_one_call_and_resolves_in_another(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()

    opened = lens.open_request(
        "Drop refunds from the revenue chart", cells=["cell-chart"]
    )
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests[opened.id], summary="Filtered refunds in cell-net.")

    assert opened.id.startswith("chat-")
    assert lens.revision == 0
    [line] = record_lines(tmp_path / "sales.py")
    assert line["request"] == opened.id
    assert line["channel"] == "chat"
    assert line["label"] is None
    assert line["note"] == "Drop refunds from the revenue chart"
    assert [cell["cellId"] for cell in line["trace"]["cells"]] == ["cell-chart"]
    assert line["trace"]["target"] is None
    assert [change["cellId"] for change in line["changes"]] == ["cell-net"]
    [row] = lens.history()
    assert row["channel"] == "chat"
    assert row["cellIds"] == ["cell-chart"]
    assert row["changes"][0]["status"] == "present"


def test_open_chat_requests_appear_beside_selections(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Central looks off", output_cell_id="cell-chart"))
    opened = lens.open_request("Explain the dip", cells=["cell-net"], requester="Ana")

    selected, chat = lens.requests

    assert selected.id == "selection-1"
    assert chat == opened
    assert chat.channel == "chat"
    assert chat.label is None
    assert chat.note == "Explain the dip"
    assert chat.author == Author("Ana", kind="person")
    assert chat.cells == ("cell-net",)
    assert chat.etags == {"cell-net": notebook.etag("cell-net")}
    assert chat.opened_at
    assert chat.mark is None


def test_open_request_takes_code_mode_cells(notebook: FakeNotebook) -> None:
    lens = BrowserLens()

    opened = lens.open_request(
        "Explain the dip", cells=[CodeModeCell("cell-net"), "cell-chart"]
    )

    assert opened.cells == ("cell-net", "cell-chart")


def test_open_request_refuses_a_request_as_a_cell(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    earlier = lens.open_request("Explain the dip")

    with pytest.raises(TypeError, match=r"names its cells in \.cells"):
        lens.open_request("Follow up", cells=[earlier])


def test_a_batch_resolves_both_channels_and_names_their_overlap(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()
    lens.put(
        selection(note="Central looks off", output_cell_id="cell-chart"), commit=True
    )
    chat = lens.open_request("Also round the totals")

    lens.resolve(lens.requests["S1"], chat, summary="Checked both.")

    assert lens.revision == 2
    lines = record_lines(tmp_path / "sales.py")
    assert [(line["request"], line["concurrent"]) for line in lines] == [
        ("selection-1", [chat.id]),
        (chat.id, ["selection-1"]),
    ]
    assert lens.requests == ()


def test_a_chat_request_read_before_a_selection_change_still_resolves(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    chat = lens.open_request("Explain the dip")
    lens.put(selection(output_cell_id="cell-chart"))

    lens.resolve(chat, summary="Done.")

    assert [request.label for request in lens.requests] == ["S1"]


def test_a_stale_selection_keeps_its_whole_batch_open(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    chat = lens.open_request("Explain the dip")
    lens.put(selection(output_cell_id="cell-chart"))
    stale = lens.requests["S1"]
    lens.put(selection(output_cell_id="cell-chart", note="Check the other bar"))

    with pytest.raises(LensError) as error:
        lens.resolve(chat, stale, summary="Done.")

    assert error.value.code == "revision_conflict"
    assert [request.id for request in lens.requests] == [chat.id, "selection-1"]


def test_a_chat_request_open_when_lens_closes_leaves_no_record(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()
    lens.open_request("Explain the dip")

    lens.close()

    assert record_lines(tmp_path / "sales.py") == []


@pytest.mark.parametrize(
    ("note", "cells", "error_type", "message"),
    [
        (" ", None, ValueError, "quote the analyst's request"),
        ("x" * 4_001, None, ValueError, "at most 4,000 UTF-16 code units"),
        (3, None, TypeError, "note must be a string"),
        ("Explain", "cell-chart", TypeError, "sequence of cell IDs or cells"),
        ("Explain", ["cell-chart", "cell-chart"], ValueError, "duplicates"),
        ("Explain", [f"cell-{index}" for index in range(17)], ValueError, "16"),
    ],
)
def test_open_request_validates_its_arguments(
    notebook: FakeNotebook,
    note: object,
    cells: object,
    error_type: type[Exception],
    message: str,
) -> None:
    lens = BrowserLens()

    with pytest.raises(error_type, match=message):
        lens.open_request(cast(Any, note), cast(Any, () if cells is None else cells))


def test_the_chat_request_limit_holds_while_another_call_opens_one(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    for index in range(15):
        lens.open_request(f"Request {index}")
    read = KernelReads.notebook
    pending = [lens]

    # Another call opens a request while this one reads the notebook.
    def read_while_another_opens(
        self: KernelReads, cell_ids: Sequence[str] = ()
    ) -> RuntimeSnapshot:
        snapshot = read(self, cell_ids)
        if pending:
            pending.pop().open_request("Opened meanwhile")
        return snapshot

    monkeypatch.setattr(KernelReads, "notebook", read_while_another_opens)

    with pytest.raises(LensError) as error:
        lens.open_request("One too many")

    assert error.value.code == "request_limit_reached"
    rows = lens.synced_requests()
    assert len(rows) == 16
    assert rows[-1]["note"] == "Opened meanwhile"
    assert len(lens.requests) == 16


def test_named_cells_are_checked_in_a_notebook_past_the_cell_bound(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    filename = tmp_path / "large.py"
    FakeNotebook(
        monkeypatch,
        filename,
        {f"cell-{index}": f"x{index} = {index}" for index in range(1_001)},
    )
    lens = BrowserLens()

    with pytest.raises(LensError) as error:
        lens.open_request("Explain", cells=["cell-gone"])
    assert error.value.code == "cell_not_found"
    assert lens.requests == ()
    lens.resolve(lens.open_request("Explain", cells=["cell-1000"]), summary="Done.")

    [line] = record_lines(filename)
    [traced] = line["trace"]["cells"]
    assert traced["cellId"] == "cell-1000"
    assert traced["code"] is not None


def test_a_request_records_a_cell_whose_code_does_not_parse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    path = tmp_path / "sales.py"
    notebook = FakeNotebook(monkeypatch, path, {"cell-a": "x = 1", "cell-b": "x"})
    lens = BrowserLens()
    notebook.set("cell-a", "x = [")
    opened = lens.open_request("Repair the syntax", cells=["cell-b"])
    notebook.set("cell-a", "x = 2")
    lens.resolve(opened, summary="Done.")

    [line] = record_lines(path)
    codes = record_codes(path)

    assert [
        (change["cellId"], codes[change["before"]], codes[change["after"]])
        for change in line["changes"]
    ] == [("cell-a", "x = [", "x = 2")]
    assert line["baseline"]["status"] == "complete"


def test_the_lens_shows_open_chat_requests_oldest_first(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()

    first = lens.open_request("Why is Central low?", cells=["cell-net"])
    second = lens.open_request("Add a 2026 column")

    chats = lens.synced_requests()
    assert chats == [
        {
            "id": request.id,
            "opening": request.opening,
            "channel": "chat",
            "note": request.note,
            "openedAt": request.opened_at,
            "state": "open",
        }
        for request in (first, second)
    ]


def test_a_chat_request_stays_in_the_sheet_through_reply_and_read(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    opened = lens.open_request("Why is Central low?")

    lens.resolve(opened, summary="Answered.")

    [reply] = lens.synced_requests()
    assert (reply["id"], reply["opening"], reply["state"]) == (
        opened.id,
        opened.opening,
        "replied",
    )
    assert reply["summary"] == "Answered."
    assert "receipt" not in reply

    lens.command("request.read", {"opening": opened.opening})

    [read] = lens.synced_requests()
    [recorded] = requested(lens.history())
    assert recorded["state"] == "read"
    assert recorded["readAt"]
    assert read == {**reply, "state": "read", "readAt": recorded["readAt"]}


def test_a_lens_mounted_after_another_closed_shows_chat_requests_already_open(
    notebook: FakeNotebook,
) -> None:
    first = BrowserLens()
    opened = first.open_request("Why is Central low?")
    first.close()

    later = BrowserLens()

    assert [chat["id"] for chat in later.synced_requests()] == [opened.id]
    assert later.requests == (opened,)


def test_a_closed_lens_stops_following_chat_requests(notebook: FakeNotebook) -> None:
    closed = BrowserLens()
    closed.close()
    open_lens = BrowserLens()

    open_lens.open_request("Why is Central low?")

    assert closed.synced_requests() == []


def test_resolving_a_closed_chat_request_reports_it_missing(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    opened = lens.open_request("Make it blue", cells=["cell-chart"])
    lens.resolve(opened, summary="Done.")
    lens.put(selection(selection_id="selection-later", label="S1"))

    with pytest.raises(LensError) as error:
        lens.resolve(opened, summary="Done again.")

    assert error.value.code == "request_not_found"


def test_resolve_closes_a_request_named_twice_once(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()
    opened = lens.open_request("Make it blue")

    lens.resolve(opened, lens.requests[opened.id], summary="Done.")

    assert [line["request"] for line in record_lines(tmp_path / "sales.py")] == [
        opened.id
    ]


def test_a_requester_is_a_person_named_the_same_in_the_record(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()

    with pytest.raises(ValueError, match="1 to 64 characters"):
        lens.open_request("Explain the dip", requester="a" * 65)
    chat = lens.open_request("Explain the dip", requester="Ana\n  Maria")

    assert chat.author == Author("Ana Maria", kind="person")
    lens.resolve(chat, summary="Explained.")
    assert [row["author"] for row in requested(lens.history())] == [
        {"kind": "person", "source": "name", "id": "ana maria", "name": "Ana Maria"}
    ]
    lens.close()
