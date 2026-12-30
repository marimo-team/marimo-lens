"""Follow scripted notebook streams built from the host protocol's examples."""

from __future__ import annotations

import json
import os
import pathlib
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from typing import TypeAlias

import psutil
import pytest
from marimo_lens._adapters.marimo_host import stream
from marimo_lens._adapters.marimo_host.discovery import find_host
from marimo_lens._adapters.marimo_host.stream import Bound, Follower
from marimo_lens._adapters.marimo_host.transport import Endpoint, NoHost
from marimo_lens._core.notebook.document import CellAnalysis
from marimo_lens._core.ports import (
    UNKNOWN_CAUSE,
    Analyzed,
    Cause,
    DocumentChanged,
    Lost,
    NotebookEvent,
    Reset,
)

from tests.contracts.stream import Recorder
from tests.support.host import host_records, use_state
from tests.support.scripted_host import ScriptedHost, events, fixture, until_ready

SNAPSHOT = until_ready(fixture("notebook-events.sse"))
# The scratch run that the snapshot shows running completes live.
SCRATCH_DONE = [
    event for event in events(fixture("notebook-events.sse")) if "id: 98" in event
]
EDITS = events(fixture("edits.sse"))
RESTORED = json.loads(fixture("execution-restored.json"))
WITHHELD = json.loads(fixture("cell-withheld.json"))


def frame(name: str, data: object, *, id: int | None = None) -> str:
    cursor = "" if id is None else f"id: {id}\n"
    return f"{cursor}event: {name}\ndata: {json.dumps(data)}\n\n"


def ready(id: int = 95) -> str:
    return frame("ready", {}, id=id)


def cells_of(event: NotebookEvent) -> dict[str, str | None]:
    assert not isinstance(event, Lost)
    return {cell.id: cell.code for cell in event.document.cells.values()}


@pytest.fixture
def host() -> Iterator[ScriptedHost]:
    host = ScriptedHost()
    yield host
    host.close()


Follow: TypeAlias = Callable[..., tuple[Follower, Recorder]]


@pytest.fixture
def follow(host: ScriptedHost, monkeypatch: pytest.MonkeyPatch) -> Iterator[Follow]:
    monkeypatch.setattr(stream, "RETRY_SECONDS", (0.01,))
    followers: list[Follower] = []

    def start(*, bound: Bound = lambda _endpoint: None) -> tuple[Follower, Recorder]:
        recorder = Recorder()
        follower = Follower(
            lambda: host.endpoint, recorder, identity="lens-test", bound=bound
        )
        followers.append(follower)
        return follower, recorder

    yield start
    for follower in followers:
        follower.stop()


@pytest.mark.parametrize("document_first", [False, True])
def test_the_snapshot_document_holds_every_cell_whatever_order_its_records_arrive(
    host: ScriptedHost,
    follow: Follow,
    document_first: bool,
) -> None:
    # The host spec lets a snapshot's document come before or after its cells.
    snapshot = sorted(SNAPSHOT, key=lambda event: "event: document" not in event)
    host.script(*(snapshot if document_first else SNAPSHOT), ready(), hold=True)
    _follower, recorder = follow()

    first = recorder.wait(lambda _event: True)

    assert isinstance(first, Reset)
    assert cells_of(first) == {
        "c1": "import marimo as mo",
        "c3": "x = 21",
        "k7f2": "y = x * 2",
    }
    assert first.document.version == 1


def test_a_live_change_shows_once_its_document_arrives(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(), *EDITS, hold=True)
    _follower, recorder = follow()

    changed = recorder.wait(lambda event: isinstance(event, DocumentChanged))

    assert isinstance(changed, DocumentChanged)
    assert cells_of(changed) == {
        "c1": "import marimo as mo",
        "c2": "print('hi')",
        "c3": "x = 22",
    }
    assert changed.cause == UNKNOWN_CAUSE


def test_a_stream_that_ends_before_ready_delivers_lost(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT)
    host.script(*SNAPSHOT, ready(), hold=True)
    _follower, recorder = follow()

    recorder.wait(lambda event: isinstance(event, Reset))

    assert [type(event) for event in recorder.events] == [Lost, Reset]


def test_a_stream_that_ends_delivers_lost_and_resumes_from_its_cursor(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(95))
    host.script(ready(95), hold=True)
    _follower, recorder = follow()

    connections = host.wait_connections(2)
    recorder.wait(lambda event: len(recorder.events) >= 3)

    assert [type(event) for event in recorder.events][:2] == [Reset, Lost]
    assert "Last-Event-ID" not in connections[0].headers
    assert connections[1].headers["Last-Event-ID"] == "95"


def test_reset_drops_the_cursor_and_records_until_the_fresh_snapshot(
    host: ScriptedHost, follow: Follow
) -> None:
    fresh = [
        event.replace('"order":["c1","c3","k7f2"]', '"order":["c1","c3"]')
        for event in SNAPSHOT
        if '"id":"k7f2"' not in event
    ]
    host.script(*SNAPSHOT, ready(95))
    host.script(frame("reset", {}), *fresh, ready(57))
    host.script(ready(57), hold=True)
    _follower, recorder = follow()

    connections = host.wait_connections(3)
    recorder.wait(lambda event: len(recorder.events) >= 5)

    reset = recorder.events.index(
        next(e for e in recorder.events if isinstance(e, Lost) and "over" in e.reason)
    )
    rebuilt = next(e for e in recorder.events[reset:] if isinstance(e, Reset))
    assert cells_of(rebuilt) == {"c1": "import marimo as mo", "c3": "x = 21"}
    assert connections[2].headers["Last-Event-ID"] == "57"


def test_a_live_reset_gives_no_cursor_until_the_fresh_snapshot_is_ready(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(95), frame("reset", {}), SNAPSHOT[0])
    host.script(*SNAPSHOT, ready(200))
    host.script(ready(200), hold=True)
    follow()

    connections = host.wait_connections(3)

    assert "Last-Event-ID" not in connections[1].headers
    assert connections[2].headers["Last-Event-ID"] == "200"


def test_read_now_refuses_a_stream_that_ends_before_ready(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(), hold=True)
    follower, recorder = follow()
    recorder.wait(lambda event: isinstance(event, Reset))
    document_first = sorted(SNAPSHOT, key=lambda event: "event: document" not in event)
    host.script(*document_first[:1])

    with pytest.raises(ConnectionError, match="before ready"):
        follower.read_now()


def test_find_host_refuses_a_catalog_that_ends_before_ready(
    host: ScriptedHost,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "forecasting" / "forecasts.py"
    notebook.parent.mkdir()
    notebook.touch()
    catalog = until_ready(fixture("events.sse"))
    host.script(
        *(
            event.replace("/Users/me/forecasting", notebook.parent.as_posix())
            for event in catalog
        )
    )
    _host_record(tmp_path, host)
    use_state(monkeypatch, tmp_path)

    with pytest.raises(NoHost, match="before ready"):
        find_host(notebook)


def test_find_host_reads_a_catalog_with_values_a_later_host_adds(
    host: ScriptedHost,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "forecasting" / "forecasts.py"
    notebook.parent.mkdir()
    notebook.touch()
    host.script(
        *(
            event.replace("/Users/me/forecasting", notebook.parent.as_posix())
            .replace('"status":"indexed"', '"status":"paused","shared":true')
            .replace('"notebook.update"', '"notebook.fork"')
            for event in until_ready(fixture("events.sse"))
        ),
        ready(),
    )
    _host_record(tmp_path, host)
    use_state(monkeypatch, tmp_path)

    assert find_host(notebook).notebook_id == "n1"


def _host_record(state: pathlib.Path, host: ScriptedHost) -> None:
    """The upstream host record, naming this process and the scripted host."""

    records = host_records(state)
    records.mkdir(parents=True)
    os.chmod(records, 0o700)
    me = psutil.Process()
    record = {
        **json.loads(fixture("record.json")),
        "process": {
            "pid": me.pid,
            "started_at": datetime.fromtimestamp(me.create_time(), tz=UTC).isoformat(),
        },
        "url": host.endpoint.url,
        "token": host.endpoint.token,
    }
    path = records / "host.json"
    path.write_text(json.dumps(record))
    os.chmod(path, 0o600)


def test_a_resume_delivers_its_net_change_at_ready_with_no_cause(
    host: ScriptedHost, follow: Follow
) -> None:
    # On resume the host may compact the edit's group: here it omits the
    # document that ended the edit, and the save's document follows.
    compacted = [event for event in EDITS if "id: 113" not in event]
    host.script(*SNAPSHOT, ready(95))
    host.script(*compacted, ready(114), hold=True)
    _follower, recorder = follow()

    recorder.wait(lambda event: len(recorder.events) >= 3)

    assert [type(event) for event in recorder.events] == [Reset, Lost, Reset]
    assert cells_of(recorder.events[2]) == {
        "c1": "import marimo as mo",
        "c2": "print('hi')",
        "c3": "x = 22",
    }
    assert host.connections[1].headers["Last-Event-ID"] == "95"


def test_a_resume_keeps_each_cursor_it_received(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(95))
    host.script(*EDITS[:2])
    host.script(*EDITS[2:], ready(114), hold=True)
    _follower, recorder = follow()

    connections = host.wait_connections(3)
    recorder.wait(lambda event: len(recorder.events) >= 4)

    assert connections[2].headers["Last-Event-ID"] == "111"
    assert [type(event) for event in recorder.events] == [Reset, Lost, Lost, Reset]
    assert cells_of(recorder.events[3]) == {
        "c1": "import marimo as mo",
        "c2": "print('hi')",
        "c3": "x = 22",
    }


def test_withheld_source_stays_apart_from_an_empty_cell(
    host: ScriptedHost, follow: Follow
) -> None:
    empty = {**WITHHELD, "id": "c1", "code": ""}
    snapshot = [
        frame("cell", {"cell": WITHHELD})
        if '"id":"c3"' in event
        else frame("cell", {"cell": empty})
        if '"id":"c1"' in event
        else event
        for event in SNAPSHOT
    ]
    host.script(*snapshot, ready(), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert cells_of(reset) == {"c1": "", "c3": None, "k7f2": "y = x * 2"}


def _execution(id: str, outcome: Mapping[str, object]) -> str:
    completed = {
        "status": "completed",
        "started_at": None,
        "completed_at": "2026-10-01T09:22:01Z",
        "outcome": outcome,
        "depends_on": {},
    }
    execution = {**RESTORED, "id": id, "code_fingerprint": "43e1a529dbae470b"}
    return frame("execution", {"execution": {**execution, "state": completed}})


def _change(code: str, *, saved: bool = False) -> list[str]:
    """A request-less edit of c3: as a code mode run makes it, or `saved`, as the file's."""

    [cell] = [event for event in SNAPSHOT if '"id":"c3"' in event]
    [event] = [event for event in SNAPSHOT if "event: document" in event]
    document = json.loads(event.partition("data: ")[2])["document"]
    document["saved_etag"] = document["etag"] if saved else "0000000000000000"
    return [
        cell.replace('"x = 21"', json.dumps(code)),
        frame("document", {"document": document}),
    ]


def test_a_superseded_execution_leaves_the_retained_result_with_its_cell(
    host: ScriptedHost, follow: Follow
) -> None:
    superseded = {
        "kind": "skipped",
        "reason": "superseded",
        "message": "A later execution of this cell replaced it",
        "related": [],
    }
    host.script(
        *SNAPSHOT,
        frame("execution", {"execution": RESTORED}),
        ready(),
        _execution("e2", superseded),
        frame("execution.removed", {"id": "e2"}),
        *_change("x = 21"),
        hold=True,
    )
    _follower, recorder = follow()

    changed = recorder.wait(lambda event: isinstance(event, DocumentChanged))

    assert isinstance(changed, DocumentChanged)
    assert changed.document.cells["c3"].ran == "0f71456db2ea83f4"


@pytest.mark.parametrize(("state", "credited"), [("queued", False), ("running", True)])
def test_a_change_with_no_request_names_only_a_running_code_run(
    host: ScriptedHost,
    follow: Follow,
    state: str,
    credited: bool,
) -> None:
    [scratch] = [event for event in SNAPSHOT if "event: run\n" in event]
    status = {"status": state, "started_at": "2026-10-01T09:22:00Z"}
    if state == "queued":
        del status["started_at"]
    later = scratch.replace("run-scratch", "run-later").replace(
        '{"status":"running","started_at":"2026-10-01T09:20:01Z"}', json.dumps(status)
    )
    host.script(*SNAPSHOT, ready(), later, *SCRATCH_DONE, *_change("x = 23"), hold=True)
    _follower, recorder = follow()

    changed = recorder.wait(lambda event: isinstance(event, DocumentChanged))

    assert isinstance(changed, DocumentChanged)
    assert changed.cause.run == ("run-later" if credited else None)


@pytest.mark.parametrize("saved", [False, True], ids=["unsaved", "saved"])
def test_a_change_with_no_request_that_arrives_saved_comes_from_the_file(
    host: ScriptedHost, follow: Follow, saved: bool
) -> None:
    host.script(*SNAPSHOT, ready(), *_change("x = 23", saved=saved), hold=True)
    _follower, recorder = follow()

    changed = recorder.wait(lambda event: isinstance(event, DocumentChanged))

    assert isinstance(changed, DocumentChanged)
    assert changed.cause == (
        Cause(from_file=True) if saved else Cause(run="run-scratch")
    )


ETAG = "e59d9c2af02f5814"
"""The etag of the snapshot's document."""

ANALYZED: dict[str, dict[str, object]] = {
    "c1": {"defs": ["mo"], "refs": [], "diagnostics": [], "parents": []},
    "c3": {"defs": ["x"], "refs": [], "diagnostics": [], "parents": []},
    "k7f2": {"defs": ["y"], "refs": ["x"], "diagnostics": [], "parents": ["c3"]},
}
"""The upstream analysis example's cells, which describe the snapshot's document."""


def analysis(**changes: object) -> str:
    message = {"notebook_id": "n1", "document_etag": ETAG, "cells": ANALYZED}
    return frame("analysis", {"analysis": {**message, **changes}})


def analyzed_cells(**parents: list[str] | None) -> dict[str, object]:
    """The fixture's analysis cells, with each named cell's `parents` replaced, None omitting it."""

    cells: dict[str, object] = {}
    for cell_id, analyzed in ANALYZED.items():
        cell = dict(analyzed)
        if cell_id in parents:
            if parents[cell_id] is None:
                del cell["parents"]
            else:
                cell["parents"] = parents[cell_id]
        cells[cell_id] = cell
    return cells


def test_the_snapshot_document_carries_the_analysis_of_its_revision(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, analysis(), ready(), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    assert reset.document.etag == ETAG
    assert reset.document.analysis == {
        "c1": CellAnalysis(defs=("mo",), refs=(), parents=()),
        "c3": CellAnalysis(defs=("x",), refs=(), parents=()),
        "k7f2": CellAnalysis(defs=("y",), refs=("x",), parents=("c3",)),
    }


def test_an_analysis_of_another_revision_describes_no_document(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(
        *SNAPSHOT, analysis(document_etag="0000000000000000"), ready(), hold=True
    )
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    assert reset.document.analysis is None


@pytest.mark.parametrize(
    "parents",
    [{"c3": None}, {"k7f2": ["c3", "gone"]}],
    ids=["a cell omits its parents", "a parent the document lacks"],
)
def test_an_analysis_without_a_whole_graph_keeps_names_and_no_parents(
    host: ScriptedHost, follow: Follow, parents: dict[str, list[str] | None]
) -> None:
    host.script(
        *SNAPSHOT, analysis(cells=analyzed_cells(**parents)), ready(), hold=True
    )
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    assert reset.document.analysis is not None
    assert reset.document.analysis["k7f2"] == CellAnalysis(
        defs=("y",), refs=("x",), parents=None
    )
    assert all(cell.parents is None for cell in reset.document.analysis.values())


def test_an_analysis_that_leaves_out_a_cell_describes_no_document(
    host: ScriptedHost, follow: Follow
) -> None:
    cells = analyzed_cells()
    del cells["k7f2"]
    host.script(*SNAPSHOT, analysis(cells=cells), ready(), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    assert reset.document.analysis is None


def test_a_dependency_cycle_stays_as_the_host_reports_it(
    host: ScriptedHost, follow: Follow
) -> None:
    cycle = analyzed_cells(c3=["k7f2"], k7f2=["c3"])
    host.script(*SNAPSHOT, analysis(cells=cycle), ready(), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    assert reset.document.analysis is not None
    assert reset.document.analysis["c3"].parents == ("k7f2",)
    assert reset.document.analysis["k7f2"].parents == ("c3",)


def test_an_analysis_after_ready_arrives_as_analyzed_and_changes_no_code(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(), analysis(), hold=True)
    _follower, recorder = follow()

    late = recorder.wait(lambda event: isinstance(event, Analyzed))

    assert isinstance(late, Analyzed)
    reset = recorder.events[0]
    assert isinstance(reset, Reset)
    assert reset.document.analysis is None
    assert cells_of(late) == cells_of(reset)
    assert late.document.analysis is not None
    assert [type(event) for event in recorder.events] == [Reset, Analyzed]


def test_a_live_edit_leaves_the_earlier_analysis_behind(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, analysis(), ready(), *EDITS, hold=True)
    _follower, recorder = follow()

    changed = recorder.wait(lambda event: isinstance(event, DocumentChanged))

    assert isinstance(changed, DocumentChanged)
    assert changed.document.etag != ETAG
    assert changed.document.analysis is None


@pytest.mark.parametrize("status", [401, 500, 503])
def test_a_refused_connection_keeps_the_kinds_and_the_cursor_of_the_next(
    host: ScriptedHost, follow: Follow, status: int
) -> None:
    host.script(*SNAPSHOT, ready(95))
    host.script(status=status)
    host.script(ready(95), hold=True)
    _follower, recorder = follow()

    first, refused, resumed = host.wait_connections(3)
    recorder.wait(lambda _event: len(recorder.events) >= 4)

    assert "analysis" in first.path
    assert refused.path == resumed.path == first.path
    assert refused.headers["Last-Event-ID"] == "95"
    assert resumed.headers["Last-Event-ID"] == "95"
    assert [type(event) for event in recorder.events] == [Reset, Lost, Lost, Reset]


def test_a_read_the_host_refuses_leaves_the_live_stream_s_kinds(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(95), hold=True)
    follower, recorder = follow()
    recorder.wait(lambda event: isinstance(event, Reset))
    host.script(status=500)

    with pytest.raises(Exception, match="500"):
        follower.read_now()
    host.script(ready(95), hold=True)
    host.break_connection()

    first, _read, resumed = host.wait_connections(3)
    assert resumed.path == first.path
    assert resumed.headers["Last-Event-ID"] == "95"


def test_connections_that_break_after_ready_restart_the_retry_delays(
    host: ScriptedHost, follow: Follow, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A second failure in a row would wait longer than this test does.
    monkeypatch.setattr(stream, "RETRY_SECONDS", (0.01, 60.0))
    host.script(*SNAPSHOT, ready(95), hold=True)
    for _ in range(3):
        host.script(ready(95), hold=True)
    _follower, recorder = follow()

    for count in range(1, 4):
        recorder.wait(
            lambda _event, count=count: (
                sum(isinstance(event, Reset) for event in recorder.events) == count
            )
        )
        host.break_connection()

    assert len(host.wait_connections(4)) == 4


def test_a_document_that_orders_a_missing_cell_starts_the_stream_over(
    host: ScriptedHost, follow: Follow
) -> None:
    incomplete = [event for event in SNAPSHOT if '"id":"k7f2"' not in event]
    host.script(*incomplete, ready(95))
    host.script(*SNAPSHOT, ready(57), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    [lost] = [event for event in recorder.events if isinstance(event, Lost)]
    assert "'k7f2'" in lost.reason
    assert "Last-Event-ID" not in host.wait_connections(2)[1].headers
    assert cells_of(reset) == {
        "c1": "import marimo as mo",
        "c3": "x = 21",
        "k7f2": "y = x * 2",
    }


def test_a_malformed_live_record_drops_the_cursor_and_reads_a_fresh_snapshot(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(95), frame("cell", {"cell": {"id": "c3"}}, id=96))
    host.script(*SNAPSHOT, ready(57), hold=True)
    _follower, recorder = follow()

    connections = host.wait_connections(2)
    recorder.wait(lambda event: len(recorder.events) >= 3)

    lost = recorder.events[1]
    assert [type(event) for event in recorder.events] == [Reset, Lost, Reset]
    assert isinstance(lost, Lost) and "cell event" in lost.reason
    assert "Last-Event-ID" not in connections[1].headers


def test_an_event_of_an_unknown_kind_changes_nothing_and_keeps_its_cursor(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(*SNAPSHOT, ready(95), frame("forecast", {"forecast": {}}, id=96))
    host.script(ready(96), hold=True)
    _follower, recorder = follow()

    connections = host.wait_connections(2)
    recorder.wait(lambda event: len(recorder.events) >= 3)

    assert [type(event) for event in recorder.events] == [Reset, Lost, Reset]
    assert connections[1].headers["Last-Event-ID"] == "96"


def _completed(id: str, fingerprint: str, at: str, **depends_on: object) -> str:
    execution = {
        **RESTORED,
        "id": id,
        "code_fingerprint": fingerprint,
        "state": {
            "status": "completed",
            "started_at": at,
            "completed_at": at,
            "outcome": {"kind": "succeeded"},
            "depends_on": depends_on,
        },
    }
    return frame("execution", {"execution": execution})


@pytest.mark.parametrize("newest_first", [False, True])
def test_a_cell_keeps_its_latest_result_whatever_order_a_snapshot_sends(
    host: ScriptedHost, follow: Follow, newest_first: bool
) -> None:
    older = _completed("e-old", "1111111111111111", "2026-10-01T09:20:02Z")
    newer = _completed(
        "e-new",
        "0f71456db2ea83f4",
        "2026-10-01T09:22:01Z",
        z=None,
        mo={"execution_id": "e-mo", "update": 0},
    )
    results = [newer, older] if newest_first else [older, newer]
    host.script(*SNAPSHOT, *results, ready(), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    cell = reset.document.cells["c3"]
    assert (cell.ran, cell.edited) == ("0f71456db2ea83f4", False)
    # The newer result read `mo` at a revision no variable holds.
    assert cell.freshness == "replaced"


# The protocol's freshness example: c3 runs `x = 21` as e12 and binds x,
# and k7f2 runs `y = x * 2` as e13, reading x at e12's revision.
X12 = {"execution_id": "e12", "update": 0}


def _ran(id: str, cell_id: str, fingerprint: str, **depends_on: object) -> str:
    execution = {
        **RESTORED,
        "id": id,
        "cell_id": cell_id,
        "code_fingerprint": fingerprint,
        "state": {**RESTORED["state"], "depends_on": depends_on},
    }
    return frame("execution", {"execution": execution})


def _variable(id: str, name: str, bound_by: str, revision: object) -> str:
    variable = {
        "id": id,
        "name": name,
        "execution_id": bound_by,
        "revision": revision,
        "type": "int",
        "preview": "21",
    }
    return frame("variable", {"variable": variable})


EXAMPLE = [
    _ran("e12", "c3", "0f71456db2ea83f4"),
    _variable("x", "x", "e12", X12),
    _ran("e13", "k7f2", "db2b9ee97e1ecf4c", x=X12),
]


def _edited_c3() -> str:
    [cell] = [event for event in SNAPSHOT if '"id":"c3"' in event]
    return cell.replace('"x = 21"', '"x = 22"').replace(
        "0f71456db2ea83f4", "9a9a9a9a9a9a9a9a"
    )


@pytest.mark.parametrize(
    ("records", "c3", "k7f2"),
    [
        pytest.param(EXAMPLE, "current", "current", id="current"),
        pytest.param(
            [
                *EXAMPLE,
                _variable("x", "x", "e12", {"execution_id": "e12", "update": 1}),
            ],
            "current",
            "updated",
            id="an update advances x",
        ),
        pytest.param([*EXAMPLE, _edited_c3()], "edited", "edited", id="c3 edited"),
        pytest.param(
            [
                *EXAMPLE,
                frame("variable.removed", {"id": "x"}),
                frame("execution.removed", {"id": "e12"}),
                _ran("e14", "c3", "0f71456db2ea83f4"),
                _variable("x2", "x", "e14", {"execution_id": "e14", "update": 0}),
            ],
            "current",
            "replaced",
            id="c3 ran again",
        ),
        pytest.param(
            [*EXAMPLE, frame("execution.removed", {"id": "e12"})],
            "unknown",
            "replaced",
            id="removing e12 drops the x it bound",
        ),
        pytest.param(
            [
                _ran("e12", "c3", "0f71456db2ea83f4"),
                _variable("x", "x", "e12", X12),
                _ran("e13", "k7f2", "db2b9ee97e1ecf4c", x=None),
            ],
            "current",
            "replaced",
            id="a name read unbound is bound now",
        ),
        pytest.param(
            [
                _variable("x", "x", "e-gone", X12),
                _ran("e13", "k7f2", "db2b9ee97e1ecf4c", x=X12),
            ],
            "unknown",
            "unknown",
            id="the execution that bound x is not retained",
        ),
    ],
)
def test_each_result_carries_the_freshness_the_host_protocol_defines(
    host: ScriptedHost,
    follow: Follow,
    records: list[str],
    c3: str,
    k7f2: str,
) -> None:
    host.script(*SNAPSHOT, *records, ready(), hold=True)
    _follower, recorder = follow()

    reset = recorder.wait(lambda event: isinstance(event, Reset))

    assert isinstance(reset, Reset)
    cells = reset.document.cells
    assert (cells["c1"].freshness, cells["c3"].freshness, cells["k7f2"].freshness) == (
        "unknown",
        c3,
        k7f2,
    )


def test_a_live_update_outdates_the_results_that_read_the_value(
    host: ScriptedHost, follow: Follow
) -> None:
    host.script(
        *SNAPSHOT,
        *EXAMPLE,
        ready(),
        _variable("x", "x", "e12", {"execution_id": "e12", "update": 1}),
        *_change("x = 21"),
        hold=True,
    )
    _follower, recorder = follow()

    changed = recorder.wait(lambda event: isinstance(event, DocumentChanged))

    assert isinstance(changed, DocumentChanged)
    assert changed.document.cells["k7f2"].freshness == "updated"


def test_read_now_builds_the_document_the_stream_delivered(
    host: ScriptedHost, follow: Follow
) -> None:
    snapshot = [*SNAPSHOT, frame("execution", {"execution": RESTORED}), analysis()]
    host.script(*snapshot, ready(), hold=True)
    follower, recorder = follow()
    reset = recorder.wait(lambda event: isinstance(event, Reset))
    host.script(*snapshot, ready())

    now = follower.read_now()

    assert isinstance(reset, Reset)
    assert now == reset.document
    assert now is not None and now.analysis is not None
    assert now.cells["c3"].ran == "0f71456db2ea83f4"
    assert "analysis" in host.wait_connections(2)[1].path


def test_the_follower_binds_its_endpoint_at_ready_and_unbinds_a_forgotten_notebook(
    host: ScriptedHost, follow: Follow
) -> None:
    bound: list[Endpoint | None] = []
    host.script(*SNAPSHOT, ready(95))
    # The host answers 404 for a notebook it no longer knows.
    host.script(status=404)
    host.script(*SNAPSHOT, ready(57), hold=True)
    follower, recorder = follow(bound=bound.append)

    recorder.wait(lambda _event: len(bound) >= 3)
    connections = host.wait_connections(3)
    follower.stop()

    assert bound == [host.endpoint, None, host.endpoint, None]
    assert "Last-Event-ID" not in connections[2].headers


def test_versions_restart_only_where_the_host_stops_serving_the_notebook(
    host: ScriptedHost,
) -> None:
    located: list[Endpoint] = []

    def locate() -> Endpoint:
        if not located:
            located.append(host.endpoint)
            raise NoHost("no marimo server lists the notebook yet")
        return host.endpoint

    # An ended connection, a host `reset` for an expired cursor, then a 404
    # for a notebook the host dropped from its catalog.
    host.script(*SNAPSHOT, ready(95))
    host.script(frame("reset", {}), *SNAPSHOT, ready(57))
    host.script(status=404)
    host.script(*SNAPSHOT, ready(12), hold=True)
    recorder = Recorder()
    follower = Follower(locate, recorder, identity="lens-test", bound=lambda _: None)
    try:
        host.wait_connections(4)
        recorder.wait(lambda _event: len(recorder.events) >= 8)
    finally:
        follower.stop()

    assert [
        (type(event).__name__, isinstance(event, Lost) and event.restarted)
        for event in recorder.events
    ] == [
        ("Lost", True),
        ("Reset", False),
        ("Lost", False),
        ("Lost", False),
        ("Reset", False),
        ("Lost", False),
        ("Lost", True),
        ("Reset", False),
    ]


def test_an_endpoint_keeps_its_token_out_of_its_repr(host: ScriptedHost) -> None:
    endpoint = Endpoint(host.endpoint.url, "secret-host-token", "n1")

    assert "secret-host-token" not in repr(endpoint)
