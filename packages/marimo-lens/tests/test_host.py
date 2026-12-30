"""Follow a notebook through a real marimo server's notebook stream."""

from __future__ import annotations

import json
import os
import pathlib
import threading
import time
import uuid
from collections.abc import Iterator
from io import StringIO

import pytest
from marimo_lens._adapters.marimo_host import stream
from marimo_lens._adapters.marimo_host.discovery import find_host
from marimo_lens._adapters.marimo_host.stream import Follower
from marimo_lens._adapters.marimo_host.transport import Endpoint, NoHost
from marimo_lens._core.notebook.document import Document
from marimo_lens._core.ports import (
    Cause,
    Deliver,
    DocumentChanged,
    Lost,
    NotebookEvent,
    NotebookStream,
    Reset,
    RunCompleted,
)

from tests.contracts.stream import StreamContract
from tests.support.host import (
    change,
    claimed,
    host_records,
    marimo_edit,
    post,
    use_state,
)

NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def data():
    sales = [120, 95, -30]
    return (sales,)


@app.cell
def net(sales):
    net = sum(sales)
    return


if __name__ == "__main__":
    app.run()
"""


class Observed:
    """Records what a follower hands Lens, so a test can wait for a document."""

    def __init__(self) -> None:
        self.events: list[NotebookEvent] = []
        self.documents: list[tuple[Document, bool]] = []
        self.lost: list[str] = []
        self._changed = threading.Condition()

    def __call__(self, event: NotebookEvent) -> None:
        with self._changed:
            self.events.append(event)
            if isinstance(event, Lost):
                self.lost.append(event.reason)
            else:
                self.documents.append((event.document, isinstance(event, RunCompleted)))
            self._changed.notify_all()

    def code(self, cell_id: str, expected: str) -> Document:
        """Wait until a document holds `expected` in `cell_id`."""

        with self._changed:
            found = self._changed.wait_for(
                lambda: any(
                    (cell := document.cells.get(cell_id)) is not None
                    and cell.code == expected
                    for document, _settled in self.documents
                ),
                timeout=20,
            )
        assert found, f"no document held {expected!r} in {cell_id}"
        return next(
            document
            for document, _settled in reversed(self.documents)
            if document.cells[cell_id].code == expected
        )

    def now(self, cell_id: str, expected: str) -> None:
        """Wait until the newest document holds `expected` in `cell_id`."""

        with self._changed:
            assert self._changed.wait_for(
                lambda: self.documents[-1][0].cells[cell_id].code == expected,
                timeout=20,
            ), f"{cell_id} still holds other code than {expected!r}"


@pytest.fixture(scope="module")
def server(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[tuple[pathlib.Path, dict]]:
    """A `marimo edit` server on a notebook, with its own state folder."""

    root = tmp_path_factory.mktemp("host")
    state = root / "state"
    notebook = root / "sales.py"
    notebook.write_text(NOTEBOOK)
    with marimo_edit(notebook, state) as record:
        yield notebook, record


@pytest.fixture
def ours(
    server: tuple[pathlib.Path, dict],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> Endpoint:
    """The server's host record, written as if this process ran it.

    A kernel finds the host that started it, so the test claims the host as
    this process's own.
    """

    notebook, record = server
    return claimed(notebook, record, monkeypatch, tmp_path)


def _edit(host: Endpoint, cell_id: str, code: str) -> None:
    """Put a cell's code through the host's API."""

    change(
        host,
        {
            "kind": "replace_cell",
            "base_etag": "*",
            "cell": {"id": cell_id, "code": code},
        },
    )


def _run(host: Endpoint, cell_id: str) -> None:
    """Start the notebook's runtime if needed and run one cell through the host's API."""

    post(host, "runtime", None, method="PUT", ok=(200, 201, 202, 204))
    post(host, "runtime/runs", {"cells": [{"id": cell_id}]}, ok=(200, 201, 202))


def _follow(endpoint: Endpoint, observed: Observed) -> Follower:
    return Follower(
        lambda: endpoint,
        observed,
        identity=f"lens-test-{uuid.uuid4()}",
        bound=lambda _endpoint: None,
    )


def test_find_host_takes_the_host_that_runs_this_process(
    ours: Endpoint, server: tuple[pathlib.Path, dict]
) -> None:
    _notebook, record = server

    assert (ours.url, ours.token) == (record["url"], record["token"])
    assert ours.notebook_id.startswith("nb-")


def test_find_host_ignores_a_host_another_process_runs(
    server: tuple[pathlib.Path, dict],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    notebook, record = server
    records = host_records(tmp_path)
    records.mkdir(parents=True)
    os.chmod(records, 0o700)
    path = records / "server.json"
    path.write_text(json.dumps(record))
    os.chmod(path, 0o600)
    use_state(monkeypatch, tmp_path)

    with pytest.raises(NoHost, match="no marimo server that runs this kernel"):
        find_host(notebook)


def test_the_follower_hands_over_the_document_and_each_change(ours: Endpoint) -> None:
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    try:
        first = observed.code(net, "net = sum(sales)")
        _edit(ours, net, "net = sum(sale for sale in sales if sale > 0)")

        edited = observed.code(net, "net = sum(sale for sale in sales if sale > 0)")
    finally:
        follower.stop()
        _edit(ours, net, "net = sum(sales)")

    assert list(edited.cells) == list(first.cells)
    assert edited.cells[net].etag != first.cells[net].etag
    assert observed.lost == []


def test_the_follower_hands_over_the_host_analysis_of_each_edited_document(
    ours: Endpoint,
) -> None:
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    code = "net = sum(sales) * 4"
    try:
        _edit(ours, net, code)
        deadline = time.monotonic() + 20
        analyzed = None
        while analyzed is None and time.monotonic() < deadline:
            analyzed = next(
                (
                    document
                    for document, _settled in list(observed.documents)
                    if document.cells[net].code == code and document.analysis
                ),
                None,
            )
            time.sleep(0.05)
    finally:
        follower.stop()
        _edit(ours, net, "net = sum(sales)")

    assert analyzed is not None, "no document carried the edit's analysis"
    assert analyzed.analysis is not None
    [data] = [cell_id for cell_id in analyzed.cells if cell_id != net]
    assert analyzed.analysis[net].defs == ("net",)
    assert analyzed.analysis[net].refs == ("sales",)
    assert analyzed.analysis[net].parents == (data,)
    assert observed.lost == []


def test_the_follower_hands_over_a_completed_run_with_the_cell_that_failed(
    ours: Endpoint,
) -> None:
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    try:
        _edit(ours, net, "net = sum(sales) / 0")
        observed.code(net, "net = sum(sales) / 0")
        _run(ours, net)

        deadline = time.monotonic() + 30
        settled = None
        while settled is None and time.monotonic() < deadline:
            settled = next(
                (
                    document
                    for document, completed in list(observed.documents)
                    if completed
                    and document.cells[net].code == "net = sum(sales) / 0"
                    and document.cells[net].failed
                ),
                None,
            )
            time.sleep(0.05)
    finally:
        follower.stop()
        _edit(ours, net, "net = sum(sales)")

    assert settled is not None, "no completed run showed the failed cell"
    assert settled.cells[net].ran == settled.cells[net].fingerprint


def test_a_code_mode_edit_names_the_code_run_it_arrived_in(ours: Endpoint) -> None:
    from marimo._cli.pair.client import execute
    from marimo._server.host import HOST_API_PATH

    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    code = "net = sum(sale for sale in sales if sale > 0)"
    try:
        post(ours, "runtime", None, method="PUT", ok=(200, 201, 202, 204))
        result = execute(
            url=ours.url.rstrip("/").removesuffix(HOST_API_PATH),
            session_id=ours.notebook_id,
            token=ours.token,
            code=(
                "import marimo._code_mode as cm\n"
                "async with cm.get_context(skip_staleness_check=True) as ctx:\n"
                f"    ctx.edit_cell({net!r}, {code!r})\n"
            ),
            stdout=StringIO(),
            stderr=StringIO(),
            stream=False,
        )
        assert result.success, result.stderr
        observed.code(net, code)
    finally:
        follower.stop()
        _edit(ours, net, "net = sum(sales)")

    [changed] = [
        event
        for event in observed.events
        if isinstance(event, DocumentChanged) and event.document.cells[net].code == code
    ][:1]
    assert changed.cause.run is not None


def test_a_file_saved_during_a_code_run_changes_the_notebook_as_the_file(
    ours: Endpoint, server: tuple[pathlib.Path, dict], tmp_path: pathlib.Path
) -> None:
    notebook, _record = server
    saved = "net = sum(sales) - 30"
    running, done = tmp_path / "running", tmp_path / "done"
    waiting = f"""
import pathlib as _pathlib, time as _time
_pathlib.Path({str(running)!r}).touch()
for _ in range(400):
    if _pathlib.Path({str(done)!r}).exists():
        break
    _time.sleep(0.05)
"""
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    post(ours, "runtime", None, method="PUT", ok=(200, 201, 202, 204))
    post(ours, "save", {}, ok=(200,))
    source = notebook.read_text()
    try:
        post(ours, "runtime/execute", {"code": waiting}, ok=(200, 201, 202))
        deadline = time.monotonic() + 20
        while not running.exists():
            assert time.monotonic() < deadline, "the scratch code never ran"
            time.sleep(0.05)
        notebook.write_text(source.replace("net = sum(sales)", saved))
        observed.code(net, saved)
    finally:
        done.touch()
        notebook.write_text(source)
        # marimo polls the file, so the next test's edits wait for this one.
        observed.now(net, "net = sum(sales)")
        follower.stop()

    changed = next(
        event
        for event in observed.events
        if isinstance(event, DocumentChanged)
        and event.document.cells[net].code == saved
    )
    assert changed.cause == Cause(from_file=True)


def test_the_follower_resumes_with_the_edit_it_missed_as_a_reset(
    ours: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The follower waits this long before it reconnects, so the edit lands
    # while it is disconnected.
    monkeypatch.setattr(stream, "RETRY_SECONDS", (1.0,))
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    try:
        _drop(follower)
        _edit(ours, net, "net = sum(sales) * 2")

        resumed = observed.code(net, "net = sum(sales) * 2")
    finally:
        follower.stop()
        _edit(ours, net, "net = sum(sales)")

    [missed] = [
        event
        for event in observed.events
        if not isinstance(event, Lost) and event.document is resumed
    ]
    assert isinstance(missed, Reset)
    assert isinstance(observed.events[observed.events.index(missed) - 1], Lost)


def test_the_follower_rebuilds_from_a_fresh_snapshot_after_a_reset(
    ours: Endpoint,
) -> None:
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    try:
        # A cursor the host never issued makes it ask for a reset.
        follower._cursor = "lens-test-unknown-cursor"
        _drop(follower)
        _edit(ours, net, "net = sum(sales) * 3")

        rebuilt = observed.code(net, "net = sum(sales) * 3")
    finally:
        follower.stop()
        _edit(ours, net, "net = sum(sales)")

    assert "the host started the notebook stream over" in observed.lost

    assert [cell.code for cell in rebuilt.cells.values()] == [
        "sales = [120, 95, -30]",
        "net = sum(sales) * 3",
    ]


def test_a_stopped_follower_hands_over_nothing_more(ours: Endpoint) -> None:
    observed = Observed()
    follower = _follow(ours, observed)
    net = _cell_id(observed)
    follower.stop()
    seen = len(observed.documents)

    _edit(ours, net, "net = 0")
    time.sleep(1)
    _edit(ours, net, "net = sum(sales)")

    assert len(observed.documents) == seen


def _cell_id(observed: Observed) -> str:
    """The ID of the cell holding `net = sum(sales)` once the snapshot arrives."""

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        for document, _settled in list(observed.documents):
            for cell in document.cells.values():
                if cell.code == "net = sum(sales)":
                    return cell.id
        time.sleep(0.05)
    raise AssertionError("the follower handed over no snapshot")


def _drop(follower: Follower) -> None:
    """Close the stream under the follower, as a dropped connection does."""

    deadline = time.monotonic() + 10
    while follower._stream is None:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    follower._stream.close()


class HostDriver:
    """Open followers on the test server and edit its notebook through the host API."""

    def __init__(self, host: Endpoint, cell_id: str) -> None:
        self.host = host
        self.cell_id = cell_id

    def open(self, deliver: Deliver) -> NotebookStream:
        return Follower(
            lambda: self.host,
            deliver,
            identity=f"lens-test-{uuid.uuid4()}",
            bound=lambda _endpoint: None,
        )

    def edit(self, cell_id: str, code: str) -> None:
        _edit(self.host, cell_id, code)

    def drop(self, stream: NotebookStream) -> None:
        assert isinstance(stream, Follower)
        _drop(stream)


class TestMarimoHostStreamContract(StreamContract):
    @pytest.fixture
    def driver(self, ours: Endpoint) -> Iterator[HostDriver]:
        observed = Observed()
        follower = _follow(ours, observed)
        try:
            cell_id = _cell_id(observed)
        finally:
            follower.stop()
        yield HostDriver(ours, cell_id)
        _edit(ours, cell_id, "net = sum(sales)")
