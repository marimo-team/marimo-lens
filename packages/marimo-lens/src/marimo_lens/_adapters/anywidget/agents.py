"""Publish the connected agents, delivery state and notebook pairing prompt."""

from __future__ import annotations

from typing import Any

from ..._core.bounds import utf16_text
from ..._core.services.outbox import OutboxState


def agent_payload(state: OutboxState, prompt: str | None = None) -> dict[str, Any]:
    shown: dict[str, Any] = {}
    for request_id, delivery in state.deliveries.items():
        item: dict[str, Any] = {"state": delivery.state}
        if delivery.agent is not None:
            item["agent"] = utf16_text(delivery.agent.name, 256)
        if delivery.at is not None:
            item["at"] = delivery.at
        if delivery.error is not None:
            item["error"] = delivery.error
        shown[request_id] = item
    return {
        "messaging": state.messaging,
        "agents": [
            {"id": agent.id, "name": utf16_text(agent.name, 256)}
            for agent in state.agents[:64]
        ],
        "recipient": state.recipient,
        "chosen": state.chosen,
        "deliveries": shown,
        "pair": None if prompt is None else utf16_text(prompt, 2_000),
    }
