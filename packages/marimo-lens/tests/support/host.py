"""A real `marimo edit` server for a test, and the host API calls a client makes."""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from collections.abc import Generator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import msgspec
import psutil
import pytest
from marimo._cli.pair.client import PairConnectionError
from marimo._core import protocol
from marimo_lens._adapters.marimo_host.discovery import (
    _catalog_notebook,
    find_host,
)
from marimo_lens._adapters.marimo_host.transport import Endpoint


def state_env(state: pathlib.Path) -> dict[str, str]:
    """The environment that keeps marimo's host records under `state`.

    marimo reads `XDG_STATE_HOME` on POSIX and the home folder on Windows.
    """

    return {"USERPROFILE" if os.name == "nt" else "XDG_STATE_HOME": str(state)}


def use_state(monkeypatch: pytest.MonkeyPatch, state: pathlib.Path) -> None:
    """Have this process keep marimo's host records under `state`."""

    for name, value in state_env(state).items():
        monkeypatch.setenv(name, value)


def host_records(state: pathlib.Path) -> pathlib.Path:
    """The folder where marimo keeps its host records under `state`."""

    return state / (".marimo" if os.name == "nt" else "marimo") / "hosts-v1"


def stop(server: subprocess.Popen[bytes]) -> None:
    """Stop a `marimo edit` server and the kernels it runs.

    Windows ends a process without its shutdown, which leaves its kernels.
    """

    kernels = (
        psutil.Process(server.pid).children(recursive=True) if os.name == "nt" else []
    )
    server.terminate()
    server.wait(timeout=20)
    for kernel in kernels:
        with contextlib.suppress(psutil.NoSuchProcess):
            kernel.kill()


@contextlib.contextmanager
def marimo_edit(
    notebook: pathlib.Path,
    state: pathlib.Path,
    *,
    env: Mapping[str, str] = os.environ,
    within: Sequence[str] = (),
) -> Generator[dict[str, Any], None, None]:
    """Serve `notebook` with its own `state` folder, and yield its host record.

    `within` is a command that runs the server, such as a sandbox.
    """

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            *within,
            sys.executable,
            "-m",
            "marimo",
            "edit",
            str(notebook),
            "--headless",
            "--port",
            str(port),
            "--token-password",
            "lens-test",
            "--skip-update-check",
            "--watch",
        ],
        env={**env, **state_env(state)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        records = host_records(state)
        deadline = time.monotonic() + 60
        while not list(records.glob("*.json")):
            assert process.poll() is None, "marimo edit exited"
            assert time.monotonic() < deadline, "marimo edit published no host record"
            time.sleep(0.2)
        [record] = [json.loads(path.read_text()) for path in records.glob("*.json")]
        yield record
    finally:
        stop(process)


def started(notebook: pathlib.Path, record: Mapping[str, Any]) -> Endpoint:
    """Start the kernel of `notebook` on the server of `record`, and return its endpoint."""

    url, token = record["url"], record["token"]
    deadline = time.monotonic() + 30
    found = None
    while found is None:
        assert time.monotonic() < deadline, "the server does not list the notebook"
        # The server publishes its record shortly before it listens.
        with contextlib.suppress(PairConnectionError):
            found = _catalog_notebook(url, token, os.path.realpath(notebook))
    host = Endpoint(url, token, found)
    post(host, "runtime", None, method="PUT", ok=(200, 201, 202, 204))
    return host


def claimed(
    notebook: pathlib.Path,
    record: Mapping[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> Endpoint:
    """The host of `record`, written under `tmp_path` as if this process ran it.

    A kernel finds the host that started it, so the test claims the host as
    this process's own.
    """

    records = host_records(tmp_path)
    records.mkdir(parents=True)
    os.chmod(records, 0o700)
    me = psutil.Process()
    started = datetime.fromtimestamp(me.create_time(), tz=UTC).isoformat()
    path = records / f"{uuid.uuid4()}.json"
    path.write_text(
        json.dumps({**record, "process": {"pid": me.pid, "started_at": started}})
    )
    os.chmod(path, 0o600)
    use_state(monkeypatch, tmp_path)
    return find_host(notebook)


def change(host: Endpoint, *changes: Mapping[str, object]) -> str:
    """Apply document changes through the host's API, and return the request's key."""

    key = str(uuid.uuid4())
    body = {"changes": list(changes)}
    request = urllib.request.Request(
        f"{host.url}/notebooks/{host.notebook_id}/edits",
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {host.token}",
            "Content-Type": "application/json",
            "Idempotency-Key": key,
        },
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
    return key


def post(
    host: Endpoint,
    path: str,
    body: object,
    *,
    method: str = "POST",
    ok: tuple[int, ...],
) -> None:
    request = urllib.request.Request(
        f"{host.url}/notebooks/{host.notebook_id}/{path}",
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={
            "Authorization": f"Bearer {host.token}",
            "Content-Type": "application/json",
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        assert response.status in ok


def settle(
    host: Endpoint, path: str, body: object
) -> dict[str | None, tuple[protocol.ExecutionOutcome | None, protocol.Media | None]]:
    """Start the run that posting `body` to `path` asks for, and wait for it.

    Returns each execution's outcome and last output media by cell ID, with
    None for the scratch execution, once the host reports the run completed.
    """

    from marimo._cli.pair.client import iter_sse, open_events

    stream = open_events(
        url=host.url,
        notebook=host.notebook_id,
        token=host.token,
        identity=f"lens-test-{uuid.uuid4()}",
        name="Lens host test",
        kind="lens",
        kinds="run,execution,output",
    )
    try:
        events = iter_sse(stream)
        for event in events:
            if event.name == "ready":
                break
        key = str(uuid.uuid4())
        request = urllib.request.Request(
            f"{host.url}/notebooks/{host.notebook_id}/{path}",
            data=json.dumps(body).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {host.token}",
                "Content-Type": "application/json",
                "Idempotency-Key": key,
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            run = msgspec.json.decode(response.read(), type=protocol.Run)
        cells: dict[str, str | None] = {}
        settled: dict[
            str | None, tuple[protocol.ExecutionOutcome | None, protocol.Media | None]
        ] = {}
        for event in events:
            data = json.loads(event.data)
            if data.get("request_id") != key:
                continue
            if event.name == "execution":
                execution = msgspec.convert(data, protocol.ExecutionMessage).execution
                cells[execution.id] = execution.cell_id
                media = settled.get(execution.cell_id, (None, None))[1]
                outcome = (
                    execution.state.outcome
                    if isinstance(execution.state, protocol.ExecutionCompleted)
                    else None
                )
                settled[execution.cell_id] = (outcome, media)
            elif event.name == "output":
                output = msgspec.convert(data, protocol.OutputMessage).output
                cell = cells[output.execution_id]
                settled[cell] = (settled.get(cell, (None, None))[0], output.media)
            elif event.name == "run":
                record = msgspec.convert(data, protocol.RunMessage).run
                if record.id == run.id and isinstance(
                    record.state, protocol.RunCompleted
                ):
                    return settled
    finally:
        stream.close()
    raise AssertionError("the host ended the stream before the run completed")


def widget_model(media: protocol.Media | None) -> str:
    """The widget model an anywidget output renders."""

    assert media is not None and media.mimetype == "text/html"
    found = re.search(r"data-model-id='&quot;([0-9a-f]+)&quot;'", media.data)
    assert found is not None, media.data
    return found.group(1)
