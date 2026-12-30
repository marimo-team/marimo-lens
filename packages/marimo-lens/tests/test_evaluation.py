"""What Lens hands an agent on each evaluation scenario, against what a correct answer holds."""

from __future__ import annotations

import pytest
from marimo_lens import LensError, evaluation

from tests.support.scenarios import (
    SCENARIOS,
    TRUTHS,
    Team,
    ben_leaves_2012_out,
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


def test_two_requests_at_once_each_answer_for_all_the_changes_made_meanwhile() -> None:
    team = Team()
    ben_leaves_2012_out(team)
    ana = team.kernel("Ana")
    chart = ana.select("chart", "Say on the chart that 2012 is left out.")
    table = ana.select("table", "Show one decimal.")

    ana.brief(chart)
    ana.brief(table)
    team.edit("chart", "chart = plot(df, trend, note=2012)", run="1")
    team.edit("table", "table = df.round(1).to_html()", run="2")
    ana.resolve(ana.requests[table.id], summary="One decimal.", author="Claude Code")
    ana.resolve(ana.requests[chart.id], summary="Marked 2012.", author="Claude Code")

    rows = {row["id"]: row for row in ana.history() if row["channel"] == "selection"}
    assert [
        [change["cellId"] for change in rows[request.id]["changes"]]
        for request in (chart, table)
    ] == [["chart", "table"], ["chart", "table"]]
