"""Send the requests the analyst commits to the agent connected to the notebook.

The analyst commits a selection request when they save its note, and again
when they reopen it. The outbox holds each committed request until it knows
the recipient, then sends the requests that wait in one message: to the
only connected agent, or to the one the analyst picked when several
are connected. With none connected, or several and no pick, requests wait. A
message the host took is `sent`, and the outbox never sends its requests
again on its own. A send that raised is `failed`, and its requests wait for
the next connection change, pick, or commit.

An agent that connects to a notebook whose record holds changes, with no
request on its way, gets one introduction. It says that people asked for some
of the code and how to open a request from chat, which an agent asked in chat
has no other sign of. With nothing recorded, no edit can undo a request, and
Lens sends nothing.

Commits that arrive within `COMMIT_WINDOW` of each other go out together,
so one gesture never becomes a burst of agent turns. A send blocks on the
host, so it runs on the worker thread a composition root starts, outside the
runtime lock.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ..bounds import utf16_text
from ..ports import Agent, AgentMessenger, AgentsUnavailable, Clock
from ..record.rule import RULE

_LOGGER = logging.getLogger(__name__)

KIND = "marimo-lens.request"
"""The `kind` of a message that carries requests."""

INTRODUCTION = "marimo-lens.introduction"
"""The `kind` of the message an agent gets when it connects."""

COMMIT_WINDOW = 1.5
"""Seconds the outbox waits after a commit for the next one of the same gesture."""

MAX_REQUESTS = 8
"""Requests one message carries. The rest go in the next message."""

MAX_NOTE = 1_000
"""UTF-16 code units of a note one message quotes. The brief holds all of it."""

MAX_CELLS = 8
"""Cells one request names in a message."""

MAX_NAME = 64
"""UTF-16 code units of a cell ID or name, or of an agent's name, one message quotes."""

MAX_BYTES = 32_768
"""Bytes of encoded JSON one message holds, half of what marimo accepts."""

MAX_ERROR = 500
"""UTF-16 code units of a failed send's error the widget shows and the record keeps."""


@dataclass(frozen=True, slots=True)
class Outgoing:
    """A committed request, as its message describes it.

    `label` is its selection label, such as `S3`, `opening` the ID of
    the opening the analyst committed, and `cells` holds the cells that
    produced its target as `(cell_id, name)`.
    """

    id: str
    label: str | None
    note: str
    opening: str
    cells: tuple[tuple[str, str | None], ...] = ()


@dataclass(frozen=True, slots=True)
class Delivery:
    """Where one committed request stands.

    `waiting` requests wait for a recipient. `sent` requests went to
    `agent` at `at` in message `message_id`. `failed` requests wait
    again after the send to `agent` at `at` raised `error`.
    """

    state: Literal["waiting", "sent", "failed"]
    agent: Agent | None = None
    at: str | None = None
    message_id: str | None = None
    error: str | None = None


Delivered = Callable[[tuple[Outgoing, ...], Delivery], None]
"""Called with the openings one send carried and its outcome.

A send still in flight when its request reopened reports the opening it
carried, so the outcome never lands on the newer opening.
"""


@dataclass(frozen=True, slots=True)
class OutboxState:
    messaging: bool
    agents: tuple[Agent, ...]
    recipient: str | None
    chosen: str | None
    deliveries: dict[str, Delivery]


class Outbox:
    """Committed requests on their way to an agent, for one notebook runtime.

    `start` runs the worker that waits out the commit window and sends. A
    composition root passes one that starts a thread the messenger can send
    from. Without one, every commit and connection change sends at once on
    the calling thread, which scripted tests and the scenario runner use.
    """

    def __init__(
        self,
        messenger: AgentMessenger,
        *,
        clock: Clock,
        is_open: Callable[[str], bool],
        delivered: Delivered,
        introduces: Callable[[], bool] = lambda: False,
        start: Callable[[Callable[[], None]], object] | None = None,
        window: float = COMMIT_WINDOW,
    ) -> None:
        self._messenger = messenger
        self._clock = clock
        self._is_open = is_open
        self._delivered = delivered
        self._introduces = introduces
        self._window = window
        self._changed = threading.Condition()
        self._agents: tuple[Agent, ...] = ()
        self._chosen: str | None = None
        self._waiting: dict[str, Outgoing] = {}
        self._newcomers: dict[str, Agent] = {}
        self._met: set[str] = set()
        self._deliveries: dict[str, Delivery] = {}
        # None until `observe` learns whether the runtime has agent messaging.
        self._messaging: bool | None = None
        self._due: float | None = None
        self._stopped = False
        self._watchers: list[Callable[[], None]] = []
        self._start = start
        self._threaded = start is not None
        self._worker = False
        self._flushing = False

    def observe(self) -> Callable[[], None]:
        """Follow the connected agents until the returned function is called.

        Outside a live editor notebook it turns messaging off and follows
        nothing.
        """

        try:
            stop = self._messenger.observe(self.connected)
        except AgentsUnavailable:
            with self._changed:
                self._messaging = False
                self._waiting.clear()
                self._deliveries.clear()
                self._due = None
            self._changes()
            return lambda: None
        with self._changed:
            if self._messaging is None:
                self._messaging = True
            first = not self._worker
            self._worker = True
            self._schedule(now=True)
        if first and self._start is not None:
            self._start(self._run)
        self._changes()
        return stop

    def connected(self, agents: Sequence[Agent]) -> None:
        """Take the agents connected now, and send what waits if one can receive it."""

        with self._changed:
            # An agent that was here already may have made the recorded changes.
            here = {agent.id for agent in self._agents} - self._newcomers.keys()
            self._agents = tuple(agents)
            self._newcomers = {
                agent.id: agent
                for agent in self._agents
                if agent.id not in here and agent.id not in self._met
            }
            self._schedule(now=True)
        self._changes()

    def choose(self, agent_id: str | None) -> None:
        """Send to `agent_id` from now on, while it is connected, or let Lens pick with None."""

        with self._changed:
            self._chosen = agent_id
            self._schedule(now=True)
        self._changes()

    def commit(self, request: Outgoing, *, again: bool = False) -> None:
        """Queue `request`. A request already sent waits only when it opens `again`."""

        with self._changed:
            if self._messaging is False:
                return
            current = self._deliveries.get(request.id)
            if current is not None and current.state == "sent" and not again:
                return
            self._waiting[request.id] = request
            if current is None or again:
                self._deliveries[request.id] = Delivery("waiting")
            self._schedule(now=False)
        self._changes()

    def snapshot(self) -> OutboxState:
        """Read delivery state before checking the open requests under their own lock."""

        with self._changed:
            recipient = self._recipient()
            state = OutboxState(
                messaging=self._messaging is True,
                agents=self._agents,
                recipient=None if recipient is None else recipient.id,
                chosen=self._chosen,
                deliveries=dict(self._deliveries),
            )
        for request_id in tuple(state.deliveries):
            if not self._is_open(request_id):
                del state.deliveries[request_id]
        return state

    def watch(self, watcher: Callable[[], None]) -> Callable[[], None]:
        """Call `watcher` after each change to what `snapshot` returns."""

        with self._changed:
            self._watchers.append(watcher)

        def unwatch() -> None:
            with self._changed:
                if watcher in self._watchers:
                    self._watchers.remove(watcher)

        return unwatch

    def stop(self) -> None:
        with self._changed:
            self._stopped = True
            self._changed.notify_all()

    def flush(self) -> None:
        """Send what waits now, if an agent can receive it.

        One flush runs at a time. A commit during a send waits for the next.
        """

        with self._changed:
            if self._flushing:
                return
            self._flushing = True
        try:
            while True:
                more = self._flush()
                if not more:
                    self._introduce()
                with self._changed:
                    # In synchronous mode a callback may have scheduled work
                    # after the send completed and found this flush still active.
                    if not more and (self._threaded or self._due is None):
                        self._flushing = False
                        return
        except BaseException:
            with self._changed:
                self._flushing = False
            raise

    def _flush(self) -> bool:
        """Send one message, and say whether more requests are due now."""

        with self._changed:
            self._due = None
            recipient = self._recipient()
            waiting = tuple(self._waiting.values())
            known = self._deliveries.copy()
        open_now = tuple(request for request in waiting if self._is_open(request.id))
        closed = {request_id for request_id in known if not self._is_open(request_id)}
        with self._changed:
            for request_id in closed:
                if self._deliveries.get(request_id) is not known[request_id]:
                    continue
                self._waiting.pop(request_id, None)
                self._deliveries.pop(request_id, None)
        if recipient is None or not open_now:
            if closed:
                self._changes()
            return False
        carried, message = fitted(open_now, recipient)
        try:
            message_id = self._messenger.send(message, to=recipient.id)
        except Exception as error:  # noqa: BLE001 - any refusal is a failed send
            text = utf16_text(str(error) or type(error).__name__, MAX_ERROR)
            outcome = Delivery("failed", recipient, self._clock(), error=text)
        else:
            outcome = Delivery("sent", recipient, self._clock(), message_id)
        with self._changed:
            if outcome.state == "sent":
                self._met.add(recipient.id)
            for request in carried:
                # A reopen replaces the delivery while an earlier send is in flight.
                if self._deliveries.get(request.id) is not known[request.id]:
                    continue
                self._deliveries[request.id] = outcome
                if outcome.state == "sent":
                    # A note saved while the message was on its way needs no
                    # second one: the brief reads the current note.
                    self._waiting.pop(request.id, None)
            more = outcome.state == "sent" and len(carried) < len(open_now)
        try:
            self._delivered(carried, outcome)
        except Exception:
            _LOGGER.exception("Lens could not record a message it sent to an agent")
        self._changes(flush=False)
        return more

    def _introduce(self) -> None:
        """Tell each agent that connected and got no request what the record holds.

        The agents wait while a request does, since one of them may receive
        it. An agent works without the introduction, so a failed one is dropped.
        """

        with self._changed:
            if self._waiting or not self._newcomers:
                return
        # Reading the record takes the Lens lock, so a request can start to
        # wait meanwhile.
        introduces = self._introduces()
        with self._changed:
            if self._waiting:
                return
            newcomers = [
                agent for key, agent in self._newcomers.items() if key not in self._met
            ]
            self._newcomers = {}
            # An agent that finds nothing recorded can connect again once
            # something is.
            if not introduces:
                return
            self._met.update(agent.id for agent in newcomers)
        for agent in newcomers:
            try:
                self._messenger.send(introduction(), to=agent.id)
            except Exception:
                _LOGGER.debug("Lens could not introduce itself", exc_info=True)

    def _recipient(self) -> Agent | None:
        if self._messaging is False:
            return None
        chosen = next(
            (agent for agent in self._agents if agent.id == self._chosen), None
        )
        if chosen is not None:
            return chosen
        return self._agents[0] if len(self._agents) == 1 else None

    def _schedule(self, *, now: bool) -> None:
        if not self._waiting and not self._newcomers:
            return
        due = time.monotonic() + (0 if now else self._window)
        # A connection change sends at once, and a commit pushes the window out.
        self._due = due if now or self._due is None else max(self._due, due)
        self._changed.notify_all()

    def _changes(self, *, flush: bool = True) -> None:
        if flush and not self._threaded:
            with self._changed:
                due = self._due
            if due is not None:
                self.flush()
        with self._changed:
            watchers = tuple(self._watchers)
        for watcher in watchers:
            try:
                watcher()
            except Exception:
                _LOGGER.exception("A Lens could not show its agents")

    def _run(self) -> None:
        while True:
            with self._changed:
                while not self._stopped and (
                    self._due is None or self._due > time.monotonic()
                ):
                    timeout = (
                        None if self._due is None else self._due - time.monotonic()
                    )
                    self._changed.wait(timeout)
                if self._stopped:
                    return
            try:
                self.flush()
            except Exception:
                _LOGGER.exception("Lens could not send requests to an agent")


def introduction() -> dict[str, str]:
    """What an agent reads when it connects: why to open a request, and the call that does."""

    return {
        "kind": INTRODUCTION,
        "about": (
            "People asked for some of this notebook's code, and Lens keeps their "
            "requests. Before you edit it, open the message you were sent as a "
            "request and follow the brief. If you have already edited, do it now."
        ),
        "start": (
            "import marimo_lens; lens = marimo_lens.connect(); "
            "print(lens.brief(lens.open_request('<the message, quoted>')))"
        ),
    }


def envelope(requests: Sequence[Outgoing], agent: Agent) -> dict[str, Any]:
    """The message `agent` receives for `requests`: what was asked and how to read more.

    It quotes each request's note and names its cells, and gives the rule for
    acting. `fetch` reads each request's brief in the notebook's kernel,
    and `dataflow` is the call that reads the first request's dataflow when
    the brief leaves a question about it. The calls index `lens.requests`
    by the opening the analyst committed, so a reply after the request
    reopened finds no request.
    """

    # `repr` quotes with single quotes, which JSON leaves unescaped.
    keys = [repr(request.opening) for request in requests]
    return {
        "kind": KIND,
        "requests": [
            {
                "id": request.id,
                "label": request.label,
                "opening": request.opening,
                "note": _cut(request.note.strip(), MAX_NOTE),
                "cells": [
                    {
                        "id": _cut(cell_id, MAX_NAME),
                        "name": None if name is None else _cut(name, MAX_NAME),
                    }
                    for cell_id, name in request.cells[:MAX_CELLS]
                ],
            }
            for request in requests
        ],
        "rule": RULE,
        "fetch": [
            "import marimo_lens",
            "lens = marimo_lens.connect()",
            *(f"print(lens.brief({key}))" for key in keys),
        ],
        "dataflow": f"print(lens.dataflow({keys[0]}))",
        "resolve": (
            f"lens.resolve({keys[0]}, summary=..., "
            f"author={_cut(agent.name, MAX_NAME)!r})"
        ),
    }


def fitted(
    requests: Sequence[Outgoing], agent: Agent
) -> tuple[tuple[Outgoing, ...], dict[str, Any]]:
    """The first requests that fit one message, with that message.

    A message carries at most `MAX_REQUESTS` requests and `MAX_BYTES`,
    and always the first request, whose bounded fields fit on their own.
    """

    carried = tuple(requests[:MAX_REQUESTS])
    message = envelope(carried, agent)
    while len(carried) > 1 and _size(message) > MAX_BYTES:
        carried = carried[:-1]
        message = envelope(carried, agent)
    return carried, message


def _size(message: dict[str, Any]) -> int:
    return len(json.dumps(message, ensure_ascii=False).encode())


def _cut(text: str, limit: int) -> str:
    """`text` cut to `limit` UTF-16 code units, with an ellipsis when cut."""

    if len(text.encode("utf-16-le")) // 2 <= limit:
        return text
    return utf16_text(text, limit - 1) + "\N{HORIZONTAL ELLIPSIS}"
