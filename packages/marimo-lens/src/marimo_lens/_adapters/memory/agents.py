"""Agents that a test, the scenario runner, or the playground scripts."""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable, Mapping
from typing import Any

from ..._core.ports import MAX_MESSAGE_BYTES, Agent, AgentsUnavailable


class ScriptedAgents:
    """The agents connected to a scripted notebook, and what each receives.

    `connect` and `leave` change who is connected and tell every
    observer. `fail` makes the next sends raise, as a host that refuses
    the message. `inbox` holds every message each agent received, decoded,
    oldest first. With `unavailable` the runtime has no agent messaging,
    as a marimo app or Pyodide.
    """

    def __init__(self, *agents: Agent, unavailable: bool = False) -> None:
        self._agents = list(agents)
        self._observers: list[Callable[[tuple[Agent, ...]], None]] = []
        self._failure: str | None = None
        self._unavailable = unavailable
        self.inbox: dict[str, list[dict[str, Any]]] = {}

    def observe(
        self, callback: Callable[[tuple[Agent, ...]], None]
    ) -> Callable[[], None]:
        if self._unavailable:
            raise AgentsUnavailable("Agent messaging requires a live editor notebook")
        self._observers.append(callback)
        callback(tuple(self._agents))

        def stop() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return stop

    def send(self, message: Mapping[str, object], *, to: str) -> str:
        if self._unavailable:
            raise AgentsUnavailable("Agent messaging requires a live editor notebook")
        encoded = json.dumps(message, ensure_ascii=False).encode()
        if len(encoded) > MAX_MESSAGE_BYTES:
            raise ValueError("Agent message exceeds 65,536 bytes of encoded JSON")
        if self._failure is not None:
            raise ConnectionError(self._failure)
        # marimo publishes to an ID whether or not that agent is connected.
        if any(agent.id == to for agent in self._agents):
            self.inbox.setdefault(to, []).append(json.loads(encoded))
        return secrets.token_hex(8)

    def connect(self, agent: Agent) -> None:
        self._agents = [known for known in self._agents if known.id != agent.id]
        self._agents.append(agent)
        self._tell()

    def leave(self, agent_id: str) -> None:
        self._agents = [agent for agent in self._agents if agent.id != agent_id]
        self._tell()

    def fail(self, error: str | None) -> None:
        """Make each send raise with `error` until `fail(None)`."""

        self._failure = error

    def _tell(self) -> None:
        for observer in tuple(self._observers):
            observer(tuple(self._agents))
