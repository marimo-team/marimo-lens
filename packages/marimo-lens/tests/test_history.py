from __future__ import annotations

import json
import pathlib
from datetime import datetime, timedelta
from functools import partial
from types import SimpleNamespace
from typing import Any

import pytest
from marimo_lens import LensError, evaluation, files
from marimo_lens._adapters.ids import random_ids
from marimo_lens._compose.headless import headless
from marimo_lens._core.identity import named_person
from marimo_lens._core.record import standing
from marimo_lens._core.record.lines import event_id

from tests.support.browser import BrowserLens
from tests.support.factories import requested, selection
from tests.support.files import kernel_cells
from tests.support.kernel import SALES, FakeNotebook

HEADLESS_SALES = (
    ("load", "sales = [120, 95, -30]", "load_sales"),
    ("net", "net = sum(sales)", "net_sales"),
)
PROTOCOL_FIXTURES = pathlib.Path(__file__).parents[2] / "protocol" / "tests"
REFUNDS = "net = sales[sales.kind != 'refund']"


def _resolve(lens: BrowserLens, selection_id: str, label: str, note: str) -> None:
    lens.put(
        selection(
            selection_id=selection_id,
            label=label,
            note=note,
            output_cell_id="cell-chart",
        )
    )
    lens.resolve(lens.requests[selection_id], summary="Done.")


def test_history_lists_both_channels_with_the_status_of_each_change(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Dropped refunds.")
    note = "Show refunds again " + "📉" * 250
    chat = lens.open_request(note, cells=["cell-net"])
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(chat, summary="Restored.")

    first, second = requested(lens.history())

    assert (first["id"], first["channel"], first["label"]) == ("s1", "selection", "S1")
    [removed] = first["changes"]
    assert (removed["cellId"], removed["status"], removed["changedBy"]) == (
        "cell-net",
        "removed",
        chat.id,
    )
    assert [
        (statement["code"], statement["change"], statement["now"])
        for statement in removed["statements"]
    ] == [
        ("net = sales[sales.kind != 'refund']", "added", "missing"),
        ("net = sales[sales.amount > 0]", "removed", "restored"),
    ]
    assert first["cellIds"] == ["cell-chart"]
    assert (second["id"], second["channel"], second["label"]) == (chat.id, "chat", None)
    [present] = second["changes"]
    assert (present["cellId"], present["status"]) == ("cell-net", "present")
    assert [
        (statement["code"], statement["change"], statement["now"])
        for statement in present["statements"]
    ] == [
        ("net = sales[sales.amount > 0]", "added", "present"),
        ("net = sales[sales.kind != 'refund']", "removed", "absent"),
    ]


def test_history_survives_a_kernel_restart_and_labels_continue(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Too high")
    _resolve(lens, "s2", "S2", "Too low")
    lens.close()
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))

    # Labels continue before any browser view has loaded.
    restarted = BrowserLens(displayed=False)
    restarted.put(selection(selection_id="s3", label="S1"))

    assert [item["label"] for item in restarted.synced_state()["selections"]] == ["S3"]
    assert [row["id"] for row in restarted.history()] == ["s1", "s2"]


def test_labels_continue_after_a_selection_another_kernel_resolved(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    notebook: FakeNotebook,
) -> None:
    first = BrowserLens()
    first.put(selection(selection_id="s1", output_cell_id="cell-chart"))
    # A second kernel serves the same notebook file.
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))
    second = BrowserLens()
    first.resolve(first.requests["s1"], summary="Done.")

    second.put(selection(selection_id="s2", output_cell_id="cell-chart"))

    [opened] = second.synced_state()["selections"]
    assert opened["label"] == "S2"


def test_history_reports_a_change_rewritten_after_it_was_last_read(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")

    before = lens.history()[0]["changes"][0]["status"]
    notebook.set("cell-net", "net = sales")
    request, edit = lens.history()
    after = request["changes"][0]

    assert before == "present"
    assert edit["channel"] == "edit"
    assert (after["status"], after["changedBy"]) == ("rewritten", edit["id"])


def test_the_sheet_orders_both_channels_by_when_the_person_asked() -> None:
    lens = headless(HEADLESS_SALES)
    selected = lens.select("net", "Central looks off")
    chat = lens.open_request("Why is Central low?", cells=["net"])
    lens.resolve(chat, summary="Two stores closed.")
    lens.resolve(selected, summary="Done.")

    first, second = lens.published["requests"]
    assert first["id"] == selected.id
    assert first["state"] == "replied"
    assert first["selection"]["target"]["cellIds"] == ["net"]
    assert second["id"] == chat.id
    assert second["state"] == "replied"
    assert second["receipt"] == {"cellId": "net"}
    assert first["openedAt"] < second["openedAt"]
    assert first["resolvedAt"] > second["resolvedAt"]


def test_each_channel_bounds_the_note_in_the_sheet() -> None:
    lens = headless(HEADLESS_SALES)
    note = "Too low " + "📉" * 400
    lens.resolve(lens.select("net", note), summary="Done.")
    chat = lens.open_request(note)

    selection_reply, opened = lens.published["requests"]
    lens.resolve(chat, summary="Checked.")
    _, chat_reply = lens.published["requests"]

    for row in (selection_reply, opened, chat_reply):
        assert row["note"] == "Too low " + "📉" * 244 + "..."


def test_a_reply_names_the_request_it_undid_and_the_earlier_request_asks(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Drop the refunds", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    original = lens.requests["S1"]
    lens.resolve(original, summary="Dropped refunds.")
    lens.state_standing(original.id, "confirmed")

    chat = lens.open_request("Put the refunds back", cells=["cell-net"])
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(chat, summary="Restored refunds.", undoes=["S1"])

    earlier, reply = lens.synced_requests()
    assert reply["undid"] == [
        {"request": original.id, "label": "S1", "author": "Analyst"}
    ]
    assert "question" not in reply
    assert earlier["state"] == "read"
    assert earlier["standing"]["value"] == "confirmed"
    assert earlier["code"]["lostBy"] == {
        "kind": "request",
        "request": chat.id,
        "at": reply["resolvedAt"],
        "author": "Analyst",
    }
    assert earlier["question"] == {"about": "undone"}


def test_refresh_marks_an_entry_partly_then_fully_undone(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-data", "sales = load(fresh=True)")
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")
    _resolve(lens, "s2", "S2", "Nothing to change")

    assert all("code" not in entry for entry in lens.synced_requests())
    notebook.set("cell-net", SALES["cell-net"])
    partial_loss, unchanged = sorted(lens.synced_requests(), key=lambda row: row["id"])
    assert partial_loss["code"]["lost"] == "partly"
    assert partial_loss["code"]["lostBy"]["kind"] == "edit"
    assert partial_loss["question"] == {"about": "undone"}
    assert "code" not in unchanged
    assert "question" not in unchanged

    notebook.set("cell-data", SALES["cell-data"])
    lost, unchanged = sorted(lens.synced_requests(), key=lambda row: row["id"])
    assert lost["code"]["lost"] == "all"
    assert lost["question"] == {"about": "undone"}
    assert "code" not in unchanged


def test_read_names_one_opening_when_two_replies_share_a_timestamp(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    import marimo_lens._core.services.session as session_module

    monkeypatch.setattr(session_module, "utcnow", lambda: "2026-07-14T12:00:00+00:00")
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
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
    assert lens.synced_requests() == []
    reopened = lens.requests["s1"]
    lens.resolve(reopened, summary="Done again.")
    [latest] = lens.synced_requests()
    assert first["resolvedAt"] == latest["resolvedAt"]
    assert latest["opening"] == reopened.opening != first["opening"]
    assert latest["summary"] == "Done again."

    lens.command("request.read", {"opening": first["opening"]})

    assert lens.synced_requests() == [latest]
    assert [(row["opening"], row["state"]) for row in requested(lens.history())] == [
        (first["opening"], "read"),
        (reopened.opening, "replied"),
    ]


def test_a_second_read_keeps_the_first_time_and_an_unknown_opening_is_refused(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
    [reply] = lens.synced_requests()
    lens.command("request.read", {"opening": reply["opening"]})
    [read] = lens.synced_requests()

    lens.command("request.read", {"opening": reply["opening"]})
    assert (
        lens.refused("request.read", {"opening": "e-unknown"}) == "resolution_not_found"
    )

    assert read["state"] == "read"
    assert read["readAt"]
    assert lens.synced_requests() == [read]


def test_each_reopening_of_one_resolution_publishes_its_own_opening(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    import marimo_lens._core.services.session as session_module

    monkeypatch.setattr(session_module, "utcnow", lambda: "2026-07-14T12:00:00+00:00")
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
    [resolution] = lens.synced_requests()

    def reopen() -> dict[str, Any]:
        lens.command(
            "selection.reopen",
            {
                "selectionId": "s1",
                "opening": resolution["opening"],
                "documentId": "document-1",
                "documentPath": "/",
                "expectedRevision": lens.revision,
            },
        )
        [reopened] = lens.synced_selections()
        assert reopened["opening"] == lens.requests["s1"].opening
        return reopened

    first = reopen()
    lens.command(
        "selection.delete", {"selectionId": "s1", "expectedRevision": lens.revision}
    )
    assert lens.synced_requests() == [resolution]
    second = reopen()

    assert lens.synced_requests() == []
    assert first["opening"] != second["opening"]
    assert {key: value for key, value in first.items() if key != "opening"} == {
        key: value for key, value in second.items() if key != "opening"
    }


def test_a_put_keeps_the_opening_the_kernel_gave_the_request(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    [opened] = lens.synced_selections()

    lens.put({**opened, "note": "Check June", "opening": "e-from-the-browser"})

    [saved] = lens.synced_selections()
    assert saved["note"] == "Check June"
    assert saved["opening"] == opened["opening"] == lens.requests["s1"].opening


def test_losing_a_change_asks_again_and_keeps_the_reply_read(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")
    [reply] = lens.synced_requests()
    lens.command("request.read", {"opening": reply["opening"]})

    [read] = lens.synced_requests()
    assert read["state"] == "read"
    assert "question" not in read
    assert "receipt" not in read
    notebook.set("cell-net", SALES["cell-net"])

    [lost] = lens.synced_requests()
    assert (lost["state"], lost["readAt"]) == ("read", read["readAt"])
    assert lost["question"] == {"about": "undone"}
    assert lost["code"]["lost"] == "all"

    lens.state_standing("s1", "confirmed")
    [answered] = lens.synced_requests()
    assert answered["readAt"] == read["readAt"]
    assert answered["standing"]["value"] == "confirmed"
    assert "question" not in answered
    assert answered["code"] == lost["code"]


def test_reading_a_reply_leaves_the_question_about_its_lost_change(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", output_cell_id="cell-chart"))
    notebook.set("cell-data", "sales = load(fresh=True)")
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")
    notebook.set("cell-net", SALES["cell-net"])
    [reply] = lens.synced_requests()

    lens.command("request.read", {"opening": reply["opening"]})

    [read] = lens.synced_requests()
    assert read["state"] == "read"
    assert read["code"]["lost"] == "partly"
    assert read["question"] == {"about": "undone"}
    assert "standing" not in read


@pytest.mark.parametrize("answer", ["confirmed", "withdrawn", None])
def test_a_person_answers_the_question_after_an_agent_proposes_a_standing_on_lost_code(
    notebook: FakeNotebook, answer: str | None
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")
    notebook.set("cell-net", SALES["cell-net"])
    assert lens.synced_requests()[0]["question"] == {"about": "undone"}

    lens.propose_standing("s1", "withdrawn", quote="Keep the refunds after all.")
    [proposed] = lens.synced_requests()
    assert proposed["question"]["about"] == "answer"
    assert proposed["code"]["lost"] == "all"
    assert proposed["state"] == "replied"
    assert "standing" not in proposed

    lens.state_standing("s1", answer)

    [answered] = lens.synced_requests()
    assert answered["state"] == "read"
    assert "receipt" not in answered
    assert "question" not in answered
    assert answered["code"] == proposed["code"]
    if answer is None:
        assert "standing" not in answered
    else:
        assert answered["standing"]["value"] == answer


def test_standings_recorded_apart_take_priority_over_a_pending_proposal() -> None:
    lens = headless(HEADLESS_SALES)
    request = lens.select("net", "Drop the refunds")
    lens.resolve(request, summary="Done.")
    read = lens.journal.read()
    resolved_at = datetime.fromisoformat(read.resolved[0].at)
    lens.journal.accept(
        [
            standing.stand(
                read,
                request.id,
                "confirmed" if index % 2 else "withdrawn",
                by=named_person(f"Analyst {index}"),
                at=(resolved_at + timedelta(milliseconds=index)).isoformat(),
                event=event_id(random_ids),
            )
            for index in range(9)
        ]
    )

    lens.propose_standing(request.id, "confirmed", quote="Please keep that change.")

    [recorded] = requested(lens.history())
    assert recorded["proposal"] is not None
    [reply] = lens.published["requests"]
    assert "standing" not in reply
    assert reply["question"]["about"] == "disagreement"
    assert [said["by"] for said in reply["question"]["said"]] == [
        f"Analyst {index}" for index in range(1, 9)
    ]


def test_an_entry_whose_pointed_cell_is_gone_cannot_reopen(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-net"))
    lens.resolve(lens.requests["s1"], summary="Done.")
    shown = lens.synced_requests()[0]
    notebook.delete("cell-net")
    # Only a code-mode read establishes that a cell is gone.
    lens.history()

    [entry] = lens.synced_requests()

    assert shown["selection"]["target"]["cellIds"] == ["cell-net"]
    assert entry["id"] == "s1"
    assert "selection" not in entry


def test_the_sheet_shares_its_byte_budget_across_all_states() -> None:
    lens = headless(HEADLESS_SALES)
    note = "販" * 500
    read = []
    for _ in range(45):
        request = lens.select("net", note)
        lens.resolve(request, summary="Checked.")
        lens.done(request)
        read.append(request.id)
    replied = lens.select("load", note)
    lens.resolve(replied, summary="Checked.")
    interrupted = lens.select("net", note)
    restarted = lens.restart()
    chats = [restarted.open_request(note) for _ in range(16)]

    rows = restarted.published["requests"]

    def size(value: object) -> int:
        return len(
            json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
        )

    assert size(rows) <= 96_000
    kept = [row["id"] for row in rows if row["state"] == "read"]
    assert 0 < len(kept) < len(read)
    assert size([rows[0], *rows]) > 96_000
    assert kept == read[-len(kept) :]
    assert [(row["id"], row["state"]) for row in rows[len(kept) :]] == [
        (replied.id, "replied"),
        (interrupted.id, "open"),
        *((chat.id, "open") for chat in chats),
    ]
    assert rows[len(kept) + 1]["interrupted"] is True


def test_the_sheet_keeps_the_newest_hundred_read_requests() -> None:
    lens = headless(HEADLESS_SALES)
    replied = lens.open_request("What changed?")
    lens.resolve(replied, summary="Nothing.")
    ids = []
    for _ in range(101):
        chat = lens.open_request("Why?")
        lens.resolve(chat, summary="Checked.")
        lens.done(chat)
        ids.append(chat.id)

    waiting, *read = lens.published["requests"]
    assert (waiting["id"], waiting["state"]) == (replied.id, "replied")
    assert [row["id"] for row in read] == ids[1:]
    assert all(row["state"] == "read" for row in read)


def test_the_sheet_keeps_the_newest_hundred_interrupted_requests() -> None:
    lens = headless(HEADLESS_SALES)
    ids = []
    for count in (51, 50):
        ids.extend(lens.select("net", "Why?").id for _ in range(count))
        lens = lens.restart()

    rows = lens.published["requests"]
    assert [row["id"] for row in rows] == ids[1:]
    assert all(row["state"] == "open" and row["interrupted"] for row in rows)


def test_the_newest_sixteen_replies_have_receipt_places_until_read() -> None:
    lens = headless(HEADLESS_SALES)
    requests = [lens.select("net", str(index)) for index in range(17)]
    for request in reversed(requests):
        lens.resolve(lens.requests[request.id], summary="Checked.")

    rows = lens.published["requests"]
    assert [row["id"] for row in rows] == [request.id for request in requests]
    assert all(row["state"] == "replied" for row in rows)
    assert [row.get("receipt") for row in rows] == [{"cellId": "net"}] * 16 + [None]

    lens.done(requests[0])
    rows = lens.published["requests"]
    assert rows[0]["state"] == "read"
    assert [row.get("receipt") for row in rows] == [None] + [{"cellId": "net"}] * 16


def test_a_failed_publication_keeps_the_requests_browsers_show(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
    shown = lens.synced_requests()
    publish = lens.set_trait

    def fail(name: str, value: Any) -> None:
        if name == "_requests":
            raise RuntimeError("browser disconnected")
        publish(name, value)

    with monkeypatch.context() as patch:
        patch.setattr(lens, "set_trait", fail)
        chat = lens.open_request("Why is Central low?")
        assert lens.synced_requests() == shown
    assert lens.requests[chat.id] == chat
    notebook.complete_run()
    assert [row["id"] for row in lens.synced_requests()] == ["s1", chat.id]


def test_reopen_follows_the_cell_and_moves_the_target_to_the_asking_document(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
    lens.close()
    FakeNotebook(
        monkeypatch,
        tmp_path / "sales.py",
        {
            "cell-new": "title()",
            **SALES,
            "cell-chart": "x = 1",
            "cell-moved": "chart(net)",
        },
    )
    restarted = BrowserLens()
    [entry] = restarted.synced_requests()

    restarted.command(
        "selection.reopen",
        {
            "selectionId": "s1",
            "opening": entry["opening"],
            "documentId": "document-reloaded",
            "documentPath": "/notebook",
            "expectedRevision": restarted.revision,
        },
    )

    [reopened] = restarted.synced_state()["selections"]
    assert reopened["label"] == "S1"
    assert reopened["note"] == "Central looks off"
    assert reopened["target"]["cellIds"] == ["cell-moved"]
    assert reopened["target"]["documentId"] == "document-reloaded"
    assert reopened["target"]["documentPath"] == "/notebook"
    assert reopened["previousResolution"]["summary"] == "Done."


def test_history_names_the_current_cells_of_a_dom_target_after_a_restart(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#report")
    lens.put(
        selection(
            selection_id="s1",
            label="S1",
            target={
                "kind": "dom",
                "cellIds": ["cell-chart", "cell-net"],
                "sources": [{"cellId": "cell-net", "selector": "net"}],
                "documentId": "document-1",
                "documentPath": "/",
                "domSelector": "#report",
            },
        )
    )
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.close()
    FakeNotebook(
        monkeypatch,
        tmp_path / "sales.py",
        {
            "cell-data": SALES["cell-data"],
            "cell-a": SALES["cell-net"],
            "cell-b": SALES["cell-chart"],
        },
    )

    [entry] = BrowserLens(dom_selector="#report").synced_requests()

    target = entry["selection"]["target"]
    assert target["cellIds"] == ["cell-a", "cell-b"]
    assert target["sources"] == [{"cellId": "cell-a", "selector": "net"}]


def test_reopen_refuses_a_selection_whose_cell_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
    lens.close()
    # The restarted kernel gives the old cell ID to unrelated code.
    FakeNotebook(
        monkeypatch,
        tmp_path / "sales.py",
        {**SALES, "cell-chart": "summary = 1"},
    )
    restarted = BrowserLens()
    [entry] = restarted.synced_requests()

    code = restarted.refused(
        "selection.reopen",
        {
            "selectionId": "s1",
            "opening": entry["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": restarted.revision,
        },
    )

    assert "selection" not in entry
    assert code == "resolution_not_found"
    assert restarted.synced_state()["selections"] == []


def test_a_recorded_label_without_a_successor_neither_counts_nor_reopens(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Central looks off")
    lens.close()
    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    record.write_bytes(
        record.read_bytes().replace(b'"label":"S1"', b'"label":"S999999999999999"')
    )
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))
    restarted = BrowserLens()
    [entry] = restarted.synced_requests()

    code = restarted.refused(
        "selection.reopen",
        {
            "selectionId": "s1",
            "opening": entry["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": restarted.revision,
        },
    )

    assert restarted.synced_state()["nextLabel"] == "S1"
    assert code == "resolution_not_found"


MARKDOWN_NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell(hide_code=True)
def intro(mo):
    mo.md(\"\"\"
    ## Intro
    {sentence}
    \"\"\")
    return


@app.cell
def total():
    total = {total}
    return (total,)
"""


def test_history_reads_a_markdown_cell_the_kernel_rendered_without_registering(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    before = tmp_path / "before.py"
    before.write_text(MARKDOWN_NOTEBOOK.format(sentence="", total=1))
    path = tmp_path / "notebook.py"
    path.write_text(MARKDOWN_NOTEBOOK.format(sentence="The new sentence.", total=2))
    files.resolve(
        before,
        path,
        files.ChatRequest("Add a sentence and a total", cells=("intro", "total")),
        resolved_at="2026-11-01T10:00:00Z",
        summary="Done.",
    )
    cells = kernel_cells(path)
    # marimo renders a cell that only calls mo.md when the kernel starts, and
    # registers it in the graph only once it runs. The host document holds it.
    notebook = FakeNotebook(
        monkeypatch,
        path,
        {cell_id: code for name, (cell_id, code) in cells.items() if name != "intro"},
    )
    notebook.render_markdown(*cells["intro"])
    # Inside a running kernel, marimo gives every app it loads a cell ID prefix.
    import marimo._ast.app as app_module

    monkeypatch.setattr(app_module, "runtime_context_installed", lambda: True)
    monkeypatch.setattr(app_module, "get_context", lambda: notebook.context)
    notebook.context.app_kernel_runner_registry = SimpleNamespace(
        remove_runner=lambda app: None
    )

    lens = BrowserLens()
    derived = [
        (change["cellId"], change["status"]) for change in lens.history()[0]["changes"]
    ]

    assert derived == [(cells["intro"][0], "present"), (cells["total"][0], "present")]


def test_history_follows_a_cell_whose_code_does_not_parse(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales[")
    lens.resolve(lens.requests["s1"], summary="Done.")
    agent = lens.history()[0]["changes"]

    # The analyst deletes the cell, which the kernel never registered.
    notebook.delete("cell-net")
    request, edit = lens.history()

    assert [(change["cellId"], change["status"]) for change in agent] == [
        ("cell-net", "present")
    ]
    assert [
        (change["cellId"], change["status"], change["changedBy"])
        for change in request["changes"]
    ] == [(None, "removed", edit["id"])]


def test_history_reports_a_deletion_as_it_happens(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")
    notebook.delete("cell-net")

    request, edit = lens.history()
    [deleted] = request["changes"]

    assert (deleted["cellId"], deleted["status"], deleted["changedBy"]) == (
        None,
        "removed",
        edit["id"],
    )
    assert [(change["cellId"], change["status"]) for change in edit["changes"]] == [
        (None, "present")
    ]


@pytest.mark.parametrize(
    "case", ["open chat", "replied chat without a place", "read chat"]
)
def test_a_chat_matches_the_browser_fixture(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook, case: str
) -> None:
    import marimo_lens._core.services.session as session_module

    fixtures = PROTOCOL_FIXTURES / "requests.json"
    expected = json.loads(fixtures.read_text(encoding="utf-8"))[case]
    now = expected["openedAt"]
    monkeypatch.setattr(session_module, "utcnow", lambda: now)
    lens = BrowserLens()
    chat = lens.open_request(expected["note"])
    if "resolvedAt" in expected:
        now = expected["resolvedAt"]
        lens.resolve(chat, summary=expected["summary"])
    if "readAt" in expected:
        now = expected["readAt"]
        lens.command("request.read", {"opening": chat.opening})

    assert lens.synced_requests() == [
        {**expected, "id": chat.id, "opening": chat.opening}
    ]


def test_the_sheet_names_cells_with_a_receipt_or_a_selection(
    notebook: FakeNotebook,
) -> None:
    notebook.names["cell-chart"] = "chart"
    lens = BrowserLens()
    chat = lens.open_request("Why is Central low?", cells=["cell-net"])
    lens.resolve(chat, summary="Two stores closed.")
    _resolve(lens, "s1", "S1", "Central looks off")

    fixture = PROTOCOL_FIXTURES / "cell-names.json"
    assert lens.synced_cell_names() == json.loads(fixture.read_text(encoding="utf-8"))
    lens.command("request.read", {"opening": chat.opening})
    assert lens.synced_cell_names() == {"cell-chart": "chart"}


def test_the_sheet_tracks_named_and_unnamed_targets(notebook: FakeNotebook) -> None:
    notebook.names["cell-chart"] = "chart"
    notebook.names["cell-net"] = "_"
    lens = BrowserLens()

    assert lens.synced_cell_names() == {}
    lens.put(selection(selection_id="chart", label="S1", output_cell_id="cell-chart"))
    mark = lens.mark("cell-net", "Check sales")
    assert lens.synced_cell_names() == {"cell-net": None, "cell-chart": "chart"}
    reply = lens.respond(
        "selection.delete", {"selectionId": "chart", "expectedRevision": lens.revision}
    )
    assert reply["ok"]
    assert lens.synced_cell_names() == {"cell-net": None}
    reply = lens.respond(
        "selection.acknowledge",
        {"selectionId": mark.id, "expectedRevision": lens.revision},
    )
    assert reply["ok"]
    assert lens.synced_cell_names() == {}


def test_the_sheet_forgets_a_deleted_cell_and_learns_a_new_name_before_any_run(
    notebook: FakeNotebook,
) -> None:
    notebook.names["cell-chart"] = "chart"
    lens = BrowserLens()

    lens.mark("cell-chart", "Check chart")
    lens.mark("cell-net", "Check sales")
    assert lens.synced_cell_names() == {"cell-chart": "chart", "cell-net": None}
    notebook.remove("cell-chart")
    assert "cell-chart" not in lens.synced_cell_names()

    notebook.names["cell-net"] = "net_sales"
    notebook.type("cell-net", notebook.code("cell-net"))
    assert lens.synced_cell_names()["cell-net"] == "net_sales"


def test_a_changed_history_row_leaves_the_record_and_the_brief_alone(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Dropped refunds.")

    [row] = requested(lens.history())
    row["standing"] = {
        "value": "withdrawn",
        "author": {"kind": "person", "source": "name", "id": "ana", "name": "Ana"},
        "setAt": "2026-12-04T10:00:00+00:00",
        "quote": None,
    }
    row["changes"][0]["statements"][0]["code"] = "forged"
    lens.put(selection(selection_id="s2", label="S2", output_cell_id="cell-chart"))

    [again] = requested(lens.history())
    assert again["standing"] is None
    assert again["changes"][0]["statements"][0]["code"] == REFUNDS
    assert "withdrawn by Ana" not in lens.brief(lens.requests["s2"])


def test_unknown_code_leaves_a_read_request_without_a_question(
    notebook: FakeNotebook,
) -> None:
    notebook.set("cell-net", 'mo.md("""Sales by region.""")')
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set(
        "cell-net",
        'mo.md("""Sales by region. Refunds are excluded from the totals.""")',
    )
    lens.resolve(lens.requests["s1"], summary="Done.")
    notebook.set(
        "cell-net",
        'mo.md("""Sales by region. Refunds are not excluded from the totals.""")',
    )
    [entry] = lens.synced_requests()
    lens.command("request.read", {"opening": entry["opening"]})

    [doubtful] = lens.synced_requests()
    assert doubtful["code"]["unknown"]["count"] == 1
    assert "refunds are not excluded" in doubtful["code"]["unknown"]["reason"].lower()
    assert doubtful["state"] == "read"
    assert "question" not in doubtful
    assert "lost" not in doubtful["code"]


def test_a_kept_change_a_later_statement_overwrites_shows_as_unreached(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']\nnet = sales")

    [entry] = lens.synced_requests()
    assert entry["code"]["unreached"]["count"] == 1
    assert "net" in entry["code"]["unreached"]["reason"]
    assert "lost" not in entry["code"]
    assert "question" not in entry


def test_the_browser_reopens_an_interrupted_selection_by_its_opening(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    expected = json.loads((PROTOCOL_FIXTURES / "requests.json").read_text())[
        "interrupted"
    ]
    path = tmp_path / "sales.py"
    cells = {"PKri": "net = 1"}
    FakeNotebook(monkeypatch, path, cells)
    first = BrowserLens()
    first.put(
        {
            **selection(selection_id=expected["id"], note=expected["note"]),
            **expected["selection"],
            "createdAt": expected["openedAt"],
        },
        commit=True,
    )
    [request] = first.requests

    FakeNotebook(monkeypatch, path, cells)
    restarted = BrowserLens()
    [interrupted] = restarted.synced_requests()
    assert interrupted == {
        **expected,
        "label": "S1",
        "author": "Analyst",
        "opening": request.opening,
    }
    payload = {
        "selectionId": interrupted["id"],
        "documentId": "next",
        "documentPath": "/",
        "expectedRevision": restarted.revision,
    }
    assert (
        restarted.refused("selection.reopen", {**payload, "opening": "e-unknown"})
        == "resolution_not_found"
    )
    restarted.command(
        "selection.reopen", {**payload, "opening": interrupted["opening"]}
    )

    assert restarted.synced_requests() == []
    [reopened] = restarted.synced_selections()
    assert reopened["id"] == request.id
    assert reopened["opening"] != request.opening


def test_a_request_a_stopped_kernel_left_open_lists_as_interrupted_and_reopens() -> (
    None
):
    lens = headless(HEADLESS_SALES)
    request = lens.select("net", "Drop the refunds")

    restarted = lens.restart()
    [entry] = restarted.published["requests"]
    assert entry["state"] == "open"
    assert entry["channel"] == "selection"
    assert entry["interrupted"] is True
    assert entry["author"] == "Péter"
    assert entry["opening"] == request.opening
    assert (entry["id"], entry["label"], entry["note"]) == (
        request.id,
        "S1",
        "Drop the refunds",
    )
    assert entry["selection"]["target"]["cellIds"] == ["net"]
    assert list(restarted.requests) == []

    restarted.reopen(request.id)

    [reopened] = restarted.requests
    assert (reopened.id, reopened.label, reopened.note) == (
        request.id,
        "S1",
        "Drop the refunds",
    )
    assert reopened.opening != request.opening
    assert restarted.published["requests"] == []


@pytest.mark.parametrize("drawn_first", [True, False])
def test_an_interrupted_request_returns_with_the_note_last_saved(
    drawn_first: bool,
) -> None:
    lens = headless(HEADLESS_SALES)
    if drawn_first:
        request = lens.select("net", "", saved=False)
        lens.save_note(request, "Drop them")
    else:
        request = lens.select("net", "Drop them")
    lens.save_note(request, "Drop the refunds")

    restarted = lens.restart()
    [entry] = restarted.published["requests"]
    restarted.reopen(request.id)

    assert (entry["note"], entry["openedAt"]) == ("Drop the refunds", request.opened_at)
    assert restarted.requests[request.id].note == "Drop the refunds"


def test_a_note_saved_after_a_reopen_returns_with_the_new_opening() -> None:
    lens = headless(HEADLESS_SALES)
    request = lens.select("net", "Drop the refunds")
    lens.resolve(request, summary="Refunds are out.")
    lens.reopen(request)
    lens.save_note(request, "Keep the refunds")

    restarted = lens.restart()

    [entry] = restarted.published["requests"]
    assert (entry["id"], entry["note"]) == (request.id, "Keep the refunds")


def test_a_drawing_with_no_saved_note_is_no_request_in_the_record() -> None:
    lens = headless(HEADLESS_SALES)
    lens.select("net", "", saved=False)
    asked = lens.select("load", "Load the refunds")
    lens.resolve(asked, summary="Loaded.")

    restarted = lens.restart()

    assert restarted.journal is not None
    read = restarted.journal.read()
    assert {line.request for line in (*read.opened, *read.resolved)} == {asked.id}
    assert read.closed == ()
    [resolved] = read.resolved
    assert resolved.concurrent == ()
    [reply] = restarted.published["requests"]
    assert (reply["id"], reply["state"]) == (asked.id, "replied")


def test_a_reopened_request_stays_open_until_its_own_opening_ends() -> None:
    lens = headless(HEADLESS_SALES)
    request = lens.select("net", "Drop the refunds")
    lens.resolve(lens.requests[request.id], summary="Refunds are out.")
    assert lens.journal is not None
    read = lens.journal.read()
    lens.journal.accept(
        [
            standing.stand(
                read,
                request.id,
                "confirmed",
                by=named_person("Ana"),
                at=read.resolved[0].at,
                event=event_id(random_ids),
            )
        ]
    )
    lens.done(request)
    lens.reopen(request)
    assert lens.requests[request.id].opened_at > request.opened_at
    reopened = lens.requests[request.id].opening

    restarted = lens.restart()
    [entry] = restarted.published["requests"]
    assert entry["id"] == request.id
    assert entry["opening"] == reopened
    assert entry["interrupted"] is True
    restarted.reopen(request.id)
    assert restarted.requests[request.id].opening not in (request.opening, reopened)
    restarted.resolve(restarted.requests[request.id], summary="Still out.")

    first, second = requested(restarted.history())
    assert first["standing"] is not None and second["standing"] is not None
    assert first["standing"]["value"] == second["standing"]["value"] == "confirmed"
    [reply] = restarted.published["requests"]
    assert reply["opening"] == second["opening"]
    assert reply["state"] == "replied"


def test_an_interrupted_request_lists_while_its_cells_are_in_the_notebook() -> None:
    lens = headless(HEADLESS_SALES)
    request = lens.select("net", "Drop the refunds")
    restarted = lens.restart()

    restarted.notebook.delete("net")
    gone = restarted.published["requests"]
    restarted.notebook.edit("net", "net = sum(sales)")
    back = restarted.published["requests"]

    assert gone == []
    assert [entry["id"] for entry in back] == [request.id]


def test_an_interrupted_request_reopens_and_gets_one_reply() -> None:
    lens = headless(HEADLESS_SALES)
    request = lens.select("net", "Drop the refunds")
    restarted = lens.restart()
    restarted.reopen(request.id)

    restarted.resolve(restarted.requests[request.id], summary="Refunds are out.")

    [reply] = restarted.published["requests"]
    assert (reply["id"], reply["state"]) == (request.id, "replied")
    assert "interrupted" not in reply


def test_a_saved_request_cannot_read_or_resolve_a_new_opening_at_the_same_time() -> (
    None
):
    lens = headless(HEADLESS_SALES, clock=lambda: "2026-11-08T10:00:00+00:00")
    first = lens.select("net", "Drop the refunds")
    lens.resolve(first, summary="Done.")
    lens.reopen(first)

    for read in (lens.brief, partial(evaluation.cut, lens), lens.dataflow):
        with pytest.raises(LensError, match="request_not_found"):
            read(first)
    with pytest.raises(LensError, match="revision_conflict"):
        lens.resolve(first, summary="Outdated reply.")
    assert lens.requests[first.id].opening != first.opening


def test_a_delayed_standing_answer_cannot_read_a_new_reply(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolve(lens, "s1", "S1", "Check sales")
    lens.propose_standing("s1", "confirmed", quote="Keep the new totals.")
    [shown] = lens.synced_requests()
    answer = {"requestId": "s1", "opening": shown["opening"], "standing": "confirmed"}
    lens.command(
        "selection.reopen",
        {
            "selectionId": "s1",
            "opening": shown["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": lens.revision,
        },
    )
    lens.resolve(lens.requests["s1"], summary="New totals.")

    assert lens.refused("standing.set", answer) == "resolution_not_found"
    [latest] = lens.synced_requests()
    assert latest["summary"] == "New totals."
    assert latest["state"] == "replied"
    assert "standing" not in latest
    assert "receipt" in latest
