"""The `AgentMessenger` contract, run against every agent messaging adapter.

A test module subclasses `AgentsContract` and provides an `agents`
fixture: an `AgentsDriver` that connects and disconnects agents and reads
what each received.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

import pytest
from marimo_lens._core.ports import MAX_MESSAGE_BYTES, Agent, AgentMessenger


class AgentsDriver(Protocol):
    """Drives the agents an adapter's runtime sees."""

    @property
    def messenger(self) -> AgentMessenger:
        """The adapter under test."""
        ...

    def connect(self, name: str) -> Agent:
        """Connect an agent named `name`, and return it."""
        ...

    def leave(self, agent: Agent) -> None:
        """Disconnect `agent`."""
        ...

    def received(self, agent: Agent) -> list[dict[str, Any]]:
        """Every message `agent` received, decoded, oldest first."""
        ...

    def observe(self) -> Callable[[], None]:
        """Start `observe` with a callback `observed` reads, and return its stop."""
        ...

    def observed(self) -> tuple[Agent, ...] | None:
        """The agents `observe`'s callback last received, or None before any call."""
        ...


def eventually(check: Callable[[], bool], timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


class AgentsContract:
    def test_observes_agents_connecting_and_leaving(self, agents: AgentsDriver) -> None:
        stop = agents.observe()
        try:
            claude = agents.connect("Claude")
            assert eventually(lambda: claude in (agents.observed() or ()))
            agents.leave(claude)
            assert eventually(
                lambda: (seen := agents.observed()) is not None and claude not in seen
            )
        finally:
            stop()

    def test_sends_a_json_object_to_the_agent_it_names(
        self, agents: AgentsDriver
    ) -> None:
        stop = agents.observe()
        try:
            claude = agents.connect("Claude")
            codex = agents.connect("Codex")
            assert eventually(lambda: {claude, codex} <= set(agents.observed() or ()))

            message_id = agents.messenger.send(
                {"kind": "marimo-lens.request", "note": "Why is the bar short?"},
                to=claude.id,
            )

            assert message_id
            assert eventually(
                lambda: (
                    agents.received(claude)
                    == [
                        {"kind": "marimo-lens.request", "note": "Why is the bar short?"}
                    ]
                )
            )
            assert agents.received(codex) == []
        finally:
            stop()

    def test_each_send_returns_its_own_message_id(self, agents: AgentsDriver) -> None:
        claude = agents.connect("Claude")

        first = agents.messenger.send({"n": 1}, to=claude.id)
        second = agents.messenger.send({"n": 2}, to=claude.id)

        assert first != second

    def test_refuses_a_message_over_the_size_limit(self, agents: AgentsDriver) -> None:
        claude = agents.connect("Claude")

        with pytest.raises(ValueError):
            agents.messenger.send({"note": "x" * MAX_MESSAGE_BYTES}, to=claude.id)
