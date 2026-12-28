"""The scenario runner prints each record line a use case wrote."""

from __future__ import annotations

import json

import pytest
from marimo_lens.dev import SCENARIOS, main


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_a_scenario_prints_the_record_lines_it_wrote(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["scenario", name]) == 0

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines
    assert {line["schema"] for line in lines} <= {
        "marimo-lens.opened/2",
        "marimo-lens.resolved/2",
        "marimo-lens.closed/2",
        "marimo-lens.edit/2",
        "marimo-lens.standing/2",
        "marimo-lens.proposal/2",
        "marimo-lens.read/2",
        "marimo-lens.delivery/2",
    }


def test_the_agent_interplay_records_a_later_revert_as_its_run_s_edit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["scenario", "agent-interplay"])

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    *_, edit = [line for line in lines if line["schema"] == "marimo-lens.edit/2"]
    assert (edit["actor"], edit["run"], edit["serving"]) == (None, "run-2", [])


def test_the_git_brief_joins_the_commits_and_the_lens_record(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["scenario", "git-brief", "--brief"])

    out = capsys.readouterr().out
    section = out.split("Who wrote these cells")[1].split("\n\n")[0]
    assert section.splitlines()[1].startswith(
        '- `chart` (bar_chart): Claude "Tripled the bar."'
    )
    assert 'Bo Chen "Net out the chargebacks" (git ' in section
    assert 'Ana Smith "Load the sales" (git ' in section


def test_agent_messaging_sends_waiting_requests_together_to_the_first_agent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["scenario", "agent-messaging"]) == 0

    captured = capsys.readouterr()
    deliveries = [
        json.loads(line)
        for line in captured.out.splitlines()
        if '"marimo-lens.delivery/2"' in line
    ]
    assert [(line["agent"]["name"], line["outcome"]) for line in deliveries] == [
        ("Claude Code", "sent"),
        ("Claude Code", "sent"),
        ("Codex", "sent"),
    ]
    assert deliveries[0]["messageId"] == deliveries[1]["messageId"]
    assert '"kind": "marimo-lens.request"' in captured.err
