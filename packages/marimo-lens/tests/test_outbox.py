"""Lens sends the requests the analyst commits to the agent connected to the notebook."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from typing import Any

import pytest
from marimo_lens._adapters.anywidget.agents import agent_payload
from marimo_lens._adapters.memory.agents import ScriptedAgents
from marimo_lens._compose.headless import headless
from marimo_lens._core.ports import MAX_MESSAGE_BYTES, Agent
from marimo_lens._core.record.rule import RULE
from marimo_lens._core.services.outbox import Delivery, Outbox, Outgoing

from tests.contracts.agents import AgentsContract
from tests.support.factories import requested

SALES = (
    ("load", "sales = [120, 95, -30, 60]", "load_sales"),
    ("chart", "chart = sum(sales)", "bar_chart"),
)
CLAUDE = Agent("claude-1", "Claude Code")
CODEX = Agent("codex-1", "Codex")


def test_one_connected_agent_receives_a_committed_request() -> None:
    agents = ScriptedAgents(CLAUDE)
    lens = headless(SALES, agents=agents)

    request = lens.select("chart", "Why is the bar so short?")

    [message] = agents.inbox["claude-1"]
    key = repr(request.opening)
    assert message == {
        "kind": "marimo-lens.request",
        "requests": [
            {
                "id": request.id,
                "label": "S1",
                "opening": request.opening,
                "note": "Why is the bar so short?",
                "cells": [{"id": "chart", "name": "bar_chart"}],
            }
        ],
        "rule": RULE,
        "fetch": [
            "import marimo_lens",
            "lens = marimo_lens.connect()",
            f"print(lens.brief({key}))",
        ],
        "dataflow": f"print(lens.dataflow({key}))",
        "resolve": (f"lens.resolve({key}, summary=..., author='Claude Code')"),
    }


def test_a_request_waits_until_an_agent_connects() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    first = lens.select("chart", "Why is the bar so short?")
    second = lens.select("load", "Drop the refunds")

    deliveries = lens.published["agents"]["deliveries"]
    assert [deliveries[first.id]["state"], deliveries[second.id]["state"]] == [
        "waiting",
        "waiting",
    ]

    agents.connect(CLAUDE)

    [message] = agents.inbox["claude-1"]
    assert [item["label"] for item in message["requests"]] == ["S1", "S2"]
    assert lens.published["agents"]["deliveries"][first.id]["state"] == "sent"


def test_an_agent_that_connects_learns_that_the_record_holds_changes() -> None:
    agents = ScriptedAgents(CLAUDE)
    lens = headless(SALES, agents=agents)
    request = lens.select("load", "Drop the refund")
    lens.brief(request)
    lens.notebook.edit("load", "sales = [120, 95, 60]")
    lens.resolve("S1", summary="Dropped it.")
    [_request] = agents.inbox.pop(CLAUDE.id)

    agents.connect(CODEX)
    agents.leave(CODEX.id)
    agents.connect(CODEX)

    [message] = agents.inbox[CODEX.id]
    assert message["kind"] == "marimo-lens.introduction"
    assert "lens.open_request(" in message["start"]
    # Claude already read a request, so it knows Lens is here.
    assert CLAUDE.id not in agents.inbox


def test_an_agent_that_connects_to_an_empty_record_hears_nothing() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    lens.notebook.edit("load", "sales = [1]")

    agents.connect(CLAUDE)

    assert agents.inbox == {}


def test_an_agent_that_connects_again_learns_what_was_recorded_since() -> None:
    agents = ScriptedAgents(CLAUDE)
    lens = headless(SALES, agents=agents)
    agents.leave(CLAUDE.id)
    agents.connect(CODEX)
    request = lens.open_request("Drop the refund", cells=["load"])
    lens.notebook.edit("load", "sales = [120, 95, 60]")
    lens.resolve(request, summary="Dropped it.")
    assert agents.inbox == {}

    agents.connect(CLAUDE)

    # Codex was here when the change was recorded.
    assert [message["kind"] for message in agents.inbox[CLAUDE.id]] == [
        "marimo-lens.introduction"
    ]
    assert CODEX.id not in agents.inbox


def test_agents_wait_for_their_introduction_while_a_request_waits_for_a_pick() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    lens.brief(lens.select("load", "Drop the refund"))
    lens.notebook.edit("load", "sales = [120, 95, 60]")
    lens.resolve("S1", summary="Dropped it.")
    agents.fail("Emit failed: HTTP 503 Service Unavailable")
    lens.select("chart", "Why is the bar so short?")
    agents.connect(CLAUDE)
    agents.fail(None)
    agents.connect(CODEX)
    assert agents.inbox == {}

    lens.choose_agent(CODEX.id)

    kinds = {
        agent: [message["kind"] for message in messages]
        for agent, messages in agents.inbox.items()
    }
    assert kinds == {
        CODEX.id: ["marimo-lens.request"],
        CLAUDE.id: ["marimo-lens.introduction"],
    }


def test_a_request_sent_during_the_look_at_the_record_goes_out_alone() -> None:
    agents = ScriptedAgents()

    def introduces() -> bool:
        outbox.commit(Outgoing("selection-1", "S1", "Why?", "e-1"))
        return True

    outbox = _outbox(agents, introduces=introduces)
    outbox.observe()

    agents.connect(CLAUDE)

    assert [message["kind"] for message in agents.inbox[CLAUDE.id]] == [
        "marimo-lens.request"
    ]


def test_a_closed_or_restarted_lens_stops_following_agents() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    lens.brief(lens.select("load", "Drop the refund"))
    lens.notebook.edit("load", "sales = [120, 95, 60]")
    lens.resolve("S1", summary="Dropped it.")
    restarted = lens.restart()

    agents.connect(CLAUDE)

    assert lens.published["agents"]["agents"] == []
    assert len(agents.inbox[CLAUDE.id]) == 1
    restarted.close()
    agents.connect(CODEX)
    assert [agent["id"] for agent in restarted.published["agents"]["agents"]] == [
        CLAUDE.id
    ]
    assert CODEX.id not in agents.inbox


def test_a_waiting_request_takes_the_place_of_the_introduction() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    lens.brief(lens.select("load", "Drop the refund"))
    lens.notebook.edit("load", "sales = [120, 95, 60]")
    lens.resolve("S1", summary="Dropped it.")
    lens.select("chart", "Why is the bar so short?")

    agents.connect(CLAUDE)

    assert [message["kind"] for message in agents.inbox[CLAUDE.id]] == [
        "marimo-lens.request"
    ]


def test_several_agents_wait_for_the_analyst_to_pick_one() -> None:
    agents = ScriptedAgents(CLAUDE, CODEX)
    lens = headless(SALES, agents=agents)
    lens.select("chart", "Why is the bar so short?")
    assert agents.inbox == {}
    assert lens.published["agents"]["recipient"] is None

    lens.choose_agent(CODEX.id)
    lens.select("load", "Drop the refunds")

    assert len(agents.inbox["codex-1"]) == 2
    assert "claude-1" not in agents.inbox
    assert lens.published["agents"]["recipient"] == CODEX.id


def test_a_failed_send_keeps_its_request_waiting_for_the_next_change() -> None:
    agents = ScriptedAgents(CLAUDE)
    agents.fail("Emit failed: HTTP 503 Service Unavailable")
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Why is the bar so short?")

    delivery = lens.published["agents"]["deliveries"][request.id]
    assert (delivery["state"], delivery["agent"], delivery["error"]) == (
        "failed",
        "Claude Code",
        "Emit failed: HTTP 503 Service Unavailable",
    )

    agents.fail(None)
    agents.connect(CODEX)
    lens.choose_agent(CODEX.id)

    assert len(agents.inbox["codex-1"]) == 1
    assert lens.published["agents"]["deliveries"][request.id]["state"] == "sent"


def test_a_sent_request_goes_again_only_when_reopened() -> None:
    agents = ScriptedAgents(CLAUDE)
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Why is the bar so short?")
    lens.save_note(request, "Why is the bar so short now?")
    assert len(agents.inbox["claude-1"]) == 1

    lens.resolve(lens.requests[request.id], summary="Netted refunds.")
    lens.done(request)
    lens.reopen(request)

    assert len(agents.inbox["claude-1"]) == 2


def test_a_reply_to_an_earlier_opening_finds_no_request() -> None:
    agents = ScriptedAgents(CLAUDE)
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Why is the bar so short?")
    lens.resolve(lens.requests[request.id], summary="Netted refunds.")
    lens.done(request)
    lens.reopen(request)

    first, again = (
        message["requests"][0]["opening"] for message in agents.inbox["claude-1"]
    )

    assert lens.requests[again].id == request.id
    with pytest.raises(KeyError, match="That opening ended"):
        lens.requests[first]


def test_requests_committed_before_an_agent_connects_share_one_message() -> None:
    agents = ScriptedAgents(CLAUDE)
    outbox = _outbox(agents)
    for number in range(1, 4):
        outbox.commit(
            Outgoing(f"selection-{number}", f"S{number}", "Why?", f"e-{number:016x}")
        )
    outbox.observe()

    assert [
        (message["fetch"][1], [item["label"] for item in message["requests"]])
        for message in agents.inbox["claude-1"]
    ] == [("lens = marimo_lens.connect()", ["S1", "S2", "S3"])]


def test_a_request_resolved_while_it_waits_is_not_sent() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Why is the bar so short?")
    lens.resolve(lens.requests[request.id], summary="Answered in chat.")

    agents.connect(CLAUDE)

    assert agents.inbox == {}


def test_the_record_keeps_one_delivery_line_per_request() -> None:
    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    first = lens.select("chart", "Why is the bar so short?")
    second = lens.select("load", "Drop the refunds")
    agents.connect(CLAUDE)

    assert lens.journal is not None
    lines = lens.journal.read().deliveries
    assert [(line.request, line.opening) for line in lines] == [
        (first.id, first.opening),
        (second.id, second.opening),
    ]
    assert {
        (line.agent.kind, line.agent.name, line.agent.id, line.outcome)
        for line in lines
    } == {("agent", "Claude Code", "claude-1", "sent")}
    assert lines[0].message_id is not None
    assert lines[0].message_id == lines[1].message_id


def test_history_shows_where_a_resolved_request_was_sent() -> None:
    agents = ScriptedAgents(CLAUDE)
    agents.fail("Emit failed: HTTP 503 Service Unavailable")
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Why is the bar so short?")
    agents.fail(None)
    lens.choose_agent(CLAUDE.id)
    lens.resolve(lens.requests[request.id], summary="Netted refunds.")

    [row] = lens.history()

    assert row["channel"] == "selection"
    failed, sent = row["deliveries"]
    assert (failed["outcome"], failed["error"], failed["messageId"]) == (
        "failed",
        "Emit failed: HTTP 503 Service Unavailable",
        None,
    )
    assert (sent["agent"], sent["agentId"], sent["outcome"], sent["error"]) == (
        "Claude Code",
        "claude-1",
        "sent",
        None,
    )
    assert sent["messageId"]


def test_the_record_keeps_the_resolver_apart_from_the_recipient() -> None:
    twin = Agent("claude-2", "Claude Code")
    agents = ScriptedAgents(CLAUDE, twin)
    lens = headless(SALES, agents=agents)
    lens.choose_agent(twin.id)
    request = lens.select("chart", "Why is the bar so short?")

    lens.resolve(
        lens.requests[request.id], summary="Netted refunds.", author="Claude Code"
    )

    [row] = requested(lens.history())
    assert row["resolvedBy"] == {
        "kind": "agent",
        "source": "name",
        "id": "claude code",
        "name": "Claude Code",
    }
    assert [(sent["agentId"], sent["outcome"]) for sent in row["deliveries"]] == [
        ("claude-2", "sent")
    ]


def test_a_runtime_without_messaging_keeps_requests_for_the_agent_to_read() -> None:
    agents = ScriptedAgents(CLAUDE, unavailable=True)
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Why is the bar so short?")

    view = lens.published["agents"]
    assert (view["messaging"], view["agents"], view["deliveries"]) == (False, [], {})
    assert lens.current is not None
    assert lens.current.id == request.id
    assert agents.inbox == {}


def test_commits_within_the_window_go_out_as_one_message() -> None:
    agents = ScriptedAgents(CLAUDE)
    sent = threading.Event()
    outbox = Outbox(
        agents,
        clock=lambda: "2026-11-09T10:00:00+00:00",
        is_open=lambda _id: True,
        delivered=lambda *_: sent.set(),
        start=lambda run: threading.Thread(target=run, daemon=True).start(),
        window=0.2,
    )
    outbox.observe()
    for number in range(3):
        outbox.commit(
            Outgoing(
                f"selection-{number}",
                f"S{number}",
                f"Note {number}",
                f"e-{number:016x}",
            )
        )

    assert sent.wait(5)
    outbox.stop()
    [message] = agents.inbox["claude-1"]
    assert [item["label"] for item in message["requests"]] == ["S0", "S1", "S2"]


def test_every_message_stays_well_under_the_host_limit() -> None:
    agents = ScriptedAgents(CLAUDE)
    delivered: list[tuple[Outgoing, ...]] = []
    outbox = _outbox(
        agents, delivered=lambda carried, _outcome: delivered.append(carried)
    )
    outbox.observe()
    worst = "\u0001" + "語" * 4_000
    for number in range(40):
        outbox.commit(
            Outgoing(
                f"selection-{number}-{'x' * 200}",
                f"S{number}",
                worst,
                f"e-{number:016x}",
                cells=tuple((f"cell-{n}-{'名' * 100}", "名" * 100) for n in range(12)),
            )
        )
    outbox.flush()

    messages = agents.inbox["claude-1"]
    sizes = [
        len(json.dumps(message, ensure_ascii=False).encode()) for message in messages
    ]
    assert max(sizes) <= MAX_MESSAGE_BYTES // 2
    assert [request.id for carried in delivered for request in carried] == [
        f"selection-{number}-{'x' * 200}" for number in range(40)
    ]


class _Interrupting(ScriptedAgents):
    """Agents whose send lets the analyst save the note again while it runs."""

    def __init__(self, *agents: Agent) -> None:
        super().__init__(*agents)
        self.during_send: Callable[[], None] = lambda: None

    def send(self, message: Mapping[str, object], *, to: str) -> str:
        self.during_send()
        return super().send(message, to=to)


def test_reopening_during_a_send_delivers_the_reopened_request() -> None:
    agents = _Interrupting()
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Check the total")

    def reopen() -> None:
        agents.during_send = lambda: None
        lens.resolve(request, summary="Checked")
        lens.reopen(request)

    agents.during_send = reopen
    agents.connect(CLAUDE)

    assert [
        [item["id"] for item in message["requests"]]
        for message in agents.inbox[CLAUDE.id]
    ] == [[request.id], [request.id]]


def test_a_send_in_flight_when_its_request_reopens_stays_with_its_opening() -> None:
    agents = _Interrupting()
    lens = headless(SALES, agents=agents)
    request = lens.select("chart", "Check the total")

    def reopen() -> None:
        agents.during_send = lambda: None
        lens.resolve(request, summary="Checked")
        lens.reopen(request)

    agents.during_send = reopen
    agents.connect(CLAUDE)
    lens.resolve(lens.requests[request.id], summary="Checked again")

    sent = [
        (message["requests"][0]["opening"], message)
        for message in agents.inbox[CLAUDE.id]
    ]
    first, second = requested(lens.history())
    assert len(first["deliveries"]) == len(second["deliveries"]) == 1
    assert first["deliveries"][0]["messageId"] != second["deliveries"][0]["messageId"]
    assert lens.journal is not None
    assert [
        (line.opening, line.message_id) for line in lens.journal.read().deliveries
    ] == [
        (opening, row["deliveries"][0]["messageId"])
        for (opening, _message), row in zip(sent, (first, second))
    ]


def test_reopening_during_closed_request_cleanup_keeps_the_new_delivery() -> None:
    agents = ScriptedAgents()
    opened = True
    worker: list[Callable[[], None]] = []
    request = Outgoing("selection-1", "S1", "Check the total", "e-0000000000000001")

    def is_open(_request_id: str) -> bool:
        nonlocal opened
        if not opened:
            # The runtime answered the closed check just before the reopen.
            opened = True
            outbox.commit(request, again=True)
            return False
        return True

    outbox = Outbox(
        agents,
        clock=lambda: "2026-11-09T10:00:00+00:00",
        is_open=is_open,
        delivered=lambda *_: None,
        start=worker.append,
    )
    outbox.observe()
    outbox.commit(request)
    agents.connect(CLAUDE)
    outbox.flush()
    opened = False
    outbox.flush()
    outbox.flush()

    assert len(agents.inbox[CLAUDE.id]) == 2


def _outbox(
    agents: ScriptedAgents,
    *,
    delivered: Callable[[tuple[Outgoing, ...], Delivery], None] = lambda *_: None,
    introduces: Callable[[], bool] = lambda: False,
) -> Outbox:
    return Outbox(
        agents,
        clock=lambda: "2026-11-09T10:00:00+00:00",
        is_open=lambda _id: True,
        delivered=delivered,
        introduces=introduces,
    )


def test_a_note_saved_while_its_message_leaves_is_not_sent_again() -> None:
    agents = _Interrupting(CLAUDE)
    outbox = _outbox(agents)
    outbox.observe()
    agents.during_send = lambda: (
        setattr(agents, "during_send", lambda: None),
        outbox.commit(
            Outgoing("selection-1", "S1", "Why is it short now?", "e-0000000000000002")
        ),
    )[0]

    outbox.commit(
        Outgoing("selection-1", "S1", "Why is it short?", "e-0000000000000001")
    )
    outbox.flush()

    assert len(agents.inbox["claude-1"]) == 1
    assert outbox.snapshot().deliveries["selection-1"].state == "sent"


def test_a_request_committed_while_another_leaves_goes_out_next() -> None:
    agents = _Interrupting(CLAUDE)
    outbox = _outbox(agents)
    outbox.observe()
    agents.during_send = lambda: (
        setattr(agents, "during_send", lambda: None),
        outbox.commit(
            Outgoing("selection-2", "S2", "And this one?", "e-0000000000000003")
        ),
    )[0]

    outbox.commit(
        Outgoing("selection-1", "S1", "Why is it short?", "e-0000000000000001")
    )

    assert [
        [item["note"] for item in message["requests"]]
        for message in agents.inbox["claude-1"]
    ] == [["Why is it short?"], ["And this one?"]]


def test_a_reopen_after_the_open_check_flushes_before_return() -> None:
    agents = ScriptedAgents(CLAUDE)
    original = Outgoing("selection-1", "S1", "Check the total", "e-0000000000000001")
    reopened = Outgoing(
        original.id, "S1", "Check the revised total", "e-0000000000000002"
    )
    closed = True

    def is_open(_request_id: str) -> bool:
        nonlocal closed
        if closed:
            # The first lookup observed the resolution just before the reopen.
            closed = False
            outbox.commit(reopened, again=True)
            return False
        return True

    outbox = Outbox(
        agents,
        clock=lambda: "2026-11-09T10:00:00+00:00",
        is_open=is_open,
        delivered=lambda *_: None,
    )
    outbox.observe()
    outbox.commit(original)

    assert [
        message["requests"][0]["note"] for message in agents.inbox.get(CLAUDE.id, [])
    ] == [reopened.note]


def test_a_commit_during_delivery_notification_flushes_before_return() -> None:
    agents = ScriptedAgents(CLAUDE)

    def delivered(carried: tuple[Outgoing, ...], _outcome: Delivery) -> None:
        if [request.id for request in carried] == ["first"]:
            outbox.commit(
                Outgoing("second", "S2", "Check refunds", "e-0000000000000002")
            )

    outbox = _outbox(agents, delivered=delivered)
    outbox.observe()
    outbox.commit(Outgoing("first", "S1", "Check the total", "e-0000000000000001"))

    assert [
        [item["id"] for item in message["requests"]]
        for message in agents.inbox[CLAUDE.id]
    ] == [["first"], ["second"]]


def test_the_view_bounds_what_the_widget_shows() -> None:
    agents = ScriptedAgents(Agent("claude-1", "𝒞" * 300))
    agents.fail("x" * 5_000)
    outbox = _outbox(agents)
    outbox.observe()

    outbox.commit(Outgoing("selection-1", "S1", "Why?", "e-0000000000000001"))

    [agent] = agent_payload(outbox.snapshot())["agents"]
    delivery = agent_payload(outbox.snapshot())["deliveries"]["selection-1"]
    assert len(agent["name"].encode("utf-16-le")) // 2 <= 256
    assert len(delivery["error"]) <= 500


class _ScriptedDriver:
    def __init__(self) -> None:
        self._agents = ScriptedAgents()
        self._seen: tuple[Agent, ...] | None = None

    @property
    def messenger(self) -> ScriptedAgents:
        return self._agents

    def connect(self, name: str) -> Agent:
        agent = Agent(f"scripted-{name}", name)
        self._agents.connect(agent)
        return agent

    def leave(self, agent: Agent) -> None:
        self._agents.leave(agent.id)

    def received(self, agent: Agent) -> list[dict[str, Any]]:
        return list(self._agents.inbox.get(agent.id, []))

    def observe(self) -> Callable[[], None]:
        def seen(agents: tuple[Agent, ...]) -> None:
            self._seen = agents

        return self._agents.observe(seen)

    def observed(self) -> tuple[Agent, ...] | None:
        return self._seen


class TestScriptedAgentsContract(AgentsContract):
    @pytest.fixture
    def agents(self) -> _ScriptedDriver:
        return _ScriptedDriver()


PROMPT = "Pair with me on this running marimo notebook.\n\nURL: http://127.0.0.1:2718"


@pytest.mark.parametrize("unavailable", [False, True])
def test_the_view_shows_the_offered_pair_prompt_with_or_without_messaging(
    unavailable: bool,
) -> None:
    outbox = Outbox(
        ScriptedAgents(unavailable=unavailable),
        clock=lambda: "2026-11-09T10:00:00+00:00",
        is_open=lambda _id: True,
        delivered=lambda *_: None,
    )
    outbox.observe()
    state = outbox.snapshot()
    assert agent_payload(state, PROMPT)["pair"] == PROMPT
    assert agent_payload(state)["pair"] is None
    assert state.messaging is not unavailable
