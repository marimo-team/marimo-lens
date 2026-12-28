"""An agent attached to a real marimo editor's notebook stream, for tests.

marimo lists an attachment of kind `agent` as a connected agent, and
`marimo._agents.send` publishes each message as a
`marimo.agents.message.v1` custom event on the notebook's stream. This
agent reads those events through the same client `marimo pair` uses.
"""

from __future__ import annotations

import json
import threading
from typing import Any

from marimo._cli.pair.client import iter_sse, open_events
from marimo._messaging.messages import AGENT_MESSAGE_V1


class StreamAgent:
    """An agent named `name` on the notebook's stream until `leave()`.

    `received` holds each message addressed to it, decoded, oldest first.
    """

    def __init__(self, url: str, token: str | None, notebook: str, name: str) -> None:
        self.id = f"scripted-{name.lower()}"
        self.name = name
        self.received: list[dict[str, Any]] = []
        self._stream = open_events(
            url=url,
            notebook=notebook,
            token=token,
            identity=self.id,
            name=name,
            kind="agent",
            kinds="custom",
            read_timeout=None,
        )
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def leave(self) -> None:
        self._stream.close()

    def _read(self) -> None:
        try:
            for event in iter_sse(self._stream):
                self._take(event.data)
        except (OSError, ValueError, AttributeError):
            # `leave()` closes the socket under the reader, and http.client
            # reports that as any of these.
            return

    def _take(self, data: str) -> None:
        try:
            custom = json.loads(data)["custom"]
        except (ValueError, KeyError, TypeError):
            return
        if custom.get("type") != AGENT_MESSAGE_V1:
            return
        message = custom.get("data") or {}
        if message.get("to") == self.id:
            self.received.append(message["message"])
