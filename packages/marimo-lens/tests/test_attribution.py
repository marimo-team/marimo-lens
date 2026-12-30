"""A change counts for the requests its cause and its cell point to."""

from __future__ import annotations

import pytest
from marimo_lens import Author, LensError, evaluation
from marimo_lens._compose.headless import HeadlessLens, headless
from marimo_lens._core.ports import Cause
from marimo_lens._core.record.lines import EditLine

CLAUDE = Author("Claude", color="crimson")
RUN = Cause(run="run-1")
FILE = Cause(from_file=True)
SALES = (
    ("load", "sales = [120, 95, -30]", "load_sales"),
    ("net", "net = sum(sales)", "net_sales"),
    ("chart", "chart = net", "chart"),
)


def _recorded() -> HeadlessLens:
    """A Lens whose record holds a change to each cell of `SALES`, whose later edits it keeps."""

    lens = headless([(cell_id, f"{code} * 1", name) for cell_id, code, name in SALES])
    request = lens.open_request("Drop the factors")
    for cell_id, code, _name in SALES:
        lens.notebook.edit(cell_id, code, cause=Cause(run="run-0"))
    lens.notebook.run()
    lens.resolve(request, summary="Dropped them.", author=CLAUDE)
    return lens


def _edits(lens: HeadlessLens) -> list[EditLine]:
    assert lens.journal is not None
    return list(lens.journal.read().edits)


def _codes(lens: HeadlessLens, edit: EditLine) -> list[tuple[str | None, str | None]]:
    assert lens.journal is not None
    read = lens.journal.read()
    return [
        (read.code(change.before), read.code(change.after)) for change in edit.changes
    ]


def _resolved_cells(lens: HeadlessLens) -> list[str | None]:
    [row] = [row for row in lens.history() if row["channel"] == "selection"]
    return [change["cellId"] for change in row["changes"]]


def _changed(lens: HeadlessLens) -> dict[str, list[str | None]]:
    """The cells each resolved request changed, by request ID."""

    return {
        row["id"]: [change["cellId"] for change in row["changes"]]
        for row in lens.history()
        if row["channel"] != "edit"
    }


def test_a_run_s_change_counts_for_the_request_whose_brief_was_read() -> None:
    lens = headless(SALES)
    unread = lens.select("chart", "Drop the refunds")
    read = lens.select("chart", "Label the axis")
    lens.brief(read)
    lens.notebook.edit("load", "sales = [120, 95]", cause=RUN)

    lens.resolve(unread, summary="Nothing to do.", author=CLAUDE)
    lens.resolve(read, summary="Dropped.", author=CLAUDE)

    assert _changed(lens) == {unread.id: [], read.id: ["load"]}


@pytest.mark.parametrize("together", [True, False], ids=["one agent", "two agents"])
def test_a_run_s_change_counts_for_every_request_whose_dataflow_holds_the_cell(
    together: bool,
) -> None:
    lens = headless(SALES)
    first = lens.select("chart", "Drop the refunds")
    second = lens.select("net", "Halve it")
    unread = lens.select("load", "Are these euros?")
    lens.brief(first)
    lens.brief(second)
    lens.notebook.edit("load", "sales = [120, 95]", cause=Cause(run="run-1"))
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=Cause(run="run-2"))

    if together:
        lens.resolve(first, second, summary="Dropped and halved.", author=CLAUDE)
    else:
        lens.resolve(first, summary="Dropped.", author=CLAUDE)
        lens.resolve(second, summary="Halved.", author="Codex")
    lens.resolve(unread, summary="They are.", author=CLAUDE)

    assert _changed(lens) == {
        first.id: ["load", "net"],
        second.id: ["load", "net"],
        unread.id: [],
    }


def test_a_run_s_change_to_one_request_s_cell_counts_for_that_request() -> None:
    lens = headless(SALES)
    chart = lens.select("chart", "Label the axis")
    net = lens.select("net", "Halve it")
    lens.brief(chart)
    lens.brief(net)
    lens.notebook.edit("chart", "chart = [net]", cause=RUN)

    lens.resolve(net, summary="Nothing to do.", author=CLAUDE)
    lens.resolve(chart, summary="Labeled.", author=CLAUDE)

    assert _changed(lens) == {net.id: [], chart.id: ["chart"]}


def test_a_run_s_change_to_a_cell_no_dataflow_holds_counts_for_every_read_request() -> (
    None
):
    lens = headless((*SALES, ("table", "table = sales", "table")))
    chart = lens.select("chart", "Label the axis")
    net = lens.select("net", "Halve it")
    lens.brief(chart)
    lens.brief(net)
    lens.notebook.edit("table", "table = [net]", cause=RUN)

    lens.resolve(chart, net, summary="Added a table.", author=CLAUDE)

    assert _changed(lens) == {chart.id: ["table"], net.id: ["table"]}


def test_a_request_answers_only_for_the_reversals_in_its_own_dataflow() -> None:
    lens = headless((*SALES, ("table", "table = sales", "table")))
    earlier = lens.open_request("Round it", cells=["table"], requester="Ben")
    lens.notebook.edit("table", "table = [round(x) for x in sales]", cause=RUN)
    lens.resolve(earlier, summary="Rounded.", author=CLAUDE)
    chart = lens.select("chart", "Label the axis")
    table = lens.select("table", "Show it as it was")
    lens.brief(chart)
    lens.brief(table)
    lens.notebook.edit("table", "table = sales", cause=RUN)

    unasked = [row["requestId"] for row in lens.check() if row["code"] == "LR008"]
    lens.resolve(chart, summary="Nothing to do.", author=CLAUDE)

    assert unasked == [table.id]


def test_a_reply_leaves_another_request_s_change_to_that_request() -> None:
    lens = headless((*SALES, ("table", "table = sales", "table")))
    earlier = lens.open_request("Round it", cells=["table"])
    lens.notebook.edit("table", "table = [round(x) for x in sales]", cause=RUN)
    lens.resolve(earlier, summary="Rounded.", author=CLAUDE)
    chart = lens.select("chart", "Label the axis")
    table = lens.select("table", "Sort it")
    lens.brief(chart)
    lens.brief(table)
    lens.notebook.edit("table", "table = sorted(sales)", cause=RUN)

    lens.resolve(chart, summary="Nothing to do.", author=CLAUDE)
    lens._session.delete_selection(
        table.id, expected_revision=lens._session.state.revision
    )

    assert [(edit.serving, _codes(lens, edit)) for edit in _edits(lens)] == [
        ((table.id,), [("table = [round(x) for x in sales]", "table = sorted(sales)")])
    ]


def test_a_run_s_change_counts_for_a_request_that_names_no_cell() -> None:
    lens = headless(SALES)
    chart = lens.select("chart", "Label the axis")
    lens.brief(chart)
    chat = lens.open_request("Tidy the notebook")
    lens.notebook.edit("chart", "chart = [net]", cause=RUN)

    lens.resolve(chart, chat, summary="Labeled.", author=CLAUDE)

    assert _changed(lens) == {chart.id: ["chart"], chat.id: ["chart"]}


def test_a_new_cell_counts_for_every_read_request() -> None:
    lens = headless(SALES)
    chart = lens.select("chart", "Label the axis")
    lens.brief(chart)
    chat = lens.open_request("Tidy the notebook")
    lens.notebook.edit("helper", "helper = 1", cause=RUN)

    lens.resolve(chart, chat, summary="Added a helper.", author=CLAUDE)

    assert _changed(lens) == {chart.id: ["helper"], chat.id: ["helper"]}


def test_a_run_s_change_counts_for_every_request_while_no_brief_was_read() -> None:
    lens = headless(SALES)
    first = lens.select("chart", "Drop the refunds")
    second = lens.select("net", "Halve it")
    assert evaluation.cut(lens, first) is not None
    lens.dataflow(first)
    lens.notebook.edit("load", "sales = [120, 95]", cause=RUN)

    lens.resolve(first, second, summary="Dropped.", author=CLAUDE)

    assert _changed(lens) == {first.id: ["load"], second.id: ["load"]}


def test_a_change_outside_a_run_counts_for_every_request() -> None:
    lens = headless(SALES)
    read = lens.select("chart", "Drop the refunds")
    unread = lens.select("chart", "Label the axis")
    lens.brief(read)
    lens.notebook.edit("load", "sales = [120, 95]")

    lens.resolve(read, unread, summary="Dropped.", author=CLAUDE)

    assert _changed(lens) == {read.id: ["load"], unread.id: ["load"]}


def test_opening_a_chat_request_counts_as_reading_its_brief() -> None:
    lens = headless(SALES)
    selection = lens.select("chart", "Label the axis")
    chat = lens.open_request("Drop the refunds", cells=["net"])
    lens.notebook.edit("load", "sales = [120, 95]", cause=RUN)

    lens.resolve(chat, selection, summary="Dropped.", author=CLAUDE)

    assert _changed(lens) == {chat.id: ["load"], selection.id: []}


def test_a_request_opened_during_the_work_leaves_out_its_changes() -> None:
    lens = headless(SALES)
    first = lens.select("chart", "Halve it")
    lens.brief(first)
    later = lens.select("chart", "Label the axis")
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)

    lens.resolve(first, summary="Halved.", author=CLAUDE)
    lens.brief(later)
    lens.notebook.edit("chart", "chart = [net]", cause=Cause(run="run-2"))
    lens.resolve(later, summary="Labeled.", author=CLAUDE)

    assert _changed(lens) == {first.id: ["net"], later.id: ["chart"]}


def test_a_reply_ends_the_work_its_brief_started() -> None:
    lens = headless(SALES)
    first = lens.select("chart", "Double it")
    lens.brief(first)
    lens.resolve("S1", summary="Nothing to do.", author=CLAUDE)
    lens.reopen(first)
    second = lens.select("net", "Add one")

    with pytest.raises(LensError) as refused:
        lens.resolve("S1", summary="Doubled.", author=CLAUDE)
    lens.notebook.edit("net", "net = sum(sales) + 1", cause=RUN)
    lens.resolve(second, summary="Added one.", author=CLAUDE)

    assert refused.value.code == "revision_conflict"
    assert _changed(lens)[second.id] == ["net"]


def test_a_change_from_the_notebook_file_is_the_file_s_own() -> None:
    lens = _recorded()
    request = lens.select("chart", "Drop the refunds")
    lens.brief(request)
    lens.notebook.edit("load", "sales = [1, 2]", cause=FILE)
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)
    lens.notebook.run()

    lens.resolve(request, summary="Halved.", author=CLAUDE)

    assert _resolved_cells(lens) == ["net"]
    [edit] = _edits(lens)
    assert edit.actor is not None
    assert (edit.actor.kind, edit.run, edit.serving) == ("file", None, ())
    assert [change.cell_id for change in edit.changes] == ["load"]


def test_each_code_run_with_no_open_request_becomes_its_own_edit_line() -> None:
    lens = _recorded()
    lens.notebook.edit("net", "net = sum(sales) - 1", cause=Cause(run="run-1"))
    lens.notebook.edit("chart", "chart = net * 2", cause=Cause(run="run-1"))
    lens.notebook.edit("load", "sales = [1]", cause=Cause(run="run-2"))
    lens.notebook.run()

    assert [
        (edit.actor, edit.run, [change.cell_id for change in edit.changes])
        for edit in _edits(lens)
    ] == [(None, "run-1", ["net", "chart"]), (None, "run-2", ["load"])]


def test_typing_over_many_changes_is_one_edit_line() -> None:
    lens = _recorded()
    for code in ("net = s", "net = su", "net = sum(sales) + 1"):
        lens.notebook.edit("net", code)
    lens.notebook.run()

    [edit] = _edits(lens)

    assert (edit.actor, edit.run) == (None, None)
    assert _codes(lens, edit) == [("net = sum(sales)", "net = sum(sales) + 1")]


def test_a_cell_the_request_changed_first_stays_its_own() -> None:
    lens = _recorded()
    request = lens.select("chart", "Drop the refunds")
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)
    lens.notebook.edit("net", "net = sum(sales) / 3", cause=FILE)
    lens.notebook.run()

    lens.resolve(request, summary="Halved.", author=CLAUDE)

    assert _resolved_cells(lens) == ["net"]
    [edit] = _edits(lens)
    assert _codes(lens, edit) == [("net = sum(sales) / 2", "net = sum(sales) / 3")]


def test_the_resolved_request_names_the_file_that_undid_it_and_when() -> None:
    lens = headless(SALES)
    request = lens.select("chart", "Drop the refunds")
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)
    lens.notebook.run()
    lens.resolve(request, summary="Halved.", author=CLAUDE)
    lens.notebook.edit("net", "net = sum(sales)", cause=FILE)
    lens.notebook.run()

    [entry] = lens.published["requests"]
    [edit] = _edits(lens)

    assert entry["code"] == {"lost": "all", "lostBy": {"kind": "file", "at": edit.at}}
    assert entry["question"] == {"about": "undone"}


def test_causes_that_take_turns_on_one_cell_each_get_their_own_edit_line() -> None:
    lens = _recorded()
    lens.notebook.edit("net", "net = 2", cause=FILE)
    lens.notebook.edit("net", "net = 3", cause=RUN)
    lens.notebook.edit("net", "net = 4", cause=FILE)
    lens.notebook.run()

    assert [
        (edit.actor.kind if edit.actor else None, _codes(lens, edit))
        for edit in _edits(lens)
    ] == [
        ("file", [("net = sum(sales)", "net = 2")]),
        (None, [("net = 2", "net = 3")]),
        ("file", [("net = 3", "net = 4")]),
    ]


def test_a_change_across_a_dropped_stream_has_unknown_provenance() -> None:
    lens = _recorded()
    request = lens.select("chart", "Drop the refunds")
    lens.notebook.drop("the connection dropped")
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)
    lens.notebook.resume()

    lens.resolve(lens.requests[request.id], summary="Nothing to do.", author=CLAUDE)

    assert _resolved_cells(lens) == []
    [edit] = _edits(lens)
    assert (edit.actor, edit.run, edit.serving) == (None, None, ())
    assert _codes(lens, edit) == [("net = sum(sales)", "net = sum(sales) / 2")]


def test_a_change_across_a_dropped_stream_joins_no_other_edit() -> None:
    lens = _recorded()
    lens.notebook.edit("net", "net = sum(sales) - 1")
    lens.notebook.drop("the connection dropped")
    lens.notebook.edit("net", "net = sum(sales) - 2")
    lens.notebook.resume()
    lens.notebook.edit("net", "net = sum(sales) - 3")
    lens.notebook.run()

    assert [_codes(lens, edit) for edit in _edits(lens)] == [
        [("net = sum(sales)", "net = sum(sales) - 1")],
        [("net = sum(sales) - 1", "net = sum(sales) - 2")],
        [("net = sum(sales) - 2", "net = sum(sales) - 3")],
    ]


def test_a_dropped_change_resolved_before_reconnect_has_unknown_provenance() -> None:
    lens = _recorded()
    request = lens.select("chart", "Drop the refunds")
    lens.notebook.drop("the connection dropped")
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)

    lens.resolve(lens.requests[request.id], summary="Nothing to do.", author=CLAUDE)
    lens.notebook.resume()

    assert _resolved_cells(lens) == []
    [edit] = _edits(lens)
    assert (edit.actor, edit.run, edit.serving) == (None, None, ())
    assert _codes(lens, edit) == [("net = sum(sales)", "net = sum(sales) / 2")]


def test_direct_reads_during_a_disconnect_do_not_restore_continuity() -> None:
    lens = _recorded()
    request = lens.select("chart", "Label the chart")
    lens.notebook.drop("disconnected")
    lens.notebook.edit("net", "net = 2")
    lens.open_request("What changed?")
    lens.notebook.edit("net", "net = 3")

    lens.resolve(request, summary="Inspected the chart.")
    lens.notebook.resume()

    assert _resolved_cells(lens) == []
    assert [_codes(lens, edit) for edit in _edits(lens)] == [
        [("net = sum(sales)", "net = 2")],
        [("net = 2", "net = 3")],
    ]


def test_a_gap_on_a_cell_the_request_edited_preserves_the_live_edit_separately() -> (
    None
):
    lens = _recorded()
    request = lens.open_request("Change the total")
    lens.notebook.edit("net", "net = 2", cause=RUN)
    lens.notebook.drop("disconnected")
    lens.notebook.edit("net", "net = 3")
    lens.notebook.resume()
    lens.resolve(request, summary="The total changed again while disconnected.")

    live, gap = _edits(lens)
    assert live.serving == (request.id,)
    assert _codes(lens, live) == [("net = sum(sales)", "net = 2")]
    assert gap.serving == ()
    assert _codes(lens, gap) == [("net = 2", "net = 3")]
    [resolution] = [row for row in lens.history() if row["id"] == request.id]
    assert resolution["channel"] == "chat"
    assert resolution["changes"] == []


def test_an_unresolved_request_leaves_out_the_file_s_edit_after_a_resolution() -> None:
    lens = headless(SALES)
    lens.select("chart", "Label the axis")
    beside = lens.select("net", "Halve it")
    lens.brief(beside)
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)
    lens.resolve(beside, summary="Halved.", author=CLAUDE)
    lens.notebook.edit("net", "net = sum(sales) / 3", cause=FILE)
    lens.notebook.run()

    lens.restart()

    [edit] = _edits(lens)
    assert edit.serving == ()
    assert _codes(lens, edit) == [("net = sum(sales) / 2", "net = sum(sales) / 3")]


def test_a_session_record_holds_no_code_from_cells_nobody_asked_about() -> None:
    lens = headless(SALES)
    lens.notebook.edit("load", 'key = "sk-live-4242"', cause=FILE)
    lens.notebook.run()
    request = lens.open_request("Halve it")
    lens.notebook.edit("net", "net = sum(sales) / 2", cause=RUN)
    lens.resolve(request, summary="Halved.", author=CLAUDE)
    lens.notebook.edit("load", 'key = "sk-live-4343"', cause=FILE)
    lens.notebook.drop("the connection dropped")
    lens.notebook.edit("load", "sales = [1]")
    lens.notebook.resume()
    lens.notebook.run()

    assert lens.journal is not None
    read = lens.journal.read()
    assert read.edits == ()
    assert set(read.codes.values()) == {"net = sum(sales)", "net = sum(sales) / 2"}
