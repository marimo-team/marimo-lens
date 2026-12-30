"""Compose a Lens from in-memory adapters, for tests, scenarios, and development.

`headless()` wires a `ScriptedNotebook` as the notebook's host and
kernel, a `MemoryJournal` as its record, `ScriptedAgents` as the agents
connected to it when a script passes them, and a clock that a script
controls. Its outbox sends at once, so a script reads each message as soon as
the analyst commits a request. The Lens it returns has the public API of `Lens`, and the
analyst's side, selections and Done, runs through the same session calls
the browser's commands make. Nothing here imports marimo.
"""

from __future__ import annotations

import itertools
import threading
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

from .._adapters.anywidget.agents import agent_payload
from .._adapters.ids import SequentialIds
from .._adapters.memory.agents import ScriptedAgents
from .._adapters.memory.journal import MemoryJournal
from .._adapters.memory.notebook import ScriptedNotebook
from .._core.context.calls import LIVE_READER
from .._core.identity import os_person
from .._core.ports import Clock, Ids, IntentSource
from .._core.record.lines import RecordActor
from .._core.request import Request
from .._core.schema.selection import SelectionInput
from .._core.services.outbox import Outbox
from .._core.services.runtime import LensRuntime
from .._core.services.session import LensSession
from .._facade import LensWrites

ANALYST = os_person("péter").model_copy(update={"name": "Péter"})


def ticking_clock(start: str = "2026-11-08T13:30:00+00:00", step: float = 1.0) -> Clock:
    """A clock that moves `step` seconds forward on each read, from `start`."""

    origin = datetime.fromisoformat(start).astimezone(UTC)
    ticks = itertools.count()
    return lambda: (origin + timedelta(seconds=step * next(ticks))).isoformat()


class HeadlessLens(LensWrites):
    """A Lens over a scripted notebook, which keeps what it publishes.

    `published` holds the last value of each trait the browser would
    receive: `state`, `requests`, `cell_names`, and
    `agents`.
    `journal` is the record.
    """

    _reader = LIVE_READER

    def __init__(
        self,
        notebook: ScriptedNotebook,
        *,
        journal: MemoryJournal,
        clock: Clock,
        ids: Ids,
        analyst: RecordActor,
        intent: Sequence[IntentSource] = (),
        agents: ScriptedAgents | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._lens_closed = False
        self._teardown = ExitStack()
        self.notebook = notebook
        self.published: dict[str, Any] = {}
        self._clock = clock
        self._ids = ids
        self._labels = itertools.count(1)
        self._setup = (analyst, tuple(intent), agents)
        self.journal = journal
        runtime = LensRuntime(analyst=analyst, ids=ids, journal=journal)
        self._session = LensSession(
            runtime,
            notebook,
            owner="headless",
            publish=self._keep("state"),
            publish_requests=self._keep("requests"),
            publish_cell_names=self._keep("cell_names"),
            analyst=analyst,
            clock=clock,
            intent=intent,
        )
        runtime.follow("headless", notebook.open)
        self._teardown.callback(runtime.unfollow, "headless")
        self.agents = agents
        if agents is not None:
            outbox = runtime.message(
                lambda opened: Outbox(
                    agents,
                    clock=clock,
                    is_open=opened.is_open,
                    delivered=opened.deliver,
                    introduces=opened.holds_changes,
                )
            )
            self._teardown.callback(
                outbox.watch(
                    lambda: self._keep("agents")(agent_payload(outbox.snapshot()))
                )
            )
            self._teardown.callback(outbox.observe())
            self.published["agents"] = agent_payload(outbox.snapshot())
        self._session.prepare()

    def _keep(self, trait: str) -> Callable[[Any], None]:
        def publish(value: Any) -> None:
            self.published[trait] = value

        return publish

    def select(self, cell_id: str, note: str, *, saved: bool = True) -> Request:
        """Select a cell's output as the analyst does, and return the request it opens.

        With `saved` False the analyst has drawn the mark and not saved its note.
        """

        number = next(self._labels)
        with self._lock:
            self._require_open()
            _state, selection = self._session.put_selection(
                SelectionInput.model_validate(
                    {
                        "id": f"selection-{number}",
                        "label": f"S{self._session.state.next_label}",
                        "note": note,
                        "description": {"label": f"Cell {cell_id}"},
                        "target": {
                            "kind": "notebook",
                            "cellIds": [cell_id],
                            "documentId": "headless",
                            "documentPath": "/",
                        },
                        "createdAt": self._clock(),
                        "anchor": {"kind": "point", "x": 0.5, "y": 0.5},
                        "snapshot": {"status": "pending"},
                    }
                ),
                image_action="clear",
                expected_revision=self._session.state.revision,
                image=None,
                commit=saved,
            )
            return self._session.requests()[selection.id]

    def save_note(self, request: Request, note: str) -> None:
        """Change a selection request's note and save it, as the analyst does in its editor."""

        with self._lock:
            self._require_open()
            record = self._session.state.record(request.id)
            if record is None:
                raise KeyError(request.id)
            self._session.put_selection(
                SelectionInput.model_validate(
                    {**record.selection.model_dump(by_alias=True), "note": note}
                ),
                image_action="preserve",
                expected_revision=self._session.state.revision,
                image=None,
                commit=True,
            )

    def reopen(self, request: Request | str) -> None:
        """Reopen a resolved or interrupted selection request from the sheet, as the analyst does."""

        request_id = request if isinstance(request, str) else request.id
        with self._lock:
            self._require_open()
            entry = next(
                (row for row in self.published["requests"] if row["id"] == request_id),
                None,
            )
            if entry is None or "selection" not in entry:
                raise KeyError(request_id)
            self._session.reopen_selection(
                request_id,
                opening=entry["opening"],
                document={"documentId": "headless", "documentPath": "/"},
                expected_revision=self._session.state.revision,
            )

    def choose_agent(self, agent_id: str | None) -> None:
        """Choose the agent that receives committed requests, as the analyst does in the sheet."""

        with self._lock:
            self._require_open()
            self._session.choose_agent(agent_id)

    def done(self, request: Request) -> None:
        """Mark a resolved request's receipt Done, as the analyst does in the sheet."""

        with self._lock:
            self._require_open()
            self._session.read_reply(request.opening)

    def restart(self) -> HeadlessLens:
        """End this kernel and return a Lens in a new kernel over the same notebook and record.

        The requests open here stay open in the record, as when a kernel
        stops, so the new Lens lists them as interrupted.
        """

        with self._lock:
            self._require_open()
            self._lens_closed = True
            runtime = self._session.runtime
            runtime.end()
            self._teardown.close()
        analyst, intent, agents = self._setup
        restarted = HeadlessLens(
            self.notebook,
            journal=self.journal,
            clock=self._clock,
            ids=self._ids,
            analyst=analyst,
            intent=intent,
            agents=agents,
        )
        restarted._labels = self._labels
        return restarted

    def close(self) -> None:
        with self._lock:
            if self._lens_closed:
                return
            self._lens_closed = True
            self._session.close()
            self._teardown.close()


def headless(
    cells: Sequence[tuple[str, str] | tuple[str, str, str | None]],
    *,
    clock: Clock | None = None,
    analyst: RecordActor = ANALYST,
    intent: Sequence[IntentSource] = (),
    agents: ScriptedAgents | None = None,
) -> HeadlessLens:
    """Return a Lens over a scripted notebook of `cells`, each `(id, code, name)`.

    With `agents`, the Lens sends the requests the analyst commits to them.
    """

    ticking = ticking_clock() if clock is None else clock
    return HeadlessLens(
        ScriptedNotebook(cells, clock=ticking),
        journal=MemoryJournal(),
        clock=ticking,
        ids=SequentialIds(),
        analyst=analyst,
        intent=intent,
        agents=agents,
    )
