"""An evaluation stores a cut and renders its brief again under a policy."""

from __future__ import annotations

import json
import pathlib
from typing import Any, cast

import pytest
from marimo_lens import files, mount
from marimo_lens.evaluation import Policy, cut, render_brief
from marimo_lens.files import Selection

from tests.support.browser import BrowserLens
from tests.support.files import SALES, kernel_cells, start_kernel


@pytest.fixture
def path(tmp_path: pathlib.Path) -> pathlib.Path:
    notebook = tmp_path / "sales.py"
    notebook.write_text(SALES)
    return notebook


def _brief(path: pathlib.Path, policy: Policy | None = None) -> str:
    stored = cut(files.read(path, Selection(cell="revenue_chart", note="Why the dip?")))
    assert stored is not None
    return render_brief(stored, policy)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"sections": ("trace", "summary")}, "Unknown brief sections"),
        ({"sections": ("trace", "trace")}, "appear once"),
        ({"budget": 0}, "budget must be a positive integer"),
        ({"budget": True}, "budget must be a positive integer"),
    ],
)
def test_a_policy_rejects_unknown_sections_and_numbers_below_one(
    changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        Policy(**changes)


def test_a_policy_shows_its_sections_in_its_order(path: pathlib.Path) -> None:
    brief = _brief(path, Policy(sections=("dataflow", "trace")))

    assert brief.index("Upstream, nearest first") < brief.index("Trace:")
    assert "Part:" not in brief
    assert "Earlier requests" not in brief
    assert "\n\nNext Lens calls:\n" in brief


def test_a_brief_over_its_budget_keeps_sections_by_priority_and_names_the_rest(
    path: pathlib.Path,
) -> None:
    full = _brief(path)
    brief = _brief(path, Policy(budget=len(full) - 60))

    assert len(brief) <= len(full) - 60
    assert "Trace:\n- Cell `" in brief
    assert "Earlier requests on" in brief
    assert "Upstream, nearest first" not in brief
    assert "budget: the part pointed at, the dataflow.]" in brief
    assert brief.endswith(full.rsplit("\n\nNext Lens calls:\n", 1)[1])


def test_cut_holds_the_request_and_its_dataflow_as_json(path: pathlib.Path) -> None:
    lens = files.read(path, Selection(cell="revenue_chart", note="Why the dip?"))

    stored = cut(lens)

    assert stored is not None
    assert json.loads(json.dumps(stored)) == stored
    assert cut(lens, "S1") == cut(lens, lens.requests["S1"]) == stored
    assert stored["request"]["label"] == "S1"
    assert stored["request"]["note"] == "Why the dip?"
    assert stored["request"]["part"] is not None
    assert stored["request"]["part"]["on"] == "output"
    names = {cell["id"]: cell["name"] for cell in stored["cells"]}
    assert [(names[step["id"]], step["distance"]) for step in stored["dataflow"]] == [
        ("revenue_chart", 0),
        ("net", 1),
        ("data", 2),
    ]
    assert stored["earlier"] == []
    assert stored["coverage"] == "complete"
    assert stored["others"] == []


def test_a_lens_briefs_by_the_policy_in_its_project(
    monkeypatch: pytest.MonkeyPatch, path: pathlib.Path
) -> None:
    path.with_name("pyproject.toml").write_text(
        '[tool.marimo-lens.policy]\nsections = ["dataflow"]\n'
    )
    start_kernel(monkeypatch, path)
    chart_id = kernel_cells(path)["revenue_chart"][0]
    lens = mount()
    request = lens.open_request("Why the dip?", cells=[chart_id])

    brief = lens.brief(request)

    assert "Upstream, nearest first" in brief
    assert "Trace:" not in brief


def test_a_cut_stored_as_json_renders_the_brief_its_lens_gave(
    monkeypatch: pytest.MonkeyPatch, path: pathlib.Path
) -> None:
    start_kernel(monkeypatch, path)
    cells = kernel_cells(path)
    lens = BrowserLens()
    lens.resolve(
        lens.open_request("Keep refunds", cells=[cells["net"][0]]), summary="Done."
    )
    request = lens.open_request("Why the dip?", cells=[cells["revenue_chart"][0]])

    stored = json.loads(json.dumps(cut(lens, request)))

    assert render_brief(stored) == lens.brief(request)
    assert "Rule for acting:" in render_brief(stored)
    short = render_brief(stored, Policy(sections=("trace",), budget=2_000))
    assert "Trace:" in short
    assert "Earlier requests" not in short


def test_no_open_request_has_no_cut_to_render(path: pathlib.Path) -> None:
    idle = cut(files.read(path))

    assert idle is None
    with pytest.raises(TypeError, match="cut\\(\\) returns None when no request"):
        render_brief(cast(Any, idle))
    with pytest.raises(TypeError, match="takes a cut that cut\\(\\) returned"):
        render_brief(cast(Any, "{}"))


def test_a_policy_names_each_choice() -> None:
    with pytest.raises(TypeError, match="positional"):
        cast(Any, Policy)(("trace",))
