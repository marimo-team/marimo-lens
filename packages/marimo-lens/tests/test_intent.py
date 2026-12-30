"""Who asked, who resolved, what a person still wants, and the receipts they read."""

from __future__ import annotations

import getpass
import pathlib
from typing import Any, cast

import pytest
from marimo_lens import Author, LensError
from marimo_lens._adapters.ids import random_ids
from marimo_lens._core.identity import named_person
from marimo_lens._core.record.lines import (
    STANDING_SCHEMA,
    StandingLine,
    event_id,
    serialize_line,
)

from tests.support.browser import BrowserLens
from tests.support.factories import record_lines, requested, selection
from tests.support.kernel import SALES, FakeNotebook

CLAUDE = Author("Claude", color="cyan")
REFUNDS = "net = sales[sales.kind != 'refund']"


@pytest.fixture(autouse=True)
def ana(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ana runs the kernel, so Lens names her as the analyst."""

    monkeypatch.setattr(getpass, "getuser", lambda: "Ana")


def _record(notebook: FakeNotebook, kind: str = "resolved") -> list[dict[str, Any]]:
    assert notebook.filename is not None
    return record_lines(notebook.filename, kind)


def _restart(monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook) -> FakeNotebook:
    """A new kernel on the same notebook file, whose record stays beside it."""

    return FakeNotebook(
        monkeypatch,
        notebook.filename,
        {cell_id: cell.code for cell_id, cell in notebook.cells.items()},
    )


def test_the_analyst_is_the_user_the_kernel_runs_as(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    assert lens.marks["S1"].author == Author("Ana", kind="person")
    lens.close()


@pytest.mark.parametrize(
    "error",
    [OSError("No username set in the environment"), ModuleNotFoundError("No pwd")],
    ids=["no-name", "windows-before-3.13"],
)
def test_a_kernel_with_no_user_name_names_the_analyst_analyst(
    error: Exception, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    def unknown() -> str:
        raise error

    monkeypatch.setattr(getpass, "getuser", unknown)
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    assert lens.marks["S1"].author == Author("Analyst", kind="person")
    lens.close()


def test_a_git_name_outside_ascii_names_the_analyst(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\n\tname = Íris Szőke\n\temail = iris@example.com\n", encoding="utf-8"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    assert lens.marks["S1"].author == Author("Íris Szőke", kind="person")
    lens.close()


def test_a_recorded_request_names_who_asked_and_who_resolved_it(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    chat = lens.open_request("Explain the dip", requester="Barbara")
    notebook.set("cell-net", REFUNDS)

    lens.resolve(lens.requests["S1"], summary="Dropped refunds.", author=CLAUDE)
    lens.resolve(chat, summary="Explained.")

    selected, asked = requested(lens.history())
    assert (selected["author"], selected["resolvedBy"]) == (
        {"kind": "person", "source": "os", "id": "Ana", "name": "Ana"},
        {"kind": "agent", "source": "name", "id": "claude", "name": "Claude"},
    )
    assert (asked["author"], asked["resolvedBy"]) == (
        {"kind": "person", "source": "name", "id": "barbara", "name": "Barbara"},
        {"kind": "agent", "source": "name", "id": "agent", "name": "Agent"},
    )
    lens.close()


def test_status_says_what_the_code_shows_and_reach_whether_it_feeds_the_request(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.put(selection(selection_id="s2", label="S2", output_cell_id="cell-chart"))
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(lens.requests["s2"], summary="Done.")
    request = lens.open_request("Why is the chart low?", cells=["cell-chart"])

    first, second = lens.history(request)

    [removed] = first["changes"]
    [present] = second["changes"]
    assert (removed["status"], removed["changedBy"]) == ("removed", "s2")
    assert (present["status"], present["changedBy"]) == ("present", None)
    assert {removed["reach"], present["reach"]} == {"upstream"}
    assert [change["reach"] for change in lens.history()[0]["changes"]] == [None]
    lens.close()


def test_a_receipt_shows_at_the_first_changed_cell_when_none_feeds_the_pointed_output(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-net"))
    notebook.set("cell-chart", "chart(net, title='Net')")
    notebook.set("cell-table", "table(net)")
    lens.resolve(lens.requests["S1"], summary="Titled the chart.")

    [receipt] = lens.synced_requests()

    assert receipt["receipt"]["cellId"] == "cell-chart"
    lens.close()


def test_a_receipt_shows_at_the_pointed_output_when_any_changed_cell_feeds_it(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-net"))
    notebook.set("cell-chart", "chart(net, title='Net')")
    notebook.set("cell-data", "sales = load(fresh=True)")
    lens.resolve(lens.requests["S1"], summary="Reloaded the data.")

    [receipt] = lens.synced_requests()

    assert receipt["receipt"]["cellId"] == "cell-net"
    lens.close()


def test_a_receipt_shows_at_the_pointed_output_until_the_analyst_reads_it(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["S1"], summary="Dropped refunds.", author=CLAUDE)
    unchanged = lens.open_request("Is the chart right?", cells=["cell-chart"])
    lens.resolve(unchanged, summary="It is.")
    cellless = lens.open_request("Explain the notebook")
    lens.resolve(cellless, summary="It sums sales.")

    replies = lens.synced_requests()
    assert [item.get("receipt") for item in replies] == [
        {"cellId": "cell-chart"},
        {"cellId": "cell-chart"},
        None,
    ]
    assert [(item["channel"], item["state"], item["summary"]) for item in replies] == [
        ("selection", "replied", "Dropped refunds."),
        ("chat", "replied", "It is."),
        ("chat", "replied", "It sums sales."),
    ]
    assert replies[0]["label"] == "S1"
    assert replies[2]["note"] == "Explain the notebook"
    lens.command("request.read", {"opening": replies[0]["opening"]})
    lens.close()

    _restart(monkeypatch, notebook)
    restarted = BrowserLens()
    entries = restarted.synced_requests()
    assert [(item["id"], item["state"]) for item in entries] == [
        ("selection-1", "read"),
        (unchanged.id, "replied"),
        (cellless.id, "replied"),
    ]
    [first, *_] = requested(restarted.history())
    assert (first["state"], first["readAt"]) == ("read", entries[0]["readAt"])
    assert "receipt" not in entries[0]
    assert requested(restarted.history())[0]["standing"] is None
    restarted.close()


def _resolved_withdrawal(notebook: FakeNotebook) -> BrowserLens:
    """A Lens whose S1 changed the net cell, and Claude's proposal to withdraw it."""

    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["S1"], summary="Done.")
    lens.propose_standing(
        "selection-1", "withdrawn", quote="Put the refunds back.", author=CLAUDE
    )
    return lens


def test_an_agent_standing_is_a_proposal_until_the_analyst_confirms_it(
    notebook: FakeNotebook,
) -> None:
    lens = _resolved_withdrawal(notebook)

    [row] = requested(lens.history())
    assert row["standing"] is None
    assert row["proposal"] is not None
    assert (row["proposal"]["value"], row["proposal"]["by"]["name"]) == (
        "withdrawn",
        "Claude",
    )
    [entry] = lens.synced_requests()
    assert entry["state"] == "replied"
    assert entry["question"] == {
        "about": "answer",
        "standing": "withdrawn",
        "quote": "Put the refunds back.",
        "by": "Claude",
        "at": row["proposal"]["proposedAt"],
    }
    lens.put(selection(output_cell_id="cell-chart", selection_id="selection-2"))
    assert "withdrawn proposed by Claude and unconfirmed" in lens.brief(
        lens.requests["S2"]
    )
    lens.close()


def test_the_analyst_confirms_a_proposal_as_their_own_standing(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    lens = _resolved_withdrawal(notebook)
    [entry] = lens.synced_requests()

    lens.state_standing(entry["id"], "withdrawn")

    [row] = requested(lens.history())
    assert row["proposal"] is None
    assert row["standing"] is not None
    assert (
        row["standing"]["value"],
        row["standing"]["author"],
        row["standing"]["quote"],
    ) == (
        "withdrawn",
        {"kind": "person", "source": "os", "id": "Ana", "name": "Ana"},
        "Put the refunds back.",
    )
    [settled] = lens.synced_requests()
    assert "question" not in settled
    assert settled["state"] == "read"
    [proposal] = _record(notebook, "proposal")
    [answer] = _record(notebook, "standing")
    assert answer["proposal"] == proposal["id"]
    [read] = _record(notebook, "read")
    [reply] = _record(notebook)
    assert (read["subject"], read["resolution"]) == ("reply", reply["id"])
    lens.close()

    _restart(monkeypatch, notebook)
    restarted = BrowserLens()
    [row] = requested(restarted.history())
    assert row["standing"] is not None
    assert row["standing"]["value"] == "withdrawn"
    assert row["proposal"] is None
    restarted.close()


@pytest.mark.parametrize("answer", [None, "confirmed"])
def test_a_different_answer_closes_the_question_without_adopting_the_quote(
    notebook: FakeNotebook, answer: str | None
) -> None:
    lens = _resolved_withdrawal(notebook)
    [entry] = lens.synced_requests()
    lens.state_standing(entry["id"], answer)

    [row] = requested(lens.history())
    assert row["proposal"] is None
    if answer is None:
        assert row["standing"] is None
    else:
        assert row["standing"] is not None
        assert (row["standing"]["value"], row["standing"]["quote"]) == (answer, None)
    [replied] = lens.synced_requests()
    assert replied["state"] == "read"
    assert "question" not in replied
    lens.close()


def test_the_analyst_sets_and_clears_a_standing_in_the_sheet(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["S1"], summary="Done.")

    lens.state_standing("selection-1", "confirmed")

    [entry] = lens.synced_requests()
    assert (entry["standing"]["value"], entry["standing"]["by"]) == ("confirmed", "Ana")
    [row] = requested(lens.history())
    assert row["standing"] is not None
    assert (row["standing"]["value"], row["standing"]["quote"]) == ("confirmed", None)

    lens.state_standing("selection-1", None)

    assert "standing" not in lens.synced_requests()[0]
    assert requested(lens.history())[0]["standing"] is None
    assert (
        lens.refused(
            "standing.set",
            {"requestId": "selection-9", "opening": entry["opening"], "standing": None},
        )
        == "request_not_found"
    )
    lens.close()


def test_a_standing_the_analyst_sets_settles_standings_recorded_apart(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    first = BrowserLens()
    first.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    first.resolve(first.requests["S1"], summary="Done.")
    first.close()
    # A union merge of two branches keeps each branch's standing.
    assert notebook.filename is not None
    record = notebook.filename.parent / "__marimo__" / "lens" / "sales.py.jsonl"
    with record.open("ab") as handle:
        for name, standing, minute in (("Ana", "confirmed", 0), ("Ben", None, 5)):
            handle.write(
                serialize_line(
                    StandingLine.model_validate(
                        {
                            "schema": STANDING_SCHEMA,
                            "id": event_id(random_ids),
                            "request": "selection-1",
                            "standing": standing,
                            "author": named_person(name),
                            "at": f"2026-10-21T11:0{minute}:00+00:00",
                        }
                    )
                )
            )
    _restart(monkeypatch, notebook)
    lens = BrowserLens()

    [split] = lens.synced_requests()
    assert split["question"]["about"] == "disagreement"
    assert [(said["standing"], said["by"]) for said in split["question"]["said"]] == [
        ("confirmed", "Ana"),
        (None, "Ben"),
    ]
    assert "standing" not in split
    assert requested(lens.history())[0]["standing"] is None
    assert split["state"] == "replied"

    lens.state_standing("selection-1", "withdrawn")

    [settled] = lens.synced_requests()
    assert "question" not in settled
    assert settled["standing"]["value"] == "withdrawn"
    assert settled["state"] == "read"
    assert [d["code"] for d in lens.check()] == []
    lens.close()


def test_only_an_agent_proposes_a_standing(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    notebook.set("cell-net", REFUNDS)
    lens.resolve(lens.requests["S1"], summary="Done.")

    with pytest.raises(ValueError, match="without kind='person'"):
        lens.propose_standing(
            "S1", "confirmed", quote="Keep it.", author=Author("Ana", kind="person")
        )
    with pytest.raises(ValueError, match="standing must be"):
        lens.propose_standing("S1", cast(Any, "kept"), quote="Keep it.")
    with pytest.raises(ValueError, match="standing must be"):
        lens.propose_standing("S1", cast(Any, None), quote="Never mind, I am not sure.")
    lens.propose_standing("S1", "confirmed", quote="Keep it.")

    proposals = _record(notebook, "proposal")
    assert [
        (line["standing"], line["by"]["kind"], line["quote"]) for line in proposals
    ] == [("confirmed", "agent", "Keep it.")]
    assert _record(notebook, "standing") == []
    lens.close()


def test_a_proposal_for_a_request_the_record_lacks_is_refused(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()

    with pytest.raises(LensError) as raised:
        lens.propose_standing("S9", "withdrawn", quote="Put the refunds back.")

    assert raised.value.code == "request_not_found"
    lens.close()


def test_the_record_keeps_an_acknowledged_agent_mark(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.", author=CLAUDE)

    lens.command(
        "selection.acknowledge",
        {"selectionId": mark.id, "expectedRevision": lens.revision},
    )

    [kept] = _record(notebook, "read")
    assert (kept["subject"], kept["label"], kept["note"]) == (
        "mark",
        mark.label,
        "Refunds drop here.",
    )
    assert (kept["author"]["name"], kept["by"]["name"], kept["cells"]) == (
        "Claude",
        "Ana",
        ["cell-net"],
    )
    lens.close()


def test_record_lines_keep_who_made_and_resolved_each_request(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["S1"], author=CLAUDE, summary="Done.")

    [line] = _record(notebook)
    assert (line["author"], line["resolvedBy"]) == (
        {"kind": "person", "source": "os", "id": "Ana", "name": "Ana"},
        {"kind": "agent", "source": "name", "id": "claude", "name": "Claude"},
    )
    lens.close()
