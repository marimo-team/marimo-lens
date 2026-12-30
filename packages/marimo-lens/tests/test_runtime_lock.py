"""Lens reads the host and writes followed edits without holding the runtime lock."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

import pytest
from marimo_lens import evaluation
from marimo_lens._adapters.ids import SequentialIds
from marimo_lens._adapters.memory.journal import MemoryJournal
from marimo_lens._adapters.memory.notebook import ScriptedNotebook
from marimo_lens._compose import mount
from marimo_lens._compose.headless import headless
from marimo_lens._core.identity import os_person
from marimo_lens._core.notebook.document import CellAnalysis, Document, DocumentCell
from marimo_lens._core.ports import (
    UNKNOWN_CAUSE,
    Analyzed,
    Cause,
    CellCode,
    Deliver,
    DocumentChanged,
    IntentItem,
    Journal,
    Lost,
    NotebookEvent,
    Reset,
    RunCompleted,
)
from marimo_lens._core.record.build import OpenRequest
from marimo_lens._core.services.runtime import CATCH_UP_SECONDS, LensRuntime
from marimo_lens._core.settings import Settings

from tests.support.browser import BrowserLens
from tests.support.factories import resolution, selection
from tests.support.kernel import FakeNotebook


def _free(lock: threading.RLock) -> bool:
    """Whether another thread can take `lock` now."""

    taken: list[bool] = []

    def take() -> None:
        got = lock.acquire(timeout=0)
        if got:
            lock.release()
        taken.append(got)

    thread = threading.Thread(target=take)
    thread.start()
    thread.join()
    return taken[0]


class _Scope:
    """Stands in for one marimo runtime's identity."""


def test_a_runtime_ends_in_a_thread_that_another_mount_waits_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Python collects garbage in any thread, so a runtime can end in the one
    # that a mount starts to run git, and the mount waits for that thread.
    scopes = [_Scope()]
    monkeypatch.setattr(mount, "current_runtime_scope", lambda: scopes[-1])
    ended = BrowserLens()
    collecting = threading.Thread(target=lambda: scopes.pop(0), daemon=True)

    class Mounting(BrowserLens):
        def _build(self, settings: Settings, runtime: LensRuntime) -> None:
            collecting.start()
            collecting.join(10)
            super()._build(settings, runtime)

    # The first runtime holds `ended`. The second mounts beside it.
    scopes.append(_Scope())
    lens = Mounting()

    assert not collecting.is_alive()
    assert ended.comm is None
    lens.close()


def _document(code: str, version: int) -> Document:
    cell = DocumentCell(
        id="cell-net",
        code=code,
        name=None,
        etag="e",
        fingerprint=None,
        ran=None,
        failed=False,
    )
    return Document(cells={"cell-net": cell}, version=version)


def _runtime(name: str = "Analyst") -> LensRuntime:
    return LensRuntime(
        analyst=os_person(name), ids=SequentialIds(), journal=MemoryJournal()
    )


def _recorded(runtime: LensRuntime, journal: MemoryJournal | None = None) -> Journal:
    """Give `runtime` a record that holds a change to `cell-net`, whose later edits it keeps."""

    if journal is not None:
        runtime.store.journal = journal
    written = resolution(
        "chat-0",
        {"cell-net": "net = 0"},
        {"cell-net": "net = sales"},
        kernel=runtime.kernel,
    )
    runtime.store.journal.accept(written.lines, codes=written.codes)
    return runtime.store.journal


class _WatchedJournal(MemoryJournal):
    def __init__(self, runtime: LensRuntime, free: list[bool]) -> None:
        super().__init__()
        self._runtime = runtime
        self._free = free

    def accept(self, lines, *, images=None, codes=None):
        self._free.append(_free(self._runtime.lock))
        return super().accept(lines, images=images, codes=codes)

    def read(self):
        self._free.append(_free(self._runtime.lock))
        return super().read()


def test_a_run_reads_and_writes_the_record_with_the_runtime_lock_free() -> None:
    runtime = _runtime()
    free: list[bool] = []
    journal = _recorded(runtime, _WatchedJournal(runtime, free))
    free.clear()
    runtime.take(Reset(_document("net = sales", 1), "2026-11-08T10:00:00+00:00"))
    runtime.take(
        RunCompleted(_document("net = sales - refunds", 2), "2026-11-08T10:00:05+00:00")
    )

    assert free == [True, True]
    [edit] = journal.read().edits
    assert [change.cell_id for change in edit.changes] == ["cell-net"]


def test_lens_reads_the_host_before_it_takes_the_runtime_lock(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    runtime = lens._session.runtime
    free: list[bool] = []
    notebook.on_catch_up = lambda: free.append(_free(runtime.lock))

    lens.put(selection())
    chat = lens.open_request("Explain the dip")
    lens.resolve(lens.requests["selection-1"], chat, summary="Done.")

    assert free == [True, True, True]


FILE_EDIT = Cause(from_file=True)


class _LaggingStream:
    """A stream whose host has a newer document than it has delivered yet."""

    def __init__(
        self,
        deliver: Deliver,
        *,
        now: Document,
        later: NotebookEvent | None,
        before_read: Callable[[], None] = lambda: None,
    ) -> None:
        self._deliver = deliver
        self._now = now
        self._later = later
        self._before_read = before_read

    def read_now(self) -> Document:
        self._before_read()
        later = self._later
        if later is not None:
            threading.Timer(0.05, lambda: self._deliver(later)).start()
        return self._now

    def stop(self) -> None:
        pass


def _two_cells(net: str, chart: str, version: int) -> Document:
    return Document(
        cells={
            "cell-net": DocumentCell("cell-net", net, None),
            "cell-chart": DocumentCell("cell-chart", chart, None),
        },
        version=version,
    )


def test_catch_up_waits_for_the_stream_to_deliver_the_cause() -> None:
    runtime = _runtime("Péter")
    start = _two_cells("net = sales", "chart(net)", 1)
    typed = _two_cells("net = sales", "chart(net, sort=True)", 2)

    def open_stream(deliver: Deliver) -> _LaggingStream:
        deliver(Reset(start, "2026-11-08T10:00:00+00:00"))
        return _LaggingStream(
            deliver,
            now=typed,
            later=DocumentChanged(typed, FILE_EDIT, "2026-11-08T10:00:01+00:00"),
        )

    runtime.follow("lens", open_stream)
    runtime.requests.add(
        OpenRequest(
            id="chat-1",
            channel="chat",
            opened_at="2026-11-08T10:00:00+00:00",
            baseline=start,
            opening="e-0000000000000001",
        )
    )

    runtime.catch_up()

    with runtime.locked():
        own = runtime.requests["chat-1"].start
    assert own is not None
    assert own.cells["cell-chart"].code == "chart(net, sort=True)"


def test_a_resolution_waits_for_the_run_a_lagging_stream_names() -> None:
    lens = headless([("net", "net = 1"), ("chart", "chart = net")])
    unread = lens.select("chart", "Label it")
    chat = lens.open_request("Add one")
    notebook = lens.notebook
    # The host holds the agent's edit, and its stream delivers it a moment later.
    [deliver], notebook._streams = notebook._streams, []
    notebook.edit("net", "net = 2")
    late = DocumentChanged(
        notebook.document, Cause(run="run-1"), "2026-11-08T10:00:01+00:00"
    )
    threading.Timer(0.05, lambda: deliver(late)).start()

    lens.resolve(chat, unread, summary="Added one.")

    assert lens.journal is not None
    assert {
        line.request: [change.cell_id for change in line.changes]
        for line in lens.journal.read().resolved
    } == {chat.id: ["net"], unread.id: []}


def test_a_resolution_stops_waiting_for_a_stream_that_is_lost() -> None:
    lens = headless([("net", "net = 1"), ("chart", "chart = net")])
    request = lens.select("chart", "Add one")
    notebook = lens.notebook
    # The host holds the agent's edit, and its stream drops before it delivers it.
    [deliver], notebook._streams = notebook._streams, []
    notebook.edit("net", "net = 2", cause=Cause(run="run-1"))
    threading.Timer(0.05, lambda: deliver(Lost("the host stopped"))).start()

    started = time.monotonic()
    lens.resolve(request, summary="Added one.")
    waited = time.monotonic() - started

    assert waited < CATCH_UP_SECONDS / 2
    assert lens.journal is not None
    [line] = lens.journal.read().resolved
    assert line.changes == ()
    assert line.baseline.status == "incomplete"
    assert line.baseline.reason is not None
    assert "the host stopped" in line.baseline.reason


def _analyzed(etag: str) -> Document:
    return Document(
        cells={"cell-net": DocumentCell("cell-net", "net = 1", None, etag="c")},
        version=3,
        etag=etag,
        analysis={"cell-net": CellAnalysis(defs=("net",), refs=(), parents=())},
    )


@pytest.mark.parametrize(("etag", "joined"), [("d-3", True), ("d-2", False)])
def test_an_analysis_joins_only_the_document_it_describes_and_records_nothing(
    etag: str, joined: bool
) -> None:
    runtime = _runtime()
    held = Document(
        cells={"cell-net": DocumentCell("cell-net", "net = 1", None, etag="c")},
        version=3,
        etag="d-3",
    )
    runtime.take(Reset(held, "2026-11-08T10:00:00+00:00"))

    runtime.take(Analyzed(_analyzed(etag)))

    assert runtime.document is not None
    assert runtime.document.cells == held.cells
    assert (runtime.document.analysis is not None) is joined
    assert runtime.store.journal.read().edits == ()


def test_a_departing_stream_cannot_lose_its_replacements_document() -> None:
    runtime = _runtime()
    at = "2026-11-08T10:00:00+00:00"
    replacement = ScriptedNotebook([("net", "net = 2")], clock=lambda: at)
    stopping = threading.Event()
    release = threading.Event()

    class Departing(_LaggingStream):
        def stop(self) -> None:
            stopping.set()
            assert release.wait(5)
            self._deliver(Lost("old stream disconnected"))

    def open_old(deliver: Deliver) -> Departing:
        old = _document("net = 1", 40)
        deliver(Reset(old, at))
        return Departing(deliver, now=old, later=None)

    runtime.follow("first", open_old)
    with ThreadPoolExecutor(max_workers=1) as pool:
        closing = pool.submit(runtime.unfollow, "first")
        try:
            assert stopping.wait(5)
            runtime.follow("second", replacement.open)
        finally:
            release.set()
        closing.result()

    assert runtime.document == replacement.document


def test_catch_up_drops_a_read_that_crossed_a_fresh_snapshot() -> None:
    runtime = _runtime()
    old = _two_cells("net = sales", "chart(net)", 40)
    fresh = _two_cells("net = 1", "chart(net)", 1)

    def open_stream(deliver: Deliver) -> _LaggingStream:
        deliver(Reset(old, "2026-11-08T10:00:00+00:00"))
        return _LaggingStream(
            deliver,
            now=old,
            later=None,
            # The host starts over while the read is on its way back.
            before_read=lambda: runtime.take(Reset(fresh, "2026-11-08T10:00:01+00:00")),
        )

    runtime.follow("lens", open_stream)
    runtime.catch_up()

    assert runtime.document is not None
    assert runtime.document.cells["cell-net"].code == "net = 1"


def test_an_operation_that_raises_still_writes_the_edit_lines_it_queued() -> None:
    runtime = _runtime()
    journal = _recorded(runtime)
    runtime.take(Reset(_document("net = sales", 1), "2026-11-08T10:00:00+00:00"))
    runtime.take(
        DocumentChanged(
            _document("net = 1", 2), UNKNOWN_CAUSE, "2026-11-08T10:00:01+00:00"
        )
    )

    with pytest.raises(RuntimeError, match="refused"), runtime.locked():
        runtime.settle()
        raise RuntimeError("refused")

    assert len(journal.read().edits) == 1


def test_the_brief_reads_intent_sources_with_the_runtime_lock_free() -> None:
    free: list[bool] = []

    class Watched:
        name = "watched"

        def revision(self) -> str:
            free.append(_free(lens._session.runtime.lock))
            return "1"

        def items(self, cells: Sequence[CellCode]) -> list[IntentItem]:
            free.append(_free(lens._session.runtime.lock))
            return []

    lens = headless([("net", "net = 1", "net")], intent=(Watched(),))
    request = lens.select("net", "Why one?")

    lens.brief(lens.requests[request.id])

    assert free == [True, True]


def test_a_cut_keeps_its_focus_while_an_intent_source_reads() -> None:
    class ChangingFocus:
        name = "moving"

        def revision(self) -> str:
            return "1"

        def items(self, cells: Sequence[CellCode]) -> list[IntentItem]:
            lens.select("other", "Why two?")
            return []

    lens = headless(
        [("net", "net = 1"), ("other", "other = 2")], intent=(ChangingFocus(),)
    )
    initial = lens.select("net", "Why one?")
    cut = evaluation.cut(lens)

    assert cut is not None
    assert cut["request"]["id"] == initial.id
    assert [step["id"] for step in cut["dataflow"]] == ["net"]
    assert lens.current is not None and lens.current.cells == ("other",)


def test_a_failed_read_during_a_disconnect_retires_the_last_direct_read() -> None:
    runtime = _runtime()
    first = _document("net = sales", 1)
    latest = _document("net = sales - refunds", 2)
    available = True

    def read() -> None:
        if not available:
            raise ConnectionError("offline")

    def open_stream(deliver: Deliver) -> _LaggingStream:
        deliver(Reset(first, "2026-11-08T10:00:00+00:00"))
        deliver(Lost("disconnected"))
        return _LaggingStream(
            deliver,
            now=latest,
            later=None,
            before_read=read,
        )

    runtime.follow("lens", open_stream)
    runtime.catch_up()
    assert runtime.document == latest

    available = False
    runtime.catch_up()
    assert runtime.document is None
    assert runtime.unfollowed is not None


def test_a_reset_older_than_a_read_during_the_loss_reverts_nothing() -> None:
    runtime = _runtime()
    journal = _recorded(runtime)
    start = _document("net = sales", 1)
    ready = _document("net = sales - refunds", 2)
    typed = _document("net = (sales - refunds) / 2", 3)
    streams: list[Deliver] = []

    def open_stream(deliver: Deliver) -> _LaggingStream:
        streams.append(deliver)
        deliver(Reset(start, "2026-11-08T10:00:00+00:00"))
        deliver(Lost("disconnected"))
        return _LaggingStream(
            deliver,
            now=typed,
            later=None,
        )

    runtime.follow("lens", open_stream)
    # The follower built its Reset at version 2, and the analyst typed version 3
    # before it delivered it. The read on its own connection returns first.
    runtime.catch_up()
    [deliver] = streams
    deliver(Reset(ready, "2026-11-08T10:00:01+00:00"))
    deliver(DocumentChanged(typed, FILE_EDIT, "2026-11-08T10:00:02+00:00"))
    deliver(RunCompleted(typed, "2026-11-08T10:00:03+00:00"))

    read = journal.read()
    assert [
        [(read.code(change.before), read.code(change.after)) for change in edit.changes]
        for edit in read.edits
    ] == [[("net = sales", "net = (sales - refunds) / 2")]]
    assert runtime.document is not None
    assert runtime.document.cells == typed.cells


def test_a_failed_read_keeps_an_earlier_read_ahead_of_the_delayed_reset() -> None:
    runtime = _runtime()
    at = "2026-11-08T10:00:00+00:00"
    streams: list[Deliver] = []
    available = True

    def read() -> None:
        if not available:
            raise ConnectionError("offline")

    def open_stream(deliver: Deliver) -> _LaggingStream:
        streams.append(deliver)
        deliver(Reset(_document("net = 40", 40), at))
        deliver(Lost("disconnected"))
        return _LaggingStream(
            deliver,
            now=_document("net = 41", 41),
            later=None,
            before_read=read,
        )

    runtime.follow("lens", open_stream)
    runtime.catch_up()
    available = False
    runtime.catch_up()
    # The follower built this Reset at version 40, before the first read.
    [deliver] = streams
    deliver(Reset(_document("net = 40", 40), at))

    assert runtime.document == _document("net = 41", 41)


def test_a_new_stream_s_reset_replaces_a_read_from_the_last_one() -> None:
    runtime = _runtime()
    at = "2026-11-08T10:00:00+00:00"

    def open_old(deliver: Deliver) -> _LaggingStream:
        deliver(Reset(_document("net = 1", 40), at))
        deliver(Lost("disconnected"))
        return _LaggingStream(
            deliver,
            now=_document("net = 2", 41),
            later=None,
        )

    runtime.follow("first", open_old)
    runtime.catch_up()
    runtime.unfollow("first")
    replacement = ScriptedNotebook([("net", "net = 3")], clock=lambda: at)
    runtime.follow("second", replacement.open)

    assert runtime.document == replacement.document


def test_a_restarted_notebook_s_reset_replaces_a_read_from_before() -> None:
    runtime = _runtime()
    journal = _recorded(runtime)
    at = "2026-11-08T10:00:00+00:00"
    streams: list[Deliver] = []

    def open_stream(deliver: Deliver) -> _LaggingStream:
        streams.append(deliver)
        deliver(Reset(_document("net = 40", 40), at))
        deliver(Lost("disconnected"))
        return _LaggingStream(
            deliver,
            now=_document("net = 41", 41),
            later=None,
        )

    runtime.follow("lens", open_stream)
    runtime.catch_up()
    [deliver] = streams
    # The host restarted, so it no longer serves the notebook where the
    # follower found it, and its new catalog entry counts versions from 1.
    deliver(Lost("the host no longer serves the notebook", restarted=True))
    deliver(Reset(_document("net = 3", 3), at))
    deliver(DocumentChanged(_document("net = 4", 4), FILE_EDIT, at))
    deliver(RunCompleted(_document("net = 4", 4), at))

    read = journal.read()
    assert [
        [(read.code(change.before), read.code(change.after)) for change in edit.changes]
        for edit in read.edits
    ] == [
        [("net = 40", "net = 41")],
        [("net = 41", "net = 3")],
        [("net = 3", "net = 4")],
    ]
    assert runtime.document == _document("net = 4", 4)
