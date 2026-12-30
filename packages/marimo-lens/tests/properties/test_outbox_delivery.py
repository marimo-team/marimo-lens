import json

from hypothesis import given
from hypothesis import strategies as st
from marimo_lens._adapters.memory.agents import ScriptedAgents
from marimo_lens._compose.headless import ticking_clock
from marimo_lens._core.ports import Agent
from marimo_lens._core.services.outbox import Outbox, Outgoing, fitted

from tests.support.strategies import NOTES


@given(
    count=st.integers(1, 18),
    text=st.one_of(NOTES, st.sampled_from(["界" * 1_001, "\0" * 1_200, "👩" * 510])),
    closed=st.sets(st.integers(0, 17), max_size=4),
)
def test_committed_open_requests_arrive_in_bounded_messages(
    count: int, text: str, closed: set[int]
) -> None:
    agent = Agent("lee", "Lee")
    batch = [
        Outgoing(f"r{i}", f"S{i + 1}", text, f"e-{i:016x}", cells=(("data", None),))
        for i in range(count)
    ]
    carried, message = fitted(batch, agent)
    assert carried and list(carried) == batch[: len(carried)]
    assert [row["id"] for row in message["requests"]] == [row.id for row in carried]
    assert len(json.dumps(message, ensure_ascii=False).encode()) <= 32_768
    agents = ScriptedAgents()
    open_ids = {row.id for i, row in enumerate(batch) if i not in closed}
    outbox = Outbox(
        agents,
        clock=ticking_clock(),
        is_open=open_ids.__contains__,
        delivered=lambda *_: None,
    )
    outbox.observe()
    for row in batch:
        outbox.commit(row)
    agents.connect(agent)
    messages = agents.inbox.get(agent.id, [])
    assert [req["id"] for msg in messages for req in msg["requests"]] == [
        row.id for row in batch if row.id in open_ids
    ]
    assert all(
        len(json.dumps(msg, ensure_ascii=False).encode()) <= 32_768 for msg in messages
    )


@given(notes=st.lists(NOTES, min_size=1, max_size=10), retry=st.integers(0, 9))
def test_reconnecting_retries_failed_deliveries_once(
    notes: list[str], retry: int
) -> None:
    lee = Agent("lee", "Lee")
    agents = ScriptedAgents(lee, Agent("ana", "Ana"))
    outbox = Outbox(
        agents, clock=ticking_clock(), is_open=lambda _: True, delivered=lambda *_: None
    )
    stop = outbox.observe()
    batch = [
        Outgoing(f"r{i}", None, note, f"e-{i:016x}") for i, note in enumerate(notes)
    ]
    for row in batch:
        outbox.commit(row)
    agents.fail("offline")
    outbox.choose(lee.id)
    assert not agents.inbox
    agents.fail(None)
    agents.connect(lee)
    outbox.commit(batch[retry % len(batch)])
    assert [r["id"] for m in agents.inbox[lee.id] for r in m["requests"]] == [
        row.id for row in batch
    ]
    stop()
