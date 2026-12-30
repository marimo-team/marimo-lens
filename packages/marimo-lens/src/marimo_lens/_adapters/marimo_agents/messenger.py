"""Message the notebook's agents through marimo's `marimo._agents`.

marimo's editor kernel publishes each message as a custom event on the
notebook stream, where the agent it names reads it. Lens imports
`marimo._agents` when it first observes, so a marimo without it, or with
calls Lens cannot use, leaves the Lens following its notebook and keeping its
record, with no agent messaging. A marimo app, Pyodide, and a script raise
`RuntimeError` from every call. Each case raises `AgentsUnavailable`.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable, Iterable, Mapping
from types import ModuleType

from ..._core.ports import Agent, AgentsUnavailable

_LOGGER = logging.getLogger(__name__)

SENDER = "marimo-lens"
"""The label marimo shows as each message's sender."""

_CALLS = ("subscribe_connections", "list", "send")
_INCOMPATIBLE = "This marimo's agent messaging does not match the calls Lens makes"


class MarimoAgents:
    """The agents connected to this kernel's notebook in the marimo editor.

    `observe` subscribes for the kernel, so a Lens subscribes when it is
    created and stops in `close()`. `send` makes blocking HTTP calls and
    reads the kernel's context, so it runs on a `mo.Thread`.
    """

    def observe(
        self, callback: Callable[[tuple[Agent, ...]], None]
    ) -> Callable[[], None]:
        agents = _module()

        def changed(infos: Iterable[object]) -> None:
            try:
                found = _agents(infos)
            except TypeError:
                _LOGGER.warning(_INCOMPATIBLE, exc_info=True)
                return
            callback(found)

        try:
            stop = agents.subscribe_connections(changed)
        except RuntimeError as error:
            raise AgentsUnavailable(str(error)) from error
        except TypeError as error:
            raise AgentsUnavailable(_INCOMPATIBLE) from error
        try:
            now = _agents(agents.list())
        except RuntimeError:
            # The first connection snapshot is pending, and the subscription
            # delivers it.
            return stop
        except TypeError as error:
            stop()
            raise AgentsUnavailable(_INCOMPATIBLE) from error
        callback(now)
        return stop

    def send(self, message: Mapping[str, object], *, to: str) -> str:
        return _module().send(dict(message), to=to, sender=SENDER)


def _module() -> ModuleType:
    try:
        agents = importlib.import_module("marimo._agents")
    except ImportError as error:
        raise AgentsUnavailable("This marimo has no agent messaging") from error
    if not all(callable(getattr(agents, call, None)) for call in _CALLS):
        raise AgentsUnavailable(_INCOMPATIBLE)
    return agents


def _agents(infos: Iterable[object]) -> tuple[Agent, ...]:
    """The agents marimo lists. An entry without a string `id` and `name` raises `TypeError`."""

    found: list[Agent] = []
    for info in infos:
        agent_id, name = getattr(info, "id", None), getattr(info, "name", None)
        if not isinstance(agent_id, str) or not isinstance(name, str):
            raise TypeError(f"marimo listed an agent Lens cannot read: {info!r}")
        found.append(Agent(agent_id, name))
    return tuple(found)
