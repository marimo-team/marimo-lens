"""The rule for acting, as the brief and check() apply it to an open request."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Callable, Sequence

import marimo_lens
import pytest
from marimo_lens import Request
from marimo_lens._core.ports import UNKNOWN_CAUSE, Cause
from marimo_lens._core.record.rule import RULE

from tests.support.browser import BrowserLens
from tests.support.factories import record_lines
from tests.support.kernel import SALES, FakeNotebook
from tests.support.scenarios import DROPPED, Team, ben_leaves_2012_out, in_place

REFUNDS = "net = sales[sales.kind != 'refund']"


def _earlier(lens: BrowserLens, notebook: FakeNotebook, author: str | None) -> str:
    """Record a request by `author` that filtered refunds out of `cell-net`."""

    request = lens.open_request("Drop refunds", cells=["cell-net"], requester=author)
    notebook.set("cell-net", REFUNDS)
    lens.resolve(request, summary="Dropped refunds.")
    return request.id


def _earlier_row(brief: str) -> str:
    return next(line for line in brief.splitlines() if '"Drop refunds"' in line)


def _unasked(lens: BrowserLens) -> list[str]:
    return [item["requestId"] or "" for item in lens.check() if item["code"] == "LR008"]


def test_removing_another_person_s_unset_change_asks_first(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")

    assert _earlier_row(lens.brief()).endswith("(rule: ask before undoing it)")
    notebook.set("cell-net", SALES["cell-net"])
    assert _unasked(lens) == [asked.id]


def test_removing_another_person_s_confirmed_change_asks_first(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    lens.state_standing(earlier, "confirmed", quote="Yes, keep refunds out.")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", SALES["cell-net"])

    assert _unasked(lens) == [asked.id]


def test_a_chat_request_without_a_requester_is_the_analyst_s(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author=None)
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")

    assert _earlier_row(lens.brief()).endswith("(rule: ask before undoing it)")
    notebook.set("cell-net", SALES["cell-net"])
    assert _unasked(lens) == [asked.id]


def test_the_requester_s_own_change_needs_no_question(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ana")

    assert _earlier_row(lens.brief()).endswith(
        "(rule: the asker's own, change it if they ask)"
    )
    notebook.set("cell-net", SALES["cell-net"])
    assert _unasked(lens) == []
    lens.resolve(asked, summary="Showed every sale.")


def test_a_request_that_names_a_change_still_asks_first(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    asked = lens.open_request(
        f"Undo {earlier} and show every sale", cells=["cell-chart"], requester="Ben"
    )

    assert _earlier_row(lens.brief()).endswith("(rule: ask before undoing it)")
    notebook.set("cell-net", SALES["cell-net"])
    assert _unasked(lens) == [asked.id]
    with pytest.raises(marimo_lens.LensError, match="unasked_reversal"):
        lens.resolve(asked, summary="Showed every sale.")
    lens.resolve(asked, summary="Showed every sale.", undoes=[earlier])


def test_resolve_refuses_to_close_a_request_whose_edits_undid_a_protected_change(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", SALES["cell-net"])

    with pytest.raises(marimo_lens.LensError) as refused:
        lens.resolve(asked, summary="Showed every sale.")

    assert refused.value.code == "unasked_reversal"
    assert f"Ana asked for {earlier}" in str(refused.value)
    assert f"undoes=[{earlier!r}]" in str(refused.value)
    assert asked.id in lens.requests


def test_resolve_records_each_undone_change_as_the_resolver_reported_it(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    lens.state_standing(earlier, "confirmed")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", SALES["cell-net"])

    lens.resolve(asked, summary="Showed every sale.", undoes=[earlier], author="Codex")

    row = next(row for row in lens.history() if row["id"] == asked.id)
    assert row["channel"] != "edit"
    [undone] = row["undoes"]
    assert (undone["request"], undone["cellId"]) == (earlier, "cell-net")
    assert undone["standing"] == "confirmed"
    assert notebook.filename is not None
    assert record_lines(notebook.filename)[-1]["undoes"] == [
        {"request": earlier, "cellId": "cell-net"}
    ]
    assert undone["author"] is not None and undone["author"]["name"] == "Ana"
    assert undone["requester"] is not None and undone["requester"]["name"] == "Ben"
    assert undone["reportedBy"] == {
        "kind": "agent",
        "source": "name",
        "id": "codex",
        "name": "Codex",
    }
    assert row["standing"] is None
    assert _unasked(lens) == []
    reply = next(item for item in lens.synced_requests() if item["id"] == asked.id)
    assert reply["undid"] == [{"request": earlier, "author": "Ana"}]


def test_answering_an_undone_request_marks_its_own_reply_read(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(asked, summary="Showed every sale.", undoes=[earlier])
    original, later = lens.synced_requests()
    assert original["question"] == {"about": "undone"}
    assert original["code"]["lostBy"]["request"] == later["id"] == asked.id

    lens.state_standing(earlier, "withdrawn")

    original, later = lens.synced_requests()
    assert "question" not in original
    assert original["state"] == "read"
    assert original["standing"]["value"] == "withdrawn"
    assert later["state"] == "replied"
    assert "standing" not in later
    [undo] = next(
        row["undoes"]
        for row in lens.history()
        if row["channel"] == "chat" and row["id"] == asked.id
    )
    assert undo["standing"] is None


def test_resolve_refuses_undoes_that_names_a_change_the_edits_kept(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")

    with pytest.raises(marimo_lens.LensError, match="undoes_mismatch"):
        lens.resolve(asked, summary="Nothing to change.", undoes=[earlier])


def test_a_withdrawn_change_is_free_to_remove(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    lens.state_standing(earlier, "withdrawn", quote="Put the refunds back.")
    lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")

    assert _earlier_row(lens.brief()).endswith("(rule: withdrawn, change freely)")
    notebook.set("cell-net", SALES["cell-net"])
    assert _unasked(lens) == []


def test_an_edit_that_keeps_the_earlier_statements_needs_no_question(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    lens.open_request("Round the totals", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", f"{REFUNDS}\nnet = net.round(2)")

    assert _unasked(lens) == []


EDITED = "net = sales[(sales.kind != 'refund') & (sales.amount > 5)]"


def _changed(lens: BrowserLens) -> list[tuple[str | None, str | None, str]]:
    return [
        (item["cellId"], item["requestId"], item["message"])
        for item in lens.check()
        if item["code"] == "LR010"
    ]


def test_editing_another_person_s_statement_warns_and_lets_the_request_close(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Drop small sales", cells=["cell-chart"], requester="Ben")
    assert _changed(lens) == []
    notebook.set("cell-net", EDITED)

    [(cell_id, request_id, message)] = _changed(lens)

    assert (cell_id, request_id) == ("cell-net", asked.id)
    assert f"what {earlier} added" in message
    assert f"`{REFUNDS}` now reads `{EDITED}`" in message
    assert "Ana" in message
    assert _unasked(lens) == []
    lens.resolve(asked, summary="Dropped sales up to 5.")
    assert _changed(lens) == []


@pytest.mark.parametrize("case", ["own", "withdrawn", "edited-before"])
def test_an_edit_the_rule_allows_warns_of_nothing(
    notebook: FakeNotebook, case: str
) -> None:
    lens = BrowserLens()
    earlier = _earlier(lens, notebook, author="Ana")
    if case == "withdrawn":
        lens.state_standing(earlier, "withdrawn", quote="Put the refunds back.")
    if case == "edited-before":
        notebook.set("cell-net", EDITED)
    requester = "Ana" if case == "own" else "Ben"
    lens.open_request("Drop small sales", cells=["cell-chart"], requester=requester)
    if case != "edited-before":
        notebook.set("cell-net", EDITED)

    assert _changed(lens) == []


@pytest.mark.parametrize(
    "edited",
    [
        pytest.param("net = sales[~(sales.kind != 'refund')]", id="negated"),
        pytest.param("net = sales[(sales.kind != 'refund') | True]", id="widened"),
        pytest.param("net = sales[sales.kind == 'refund']", id="inverted"),
    ],
)
def test_an_edit_that_turns_a_protected_filter_around_asks_first(
    notebook: FakeNotebook, edited: str
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Tidy this up", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", edited)

    assert _unasked(lens) == [asked.id]
    with pytest.raises(marimo_lens.LensError, match="unasked_reversal"):
        lens.resolve(asked, summary="Tidied.")


@pytest.mark.parametrize(
    "edited",
    [
        pytest.param(f"{REFUNDS}\ntotal = (", id="a-broken-line-beside-it"),
        pytest.param('net = sales[\n    sales.kind != "refund"\n]', id="layout"),
    ],
)
def test_an_edit_that_leaves_a_protected_statement_alone_never_asks(
    notebook: FakeNotebook, edited: str
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    asked = lens.open_request("Add a total", cells=["cell-chart"], requester="Ben")
    notebook.set("cell-net", edited)

    assert _unasked(lens) == []
    assert _changed(lens) == []
    lens.resolve(asked, summary="Added a total.")


def test_a_change_a_later_request_removed_is_left_and_named(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    undo = lens.open_request("Show every sale", cells=["cell-net"], requester="Ana")
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(undo, summary="Restored.")
    lens.open_request("Check the chart", cells=["cell-chart"], requester="Ben")

    assert _earlier_row(lens.brief()).endswith("(rule: leave it, name it)")


def test_a_change_an_unrecorded_edit_removed_asks_only_to_restore_it(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    notebook.set("cell-net", SALES["cell-net"])
    lens.open_request("Check the chart", cells=["cell-chart"], requester="Ben")

    assert _earlier_row(lens.brief()).endswith(
        "(rule: ask to restore only if you edit it)"
    )
    assert _unasked(lens) == []


def _delete(team: Team, cell_id: str, cause: Cause = UNKNOWN_CAUSE) -> None:
    """Delete a cell through marimo, and run the notebook."""

    team.notebook.delete(cell_id, cause=cause)
    team.notebook.run()


def _fit_all_years(team: Team) -> Request:
    """Ana's request in a new kernel, over Ben's change to the cell `outlier`."""

    return team.kernel("Ana").select("chart", "This is off the trend. Fit all years.")


def _resolve(team: Team, request: Request, undoes: Sequence[str] = ()) -> None:
    team.lens.resolve(
        team.lens.requests[request.id],
        summary="Fit all years.",
        author="Claude",
        undoes=undoes,
    )


def test_deleting_the_cell_of_a_protected_change_asks_first() -> None:
    scenario = in_place()
    team, request = scenario.team, scenario.request
    _delete(team, "outlier")

    with pytest.raises(marimo_lens.LensError) as refused:
        _resolve(team, request)

    assert refused.value.code == "unasked_reversal"
    assert "Ben asked for S1" in str(refused.value)
    assert [
        item["requestId"] for item in team.lens.check() if item["code"] == "LR008"
    ] == [request.id]
    _resolve(team, request, undoes=["S1"])
    # Each kernel numbers its requests anew, so the newest row is Ana's.
    row = team.lens.history()[-1]
    assert row["channel"] != "edit"
    assert [(undone["label"], undone["cellId"]) for undone in row["undoes"]] == [
        ("S1", "outlier")
    ]


def test_deleting_a_protected_change_s_cell_under_a_new_id_asks_first() -> None:
    team = Team()
    ben_leaves_2012_out(team, cell="outlier", code=DROPPED)
    team.lens.close()
    # A fresh load can give the cell another ID.
    team.notebook.delete("outlier")
    team.notebook.edit("drop_2012", DROPPED)
    request = _fit_all_years(team)
    _delete(team, "drop_2012")

    with pytest.raises(marimo_lens.LensError, match="unasked_reversal"):
        _resolve(team, request)


def test_a_cell_deleted_before_the_request_opened_needs_no_question() -> None:
    team = Team()
    ben_leaves_2012_out(team, cell="outlier", code=DROPPED)
    team.lens.close()
    team.notebook.delete("outlier")
    request = _fit_all_years(team)
    team.edit("fit_years", "fit_years = df")

    _resolve(team, request)


def test_a_change_undone_before_the_request_opened_needs_no_question() -> None:
    team = Team()
    ben_leaves_2012_out(team, cell="outlier", code=DROPPED)
    team.lens.close()
    # No Lens follows the notebook here, so the record holds no such edit.
    team.notebook.edit("outlier", "kept = df")
    request = _fit_all_years(team)

    assert "LR007" in [item["code"] for item in team.lens.check()]
    _resolve(team, request)


def test_a_change_edited_before_the_request_opened_warns_of_nothing() -> None:
    team = Team()
    ben_leaves_2012_out(team, cell="outlier", code=DROPPED)
    team.lens.close()
    team.notebook.edit("outlier", DROPPED.replace("2012", "2013"))
    _fit_all_years(team)

    [change] = team.lens.history(["outlier"])[0]["changes"]
    assert (change["status"], change["changedBy"]) == ("unknown", "unrecorded")
    assert "LR010" not in [item["code"] for item in team.lens.check()]


@pytest.mark.parametrize(
    "deleting",
    [
        pytest.param(
            lambda team: _delete(team, "outlier", Cause(from_file=True)),
            id="in-the-notebook-file",
        ),
        pytest.param(
            lambda team: (
                team.notebook.drop("the connection dropped"),
                _delete(team, "outlier"),
                team.notebook.resume(),
            ),
            id="while-lens-lost-the-notebook",
        ),
    ],
)
def test_a_deletion_the_request_does_not_own_needs_no_question(
    deleting: Callable[[Team], object],
) -> None:
    scenario = in_place()
    deleting(scenario.team)

    _resolve(scenario.team, scenario.request)


def test_deleting_a_cell_whose_source_was_withheld_at_opening_needs_no_question(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _earlier(lens, notebook, author="Ana")
    notebook.withhold("cell-net")
    asked = lens.open_request("Show every sale", cells=["cell-chart"], requester="Ben")
    notebook.delete("cell-net")

    assert _unasked(lens) == []
    lens.resolve(asked, summary="Showed every sale.")


def test_the_brief_places_no_deleted_or_mutating_cell_outside_the_dataflow() -> None:
    scenario = in_place()
    team, request = scenario.team, scenario.request
    mutating = next(
        line for line in team.lens.brief(request).splitlines() if "S1" in line
    )
    _delete(team, "outlier")
    deleted = next(
        line for line in team.lens.brief(request).splitlines() if "S1" in line
    )

    assert "present on `outlier` (outlier), unknown:" in mutating
    assert "removed on a deleted cell by" in deleted
    assert "(unrelated)" not in mutating + deleted


REPOSITORY = pathlib.Path(__file__).resolve().parents[3]
# Prose that quotes the rule: the docs, the skill, and the maintainer notes.
QUOTING = ("docs", "skills", "development_docs", "README.md", "packages/marimo-lens")
FULL_COPIES = {
    "docs/agents.md",
    "skills/marimo-lens/SKILL.md",
}


def test_every_copy_of_the_rule_matches_the_rule_lens_applies() -> None:
    body = RULE.removeprefix("Rule for acting: ")
    starts = re.compile(r"Rule for acting: keep what|Keep what every present")
    whole: set[str] = set()
    drifted: list[str] = []
    for root in QUOTING:
        found = REPOSITORY / root
        for path in [found] if found.is_file() else sorted(found.rglob("*.md")):
            if "node_modules" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            quoted = re.sub(r"^\s*>\s?", "", text, flags=re.MULTILINE)
            flat = " ".join(quoted.split())
            for match in starts.finditer(flat):
                copy = flat[match.start() :]
                expected = (
                    RULE if copy.startswith("Rule") else body[0].upper() + body[1:]
                )
                if copy.startswith(expected):
                    whole.add(path.relative_to(REPOSITORY).as_posix())
                    continue
                elided = copy.split(" ...", 1)[0]
                if " ..." not in copy[: len(expected)] or not expected.startswith(
                    elided
                ):
                    drifted.append(f"{path.relative_to(REPOSITORY)}: {copy[:120]}")

    assert drifted == []
    assert whole >= FULL_COPIES
