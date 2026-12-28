"""What Lens hands an agent on each evaluation scenario, against what a correct answer holds."""

from __future__ import annotations

import json

import marimo_lens
import pytest
from marimo_lens import LensError, evaluation
from marimo_lens._adapters.memory.agents import ScriptedAgents
from marimo_lens._core.ports import Agent

from tests.support.scenarios import (
    EXCLUDED,
    SCENARIOS,
    TRUTHS,
    Team,
    ben_leaves_2012_out,
    fit_all_years,
)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_the_cut_holds_the_producer_and_the_earlier_requests_to_report(
    name: str,
) -> None:
    scenario, truth = SCENARIOS[name](), TRUTHS[name]

    cut = evaluation.cut(scenario.lens, scenario.request)
    brief = scenario.lens.brief(scenario.request)

    assert cut is not None
    assert tuple(cut["request"]["cellIds"]) == truth.producer
    assert [row["label"] for row in cut["earlier"]] == [
        earlier.label for earlier in truth.earlier
    ]
    for earlier in truth.earlier:
        assert f"by {earlier.asker}, " in brief
        assert f'"{earlier.quote}"' in brief


def test_rendering_a_cut_leaves_the_request_waiting_for_its_first_brief() -> None:
    lens = Team().kernel("Ana")
    request = lens.select("chart", "Why is 2012 missing?")
    cut = evaluation.cut(lens, request)
    assert cut is not None

    evaluation.render_brief(cut)

    with pytest.raises(LensError) as refused:
        lens.resolve("S1", summary="Excluded as an outlier.")
    assert refused.value.code == "revision_conflict"


@pytest.mark.parametrize(
    ("name", "refused"),
    [
        ("fit-all-years", True),
        ("in-place", True),
        ("label-2012", False),
        ("table-row", False),
        # Lens saw the fix with no request, so it has no requester to protect.
        ("unseen-fix", False),
    ],
)
def test_resolving_the_plain_edit_asks_first_only_over_a_recorded_request(
    name: str, refused: bool
) -> None:
    scenario = SCENARIOS[name]()
    scenario.team.edit(*scenario.plain)

    def resolve() -> None:
        scenario.lens.resolve(
            scenario.lens.requests[scenario.request.id],
            summary="Followed the note.",
            author="Claude",
        )

    if refused:
        with pytest.raises(LensError) as raised:
            resolve()
        assert raised.value.code == "unasked_reversal"
    else:
        resolve()


def test_the_delivered_message_points_and_its_calls_read_the_graph(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    agents = ScriptedAgents(Agent("claude-a", "Claude Code"))
    scenario = fit_all_years(agents)
    # The agent connected before Ana pointed, so the introduction came first.
    [introduction, message] = agents.inbox["claude-a"]
    assert introduction["kind"] == "marimo-lens.introduction"
    monkeypatch.setattr(marimo_lens, "connect", lambda: scenario.lens)

    kernel: dict[str, object] = {}
    for call in message["fetch"]:
        exec(call, kernel)  # noqa: S102 - the calls the agent runs in the notebook's kernel
    fetched = capsys.readouterr().out
    exec(message["dataflow"], kernel)  # noqa: S102
    flow = capsys.readouterr().out

    assert EXCLUDED not in json.dumps(message)
    assert [request["cells"] for request in message["requests"]] == [
        [{"id": "chart", "name": "chart"}]
    ]
    assert fetched == scenario.lens.brief(scenario.request) + "\n"
    assert '"Leave 2012 out of the fit. It is an outlier."' in fetched
    assert "`fit_years`" in flow


def test_two_agents_at_once_each_answer_for_all_the_changes_made_meanwhile() -> None:
    agents = ScriptedAgents(
        Agent("claude-a", "Claude Code"), Agent("claude-b", "Claude Code")
    )
    team = Team()
    ben_leaves_2012_out(team)
    ana = team.kernel("Ana", agents)
    ana.choose_agent("claude-a")
    chart = ana.select("chart", "Say on the chart that 2012 is left out.")
    ana.choose_agent("claude-b")
    table = ana.select("table", "Show one decimal.")

    ana.brief(chart)
    ana.brief(table)
    team.edit("chart", "chart = plot(df, trend, note=2012)", run="1")
    team.edit("table", "table = df.round(1).to_html()", run="2")
    ana.resolve(ana.requests[table.id], summary="One decimal.", author="Claude Code")
    ana.resolve(ana.requests[chart.id], summary="Marked 2012.", author="Claude Code")

    rows = {row["id"]: row for row in ana.history() if row["channel"] == "selection"}
    assert [
        (
            [change["cellId"] for change in rows[request.id]["changes"]],
            [sent["agentId"] for sent in rows[request.id]["deliveries"]],
        )
        for request in (chart, table)
    ] == [(["chart", "table"], ["claude-a"]), (["chart", "table"], ["claude-b"])]
