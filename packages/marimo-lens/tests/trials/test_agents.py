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

    replies = result.replies
    steps = [step for reply in replies for step in reply.steps]
    (tmp_path / "steps.json").write_text(json.dumps(steps, indent=2))
    record_property("agent", agent.name)
    record_property("tokens", sum(reply.tokens for reply in replies))
    record_property("lens_errors", sum(len(reply.lens_errors) for reply in replies))
    unmet = [check for check, held in result.checks.items() if not held]
    said = "\n\n".join(
        f"> {turn.message}\n\n{reply.text}"
        for turn, reply in zip(case.turns(), replies, strict=False)
    )
    assert not unmet, f"{case.guards}\n\n{said}\n\n{tmp_path}/steps.json"
