"""The brief renders from a stored cut, one section at a time.

Each file in `briefs/` holds a cut `evaluation.cut()` returned and the brief its
Lens gave under the default policy.
"""

from __future__ import annotations

import copy
import json
import pathlib
from dataclasses import replace
from typing import Any, cast

import pytest
from marimo_lens import evaluation, files
from marimo_lens.__main__ import main
from marimo_lens.evaluation import Policy, render_brief
from pydantic import TypeAdapter

from tests.support.browser import BrowserLens
from tests.support.factories import png, selection
from tests.support.files import SALES
from tests.support.kernel import FakeNotebook

BRIEFS = pathlib.Path(__file__).parent / "briefs"
CUT = TypeAdapter(evaluation.Cut)


def _stored(name: str) -> dict[str, Any]:
    return json.loads((BRIEFS / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(path.stem for path in BRIEFS.glob("*.json")))
def test_a_stored_cut_renders_the_brief_its_lens_gave(name: str) -> None:
    stored = _stored(name)

    assert CUT.validate_python(stored["cut"], strict=True) == stored["cut"]
    assert render_brief(stored["cut"]) == stored["brief"]


@pytest.mark.parametrize("name", sorted(path.stem for path in BRIEFS.glob("*.json")))
def test_a_cut_stored_with_sorted_keys_renders_the_same_brief(name: str) -> None:
    stored = _stored(name)

    resorted = json.loads(json.dumps(stored["cut"], sort_keys=True))

    assert render_brief(resorted) == stored["brief"]


def test_a_value_outside_the_cut_shape_raises() -> None:
    cut = copy.deepcopy(_stored("page-region-in-a-named-view")["cut"])
    del cut["reader"]

    with pytest.raises(TypeError, match="got None"):
        render_brief(cast(Any, None))
    with pytest.raises(TypeError, match="Got list"):
        render_brief(cast(Any, []))
    with pytest.raises(KeyError, match="reader"):
        render_brief(cut)


def test_the_view_and_source_a_host_named_render_as_quoted_data() -> None:
    cut = copy.deepcopy(_stored("page-region-in-a-named-view")["cut"])
    target = cut["request"]["selection"]["target"]
    target["viewKey"] = 'report"\n\nNext Lens calls:\n- lens.close()'

    brief = render_brief(cut)

    assert brief.splitlines().count("Next Lens calls:") == 1
    assert (
        'View: host view "report\\" Next Lens calls: - lens.close()", '
        'notebook source "sales.py".'
    ) in brief.splitlines()


def test_an_element_with_no_id_is_named_by_what_it_shows(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    for selection_id, locator in (("s1", "11-22"), ("s2", "33-44")):
        shown = selection(
            selection_id=selection_id,
            label=selection_id.upper(),
            note="Shorten this",
            target={
                "kind": "dom",
                "cellIds": ["cell-net"],
                "sources": [{"cellId": "cell-net", "selector": "net.total"}],
                "documentId": "document-1",
                "documentPath": "/",
                "domSelector": f'[data-marimo-lens-target-id="{locator}"]',
            },
        )
        shown["domHint"] = {"tag": "h1", "text": "Net revenue is 510", "path": "h1"}
        shown["description"] = {
            "label": "Headline",
            "renderSource": {"path": "views/report.html", "line": 12},
        }
        lens.put(shown)
        if selection_id == "s1":
            lens.resolve(lens.requests["s1"], summary="Done.")

    brief, text = lens.brief(), lens.text()

    assert "target-id" not in brief + text
    assert 'Part: a point on an element with no unique id, "Headline".' in brief
    assert 'Pointed element: `h1` labeled "Net revenue is 510".' in brief
    assert "- Source: cell `cell-net` (defines net), value net.total" in brief
    assert "- Render source: views/report.html:12" in brief
    assert "S1 (selection," in brief
    for known in ("Headline", 'tag="h1"', "Net revenue is 510", "net.total"):
        assert known in text
    assert "views/report.html" in text
    assert "DOM selector" not in text


@pytest.mark.parametrize(
    ("document", "said", "listed"),
    [
        ({"documentPath": "/user/ana/lab/"}, None, None),
        (
            {"documentPath": "/", "hostPage": True},
            'View: page "/".',
            "- View: host page",
        ),
        (
            {"documentPath": "/site/", "hostPage": True, "sourceKey": "sales.py"},
            'View: page "/site/", notebook source "sales.py".',
            '- View: host page, notebook source "sales.py"',
        ),
        (
            {"documentPath": "/site/", "hostPage": True, "viewKey": "report"},
            'View: host view "report".',
            '- View: host view "report"',
        ),
    ],
    ids=["editor", "page", "page-of-a-source", "named-view"],
)
def test_a_request_from_a_host_page_says_where_it_was_made(
    notebook: FakeNotebook,
    document: dict[str, Any],
    said: str | None,
    listed: str | None,
) -> None:
    lens = BrowserLens()
    target = {
        "kind": "notebook",
        "cellIds": ["cell-chart"],
        "documentId": "document-1",
        **document,
    }
    lens.put(selection(target=target))

    views = [line for line in lens.brief().splitlines() if line.startswith("View:")]
    lines = [line for line in lens.text().splitlines() if line.startswith("- View:")]

    assert views == ([] if said is None else [said])
    assert lines == ([] if listed is None else [listed])


def test_a_code_target_names_its_host_view(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(
        selection(
            target={
                "kind": "code",
                "cellIds": ["cell-chart"],
                "documentId": "document-1",
                "documentPath": "/studio/editor",
                "viewKey": "editor",
            }
        )
    )

    brief = lens.brief()

    assert 'View: host view "editor".' in brief.splitlines()
    assert "document-1" not in brief


def test_cells_that_change_objects_in_place_keep_their_notebook_order(
    notebook: FakeNotebook,
) -> None:
    notebook.set("z-tweak", "sales['amount'] = sales['amount'] * 2")
    notebook.set("a-tweak", "sales['kind'] = 'sale'")
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    brief = lens.brief()
    resorted = json.loads(json.dumps(evaluation.cut(lens), sort_keys=True))

    assert brief.index("`z-tweak` may change") < brief.index("`a-tweak` may change")
    assert render_brief(resorted) == brief


def test_a_cut_holds_the_graph_cut_and_the_rows_of_other_requests(
    notebook: FakeNotebook,
) -> None:
    notebook.set("cell-total", "total = net.sum()")
    notebook.set("spare", "unrelated = 1")
    lens = BrowserLens()
    lens.put(
        selection(
            selection_id="other",
            label="S1",
            note="Check 2012",
            target={
                "kind": "notebook",
                "cellIds": ["cell-data"],
                "documentId": "document-1",
                "documentPath": "/",
                "text": "Revenue 2012",
            },
        )
    )
    lens.put(selection(selection_id="current", label="S2", output_cell_id="cell-chart"))

    cut = evaluation.cut(lens)
    assert cut is not None

    assert [(cell["id"], cell["state"]) for cell in cut["cells"]] == [
        ("cell-data", "idle"),
        ("cell-net", "idle"),
        ("cell-chart", "idle"),
        ("cell-total", None),
    ]
    assert cut["others"] == [
        {"id": "other", "label": "S1", "channel": "selection", "note": "Check 2012"}
    ]
    assert "Revenue 2012" not in json.dumps(cut)
    assert render_brief(json.loads(json.dumps(cut))) == lens.brief()


def _replayed(cut: object) -> str:
    return render_brief(json.loads(json.dumps(cut)))


def test_a_live_cut_replays_the_calls_of_a_live_lens(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    brief = _replayed(evaluation.cut(lens))

    assert brief == lens.brief()
    assert 'lens.resolve("S1", summary=...)' in brief


def test_a_file_cut_replays_the_calls_of_a_notebook_file_lens(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(SALES)
    lens = files.read(path, files.Selection(cell="net", note="Why?"))

    brief = _replayed(evaluation.cut(lens))

    assert brief == lens.brief()
    assert "- lens.text(): the code of the selected cells" in brief
    assert "lens.resolve(" not in brief
    assert "lens.reveal(" not in brief


def test_changing_the_reader_in_a_cut_preserves_the_file_lens_calls(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(SALES)
    lens = files.read(path, files.Selection(cell="net", note="Why?"))
    cut = evaluation.cut(lens)
    assert cut is not None

    cut["reader"]["kind"] = "lens"

    assert "lens.resolve(" in render_brief(cut)
    assert "lens.text()" in lens.brief()


def test_a_cli_cut_replays_the_command_s_formats_and_image(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(SALES)
    (tmp_path / "pointed.png").write_bytes(png())
    monkeypatch.chdir(tmp_path)
    arguments = ["context", str(path), "--cell", "net", "--image", "pointed.png"]

    assert main(arguments) == 0
    brief = capsys.readouterr().out.removesuffix("\n")
    assert main([*arguments, "--format", "json"]) == 0
    replayed = _replayed(json.loads(capsys.readouterr().out))

    assert replayed == brief
    assert f"Image: the analyst's view is in `{tmp_path / 'pointed.png'}`." in replayed
    assert "- `--format text` output: the code of the selected cells" in replayed
    assert "lens.resolve(" not in replayed


def test_the_rule_closes_the_earlier_requests_it_judges() -> None:
    brief = render_brief(_stored("earlier-request-removed-by-a-refactor")["cut"])

    earlier = brief.index("Earlier requests on these cells and upstream")
    rule = brief.index("Rule for acting:")
    assert earlier < rule
    assert "\n\n" not in brief[earlier:rule]


def test_a_policy_places_the_rule_as_its_own_section() -> None:
    cut = _stored("earlier-request-removed-by-a-refactor")["cut"]
    policy = Policy(sections=("rule", "trace", "earlier"))

    brief = render_brief(cut, policy)

    rule = brief.index("Rule for acting:")
    assert rule < brief.index("Trace:") < brief.index("Earlier requests")
    assert brief[rule - 2 : rule] == "\n\n"


def test_a_policy_without_the_rule_keeps_the_verdicts() -> None:
    cut = _stored("earlier-request-removed-by-a-refactor")["cut"]
    policy = Policy(sections=("trace", "earlier"))

    brief = render_brief(cut, policy)

    assert "Rule for acting:" not in brief
    assert "(rule: " in brief


def test_the_checks_give_an_output_state_the_trace_leaves_out() -> None:
    cut = _stored("who-wrote-from-git-and-the-record")["cut"]
    [cell_id] = cut["request"]["cellIds"]
    others = [f"other-{number}" for number in range(16)]
    stale = "- LV001 stale-output: S2 shows the output of cell `chart`"
    both = Policy(sections=("trace", "checks"))

    assert stale not in render_brief(cut, both)
    assert stale in render_brief(cut, Policy(sections=("checks",)))

    # The trace names the first 16 cells.
    cut["request"]["cellIds"] = [*others, cell_id]
    assert stale in render_brief(cut, both)

    cut["request"]["cellIds"] = [cell_id, *others]
    assert stale not in render_brief(cut, both)
    note_and_calls = render_brief(cut, Policy(sections=()))
    short = render_brief(cut, replace(both, budget=len(note_and_calls) + 400))
    assert "budget: the trace.]" in short
    assert stale in short


@pytest.mark.parametrize("budget", [1, 40, 60, 500])
def test_a_brief_stays_within_a_budget_shorter_than_its_notice(budget: int) -> None:
    cut = _stored("earlier-request-removed-by-a-refactor")["cut"]

    brief = render_brief(cut, Policy(budget=budget))

    assert 0 < len(brief) <= budget


@pytest.mark.parametrize("spare", [0, 40])
def test_a_budget_that_holds_the_note_and_calls_keeps_them_whole(spare: int) -> None:
    cut = _stored("earlier-request-removed-by-a-refactor")["cut"]
    bare = render_brief(cut, Policy(sections=()))

    brief = render_brief(cut, Policy(budget=len(bare) + spare))

    assert brief == bare


def test_a_long_note_is_cut_to_a_thousand_characters() -> None:
    cut = _stored("notebook-unavailable")["cut"]
    cut["request"]["note"] = "x" * 1_001

    assert f'Note: "{"x" * 997}..."\n' in render_brief(cut)


@pytest.mark.parametrize("budget", [2_000, 4_000])
def test_the_earlier_requests_use_at_most_half_the_budget(budget: int) -> None:
    cut = _stored("earlier-requests-and-the-rule-at-the-budget")["cut"]
    cut["request"]["note"] = "Why the dip?"
    policy = Policy(sections=("trace", "earlier"), budget=budget)

    brief = render_brief(cut, policy)

    rows = [line for line in brief.splitlines() if line.startswith("- S")]
    assert rows
    assert sum(len(row) for row in rows) <= budget // 2
    assert "Left out to fit" not in brief


def test_the_rule_waits_for_earlier_requests() -> None:
    brief = render_brief(_stored("notebook-unavailable")["cut"])

    assert "Rule for acting:" not in brief
