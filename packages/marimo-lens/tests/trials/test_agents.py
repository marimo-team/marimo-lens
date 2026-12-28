"""Each agent leaves the notebook and its Lens as the case expects."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Callable

import pytest

from tests.trials.agent import Agent
from tests.trials.cases import Case
from tests.trials.trial import run


@pytest.mark.trial
def test_an_agent_meets_the_case(
    case: Case,
    agent: Agent,
    attempt: int,
    tmp_path: pathlib.Path,
    record_property: Callable[[str, object], None],
) -> None:
    if agent.api is None:
        pytest.skip(
            f"{agent.harness.name} speaks {', '.join(agent.harness.apis)}, and "
            f"{agent.model.provider.name} serves {agent.model.name} over "
            f"{', '.join(agent.model.provider.apis)}"
        )

    result = run(case, agent, tmp_path)

    (tmp_path / "steps.json").write_text(json.dumps(result.reply.steps, indent=2))
    record_property("agent", agent.name)
    record_property("tokens", result.reply.tokens)
    record_property("lens_errors", len(result.reply.lens_errors))
    unmet = [check for check, held in result.checks.items() if not held]
    assert not unmet, f"{case.guards}\n\n{result.reply.text}\n\n{tmp_path}/steps.json"
