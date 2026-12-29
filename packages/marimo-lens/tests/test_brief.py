from __future__ import annotations

import pathlib
from typing import Any

import pytest
from marimo_lens import LensError, evaluation, files, mount
from marimo_lens._compose.headless import HeadlessLens, headless

from tests.support.browser import BrowserLens
from tests.support.factories import png, selection
from tests.support.files import SALES as SALES_FILE
from tests.support.kernel import SALES, FakeNotebook


def _sections(brief: str) -> dict[str, str]:
    return {block.splitlines()[0].split(":")[0]: block for block in brief.split("\n\n")}


def test_brief_starts_with_the_current_selection_and_its_part(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(
        selection(note="Central looks off", output_cell_id="cell-chart"), image=png()
    )

    brief = lens.brief()

    assert brief.startswith(
        "# Request S1 (selection)\n\n"
        "An index of where to look. Read the code of the cells it names.\n\n"
        'Note: "Central looks off"'
    )
    part = _sections(brief)["Part"]
    assert part.startswith("Part: a point on the output of its producing cell")
    assert 'Pointed element: `svg` labeled "Sales by category".' in part
    assert (
        'Image: the analyst\'s view is in lens.requests["S1"].mark.image, '
        "where the analyst pointed at pixel (0, 2) of 2x2." in part
    )


def test_brief_names_the_row_and_column_of_a_selected_table_cell(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    pointed = selection(output_cell_id="cell-chart")
    pointed["domHint"] = {
        "tag": "div",
        "text": "114",
        "context": "West 303 114 10 -62.4",
        "column": "q4",
    }
    lens.put(pointed)

    part = _sections(lens.brief())["Part"]

    assert (
        'Pointed element: `div` labeled "114" in "West 303 114 10 -62.4" '
        'in column "q4".' in part
    )


def test_brief_traces_producing_cells_with_their_state(notebook: FakeNotebook) -> None:
    notebook.mark("cell-chart", stale=True)
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    trace = _sections(lens.brief())["Trace"]

    assert trace == "Trace:\n- Cell `cell-chart`: stale"


def test_brief_reports_a_cell_whose_code_does_not_parse_as_failed(
    notebook: FakeNotebook,
) -> None:
    notebook.set("cell-draft", "total = (")
    lens = BrowserLens()

    lens.open_request("Finish the total", cells=["cell-draft"])
    trace = _sections(lens.brief())["Trace"]

    assert trace == "Trace:\n- Cell `cell-draft`: failed"


def test_brief_reports_a_cell_edited_since_it_ran_as_stale(
    notebook: FakeNotebook,
) -> None:
    notebook.type("cell-net", "net = sales[sales.amount > 10]")
    lens = BrowserLens()

    lens.open_request("Raise the threshold", cells=["cell-net"])
    trace = _sections(lens.brief())["Trace"]

    assert trace == (
        "Trace:\n- Cell `cell-net`: stale\n"
        "- Parents unknown for `cell-net`: neither a current analysis nor the "
        "kernel's graph describes the current code, so the dataflow stops there."
    )


def test_brief_traces_a_markdown_cell_marimo_rendered_at_startup_as_idle(
    notebook: FakeNotebook,
) -> None:
    notebook.set("cell-mo", "import marimo as mo")
    notebook.render_markdown("cell-intro", 'mo.md("## Sales by month")')
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-intro"))

    trace = _sections(lens.brief())["Trace"]

    assert trace == (
        "Trace:\n- Cell `cell-intro`: idle\n"
        "- Parents unknown for `cell-intro`: neither a current analysis nor the "
        "kernel's graph describes the current code, so the dataflow stops there."
    )


def test_brief_names_sources_and_the_render_source_of_a_dom_target(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(dom_selector="#report")
    value = selection(
        target={
            "kind": "dom",
            "cellIds": ["cell-net"],
            "sources": [{"cellId": "cell-net", "selector": "net.total"}],
            "documentId": "document-1",
            "documentPath": "/",
            "domSelector": "#report",
        },
    )
    value["description"] = {
        "label": "Net revenue",
        "renderSource": {"path": "views/report.tsx", "line": 12, "symbol": "Total"},
    }
    lens.put(value)

    trace = _sections(lens.brief())["Trace"]

    assert "- Cell `cell-net` (defines net): idle" in trace
    assert "- Source: cell `cell-net` (defines net), value net.total" in trace
    assert "- Render source: views/report.tsx:12 (Total)" in trace


def test_brief_lists_earlier_requests_newest_first_with_status_and_standing(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(
        selection(
            selection_id="s1",
            label="S1",
            note="Drop refunds",
            output_cell_id="cell-chart",
        )
    )
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.put(
        selection(
            selection_id="s2",
            label="S2",
            note="Show everything",
            output_cell_id="cell-chart",
        )
    )
    notebook.set("cell-net", SALES["cell-net"])
    lens.resolve(lens.requests["s2"], summary="Done.")
    lens.put(
        selection(
            selection_id="s3",
            label="S3",
            note="Central looks off",
            output_cell_id="cell-chart",
        )
    )

    earlier = _sections(lens.brief())[
        "Earlier requests on these cells and upstream, those that feed this request first"
    ]
    lines = earlier.splitlines()[1:]

    assert lines[0].startswith("- S2 (selection, ")
    assert ", by Analyst, resolved by Agent, standing unset)" in lines[0]
    assert lines[0].endswith(
        '"Show everything": present on `cell-net` (defines net) (upstream) '
        "(rule: the asker's own, change it if they ask)"
    )
    assert lines[1].endswith(
        '"Drop refunds": removed on `cell-net` (defines net) (upstream) by S2 '
        "(rule: leave it, name it)"
    )
    assert lines[2].startswith(
        "Present, removed, and rewritten say what the code shows now"
    )


def test_brief_lists_the_changes_that_feed_the_request_before_newer_ones_elsewhere(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", note="Drop refunds"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    # Later requests point at the chart and change cells it does not read.
    for index in range(2, 5):
        lens.put(
            selection(
                selection_id=f"s{index}",
                label=f"S{index}",
                output_cell_id="cell-chart",
            )
        )
        notebook.set(f"cell-check-{index}", f"check_{index} = {index}")
        lens.resolve(lens.requests[f"s{index}"], summary="Done.")
    lens.open_request("Why does Central look off?", cells=["cell-chart"])

    earlier = _sections(lens.brief())[
        "Earlier requests on these cells and upstream, those that feed this request first"
    ]
    rows = earlier.splitlines()[1:-2]

    assert rows[0].startswith("- S1 (selection, ")
    assert rows[0].endswith(
        '"Drop refunds": present on `cell-net` (defines net) (upstream) '
        "(rule: the asker's own, change it if they ask)"
    )
    assert [row.split(" ")[1] for row in rows[1:]] == ["S4", "S3", "S2"]
    assert all(
        row.endswith(
            "(unrelated), detached (rule: the asker's own, change it if they ask)"
        )
        for row in rows[1:]
    )


def test_brief_names_the_cells_the_removing_request_also_changed(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    # A refactor moves the filter's logic into a function cell and drops it.
    lens.put(selection(selection_id="s2", label="S2", output_cell_id="cell-chart"))
    notebook.set(
        "cell-helper", "def net_of(sales):\n    return sales[sales.amount > 0]"
    )
    notebook.set("cell-net", "net = net_of(sales)")
    lens.resolve(lens.requests["s2"], summary="Done.")
    lens.put(selection(selection_id="s3", label="S3", output_cell_id="cell-chart"))

    earlier = _sections(lens.brief())[
        "Earlier requests on these cells and upstream, those that feed this request first"
    ]

    assert earlier.splitlines()[2].endswith(
        "rewritten on `cell-net` (defines net) (upstream) by S2, which also changed "
        "`cell-helper` (defines net_of) (rule: leave it, name it)"
    )


def test_brief_names_an_unrecorded_edit_that_removed_a_change(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    notebook.set("cell-net", SALES["cell-net"])
    lens.open_request("Check the chart", cells=["cell-chart"])

    earlier = _sections(lens.brief())[
        "Earlier requests on these cells and upstream, those that feed this request first"
    ]

    [edit] = [row for row in lens.history() if row["channel"] == "edit"]
    [row] = [line for line in earlier.splitlines() if line.startswith("- S1 ")]
    assert row.endswith(
        f"removed on `cell-net` (defines net) (upstream) by {edit['id']}, an edit "
        "outside any resolved request (rule: ask to restore only if you edit it)"
    )


def test_brief_says_when_lens_cannot_locate_a_changed_cell(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    cells = {"cell-chart": 'print("chart")', "cell-note": 'print("old")'}
    notebook = FakeNotebook(monkeypatch, tmp_path / "sales.py", cells)
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-chart"))
    notebook.set("cell-note", 'print("new")')
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.close()
    # After a restart, two cells could continue the changed one.
    FakeNotebook(
        monkeypatch,
        tmp_path / "sales.py",
        {"chart": 'print("chart")', "a": 'print("new")', "b": 'print("new")'},
    )
    lens = BrowserLens()
    lens.open_request("Explain the chart", cells=["chart"])

    brief = lens.brief()

    assert "unknown on a cell Lens cannot locate" in brief
    assert "deleted" not in brief


def test_brief_follows_a_cell_whose_code_does_not_parse(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", output_cell_id="cell-net"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.open_request("Check the filter", cells=["cell-net"])
    notebook.set("cell-net", "net = sales[")

    sections = _sections(lens.brief())

    assert sections["Trace"] == "Trace:\n- Cell `cell-net`: failed"
    assert (
        "S1"
        in sections[
            "Earlier requests on these cells and upstream, those that feed this request first"
        ]
    )


def test_brief_describes_a_chat_request_when_no_selection_is_current(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    request = lens.open_request("Add a legend", cells=["cell-chart"])

    brief = lens.brief()

    assert brief.startswith(
        f"# Request {request.id} (chat)\n\n"
        "An index of where to look. Read the code of the cells it names.\n\n"
        'Note: "Add a legend"'
    )
    assert "Part: none. A chat request points at no output." in brief
    assert "- Cell `cell-chart`: idle" in brief


def test_brief_describes_the_request_it_is_given_while_another_is_current(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Central looks off", output_cell_id="cell-chart"))
    chat = lens.open_request("Add a legend", cells=["cell-chart"])

    brief = lens.brief(lens.requests["S1"])

    assert lens.current is not None and lens.current.id == chat.id
    assert brief.startswith(
        "# Request S1 (selection)\n\n"
        "An index of where to look. Read the code of the cells it names.\n\n"
        'Note: "Central looks off"'
    )
    assert _sections(brief)["Other open requests"].splitlines()[1:] == [
        f'- {chat.id} (chat) "Add a legend"'
    ]


def test_brief_of_a_resolved_request_names_it_not_found(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    request = lens.open_request("Add a legend", cells=["cell-chart"])
    lens.resolve(request, summary="Done.")

    with pytest.raises(LensError) as raised:
        lens.brief(request)

    assert raised.value.code == "request_not_found"


@pytest.mark.parametrize("channel", ["selection", "chat"])
def test_brief_names_the_history_call_of_the_request(
    notebook: FakeNotebook, channel: str
) -> None:
    lens = BrowserLens()
    if channel == "selection":
        lens.put(selection(output_cell_id="cell-chart"))
    else:
        lens.open_request("Explain the dip", cells=["cell-net", "cell-chart"])

    current = lens.current
    assert current is not None
    key = current.label or current.id

    next_calls = _sections(lens.brief())["Next Lens calls"]

    assert f'lens.history(lens.requests["{key}"])' in next_calls


def test_a_chat_request_without_cells_meets_every_recorded_request(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", note="Drop refunds"))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.open_request("Why does Central look off?")

    sections = _sections(lens.brief())

    earlier = sections[
        "Earlier requests in this notebook, those that feed this request first"
    ]
    assert '"Drop refunds": present on `cell-net` (defines net)' in earlier
    assert "- lens.history(): every recorded request" in sections["Next Lens calls"]


def test_brief_follows_the_newest_request_and_lists_the_other_open_ones(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    from marimo_lens._core.services import session

    # Every request opens within one clock tick, as on Windows' coarse clock.
    monkeypatch.setattr(session, "utcnow", lambda: "2026-07-14T12:00:00+00:00")
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", label="S1", note="Too high"))
    chat = lens.open_request("Add a legend", cells=["cell-chart"])
    newer_chat = lens.brief()
    lens.put(selection(selection_id="s2", label="S2", note="Too low"))

    others = _sections(lens.brief())["Other open requests"]

    assert newer_chat.startswith(f"# Request {chat.id} (chat)")
    assert others.splitlines()[1:] == [
        '- S1 (selection) "Too high"',
        f'- {chat.id} (chat) "Add a legend"',
    ]


def test_brief_reads_the_state_of_a_chat_cell_past_the_cell_bound(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    FakeNotebook(
        monkeypatch,
        tmp_path / "large.py",
        {f"cell-{index}": f"x{index} = {index}" for index in range(1_001)},
    )
    lens = BrowserLens()
    lens.open_request("Explain", cells=["cell-1000"])

    trace = _sections(lens.brief())["Trace"]

    assert trace == "Trace:\n- Cell `cell-1000` (defines x1000): idle"


def test_brief_without_a_runtime_says_so() -> None:
    lens = mount()
    lens.open_request("Explain the dip")

    brief = lens.brief()

    assert "- Lens could not read the notebook: not running in a marimo kernel" in brief
    lens.close()


def test_brief_holds_no_code_or_values_and_stays_in_its_budget(
    notebook: FakeNotebook,
) -> None:
    secret = "token = 'do-not-share'"
    notebook.set("cell-data", secret)
    lens = BrowserLens()
    lens.put(selection(note="x" * 4_000, output_cell_id="cell-chart"))
    for index in range(16):
        lens.open_request(f"Request {index} " + "y" * 3_000)

    brief = lens.brief()

    assert len(brief) <= 4_000
    assert "do-not-share" not in brief
    assert "chart(net)" not in brief


def test_a_brief_over_budget_names_the_sections_it_left_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    cells = {f"{'c' * 120}{index:02d}": f"x{index} = {index}" for index in range(16)}
    FakeNotebook(monkeypatch, tmp_path / "wide.py", cells)
    lens = BrowserLens()
    for index in range(8):
        lens.open_request(f"Earlier question {index} " + "z" * 200)
    request = lens.open_request("y" * 4_000, cells=list(cells))

    brief = lens.brief()

    assert len(brief) <= 4_000
    assert "[Left out to fit the 4,000-character budget: " in brief
    assert brief.endswith(
        f'lens.resolve("{request.id}", summary=...), '
        "with a summary of at most 240 characters."
    )


def test_a_brief_with_wide_unicode_cell_ids_stays_in_its_budget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    cells = {f"{chr(0x1D49C) * 60}{index:02d}": f"x{index} = 1" for index in range(16)}
    FakeNotebook(monkeypatch, tmp_path / "wide.py", cells)
    lens = BrowserLens()
    request = lens.open_request("y" * 4_000, cells=list(cells))

    brief = lens.brief()

    assert len(brief) <= 4_000
    assert (
        f'lens.history(lens.requests["{request.id}"])'
        in brief.split("Next Lens calls:")[1]
    )


def _on_chart(selection_id: str, label: str, note: str, chart: int) -> dict[str, Any]:
    """A selection on one of the two charts `cell-chart` renders side by side."""

    pointed = selection(
        selection_id=selection_id, label=label, note=note, output_cell_id="cell-chart"
    )
    pointed["anchor"] = {
        "kind": "point",
        "x": 0.25 + 0.5 * (chart - 1),
        "y": 0.5,
        "frame": {
            "path": f"div:nth-of-type({chart}) > canvas",
            "bounds": {"x": 0.5 * (chart - 1), "y": 0.0, "width": 0.5, "height": 1.0},
        },
    }
    return pointed


def test_brief_leads_with_requests_on_the_same_chart_of_a_cell_that_renders_two(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(_on_chart("s1", "S1", "Drop refunds here", chart=2))
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.put(_on_chart("s2", "S2", "Log scale", chart=1))
    notebook.set("cell-chart", "chart(net, log=True)")
    lens.resolve(lens.requests["s2"], summary="Done.")
    lens.put(_on_chart("s3", "S3", "Why is Central low?", chart=2))

    brief = _sections(lens.brief())

    assert "Element: `div:nth-of-type(2) > canvas` in the output." in brief["Part"]
    rows = brief[
        "Earlier requests on these cells and upstream, those on this part first, "
        "then those that feed this request"
    ].splitlines()[1:-2]
    assert rows[0].startswith("- S1 (selection, ")
    assert rows[1].startswith("- S2 (selection, ")
    assert (
        "on another part, `div:nth-of-type(1) > canvas`: present on `cell-chart`"
        in rows[1]
    )
    assert "another part" not in rows[0]


def test_history_rows_keep_the_part_each_selection_pointed_at(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(_on_chart("s1", "S1", "Log scale", chart=1))
    notebook.set("cell-chart", "chart(net, log=True)")
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.open_request("Check the totals", cells=["cell-chart"])
    notebook.set("cell-net", "net = sales")
    current = lens.requests.current
    assert current is not None
    lens.resolve(current, summary="Done.")

    first, second = [row for row in lens.history() if row["channel"] != "edit"]

    assert first["part"] == {
        "on": "output",
        "values": [None],
        "output": None,
        "id": None,
        "document": "/",
        "view": None,
        "source": None,
        "hostPage": False,
        "selector": None,
        "element": "div:nth-of-type(1) > canvas",
        "text": None,
        "at": [0.25, 0.5],
    }
    assert second["part"] is None


def test_brief_names_a_cell_that_changes_an_object_the_request_reads_in_place(
    notebook: FakeNotebook,
) -> None:
    notebook.set("cell-tweak", "sales['amount'] = sales['amount'] * 2")
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    upstream = _sections(lens.brief())["Upstream, nearest first (2 cells in all)"]
    flow = lens.dataflow(lens.requests["S1"])

    assert (
        "- Outside the graph: `cell-tweak` may change `sales` in place, so it may run "
        "before or after these cells." in upstream.splitlines()
    )
    assert "- Outside the graph: `cell-tweak` may change `sales` in place" in flow


def test_a_brief_on_a_partly_read_record_says_older_requests_may_be_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    from marimo_lens._adapters.files import record_file

    path = tmp_path / "sales.py"
    FakeNotebook(monkeypatch, path, dict(SALES))
    lens = BrowserLens()
    for index in range(3):
        lens.resolve(lens.open_request(f"Request {index}"), summary="Done.")
    path.write_text(SALES_FILE)
    monkeypatch.setattr(record_file, "MAX_READ_BYTES", 700)

    read = files.read(path, files.ChatRequest("Why did the total change?"))
    cut = evaluation.cut(read)

    assert cut is not None
    assert cut["coverage"] == "partial"
    assert "older requests may be missing" in read.brief()


HAND_EDITED = (
    ("load", "sales = load()"),
    ("net", "net = sales"),
    ("chart", "chart(net)"),
)


def _after_hand_edits(edits: int, *, last: str) -> HeadlessLens:
    """A Lens whose record holds one request on `net`, which the analyst then edited `edits` times."""

    lens = headless(HAND_EDITED)
    request = lens.open_request("Drop the refunds", cells=["net"])
    lens.notebook.edit("net", "net = drop_refunds(sales)")
    lens.resolve(request, summary="Refunds are out.")
    for number in range(edits):
        code = last if number == edits - 1 else f"net = sales.head({number})"
        lens.notebook.edit("net", code)
        lens.notebook.run()
    lens.select("chart", "Why is the bar short?")
    return lens


def test_hand_edits_leave_the_brief_as_it_was() -> None:
    untouched = _after_hand_edits(0, last="")
    edited = _after_hand_edits(20, last="net = drop_refunds(sales)")

    assert len(edited.history()) == 21
    assert edited.brief() == untouched.brief()
    assert edited.dataflow() == untouched.dataflow()


def test_the_brief_says_a_change_was_edited_and_keeps_its_code_out() -> None:
    lens = headless([("c", "x = 1"), ("d", "y = x")])
    keep_large = lens.open_request("Keep the large ones", cells=["c"])
    lens.notebook.edit("c", "x = [v for v in rows if v > 5]")
    lens.resolve(keep_large, summary="Filtered.")
    lens.notebook.edit("c", "x = [v for v in rows if v > 50]")
    lens.notebook.run()
    lens.open_request("Explain x", cells=["c"])

    brief = lens.brief()

    assert "unknown on `c` (defines x), edited by" in brief
    assert "v > 5" not in brief
    [row] = [row for row in lens.history("c") if row["channel"] != "edit"]
    [statement] = [s for s in row["changes"][0]["statements"] if s["change"] == "added"]
    assert statement["now"] == "edited"
    assert "v > 50" in (statement["editedTo"] or "")


def test_the_brief_names_an_edit_only_as_what_undid_a_change() -> None:
    lens = _after_hand_edits(3, last="net = sales")

    [request, first, *_] = lens.history()
    cut = evaluation.cut(lens)
    assert cut is not None

    assert first["channel"] == "edit"
    assert [row["id"] for row in cut["earlier"]] == [request["id"]]
    [row] = [line for line in lens.brief().splitlines() if "edit-" in line]
    assert row.startswith(f"- {request['id']}")
    assert (
        f"on `net` (defines net) (upstream) by {first['id']}, an edit outside any "
        "resolved request (rule: ask to restore only if you edit it)"
    ) in row


def test_a_live_lens_names_no_file_lines_it_cannot_know(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    assert "lines" not in lens.dataflow()
    assert "with the names it defines and reads" in lens.brief()
    assert "with its lines" not in lens.brief()
    lens.close()
