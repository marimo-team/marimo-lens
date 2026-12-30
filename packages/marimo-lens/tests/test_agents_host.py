"""Message agents through a real marimo editor's `marimo._agents`, from inside its kernel."""

from __future__ import annotations

import importlib
import json
import os
import pathlib
import socket
import subprocess
import sys
import textwrap
import time
import types
import urllib.request
import uuid
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import pytest
from marimo._cli.pair.client import SSEEvent, iter_sse, open_response
from marimo_lens._adapters.marimo_agents.messenger import MarimoAgents
from marimo_lens._core.ports import Agent, AgentsUnavailable

from tests.contracts.agents import AgentsContract
from tests.support.agents import StreamAgent
from tests.support.host import host_records, state_env, stop, use_state

NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return


if __name__ == "__main__":
    app.run()
"""


def _until_ready(events: Iterable[SSEEvent]) -> Iterator[SSEEvent]:
    for event in events:
        if event.name == "ready":
            return
        yield event


class Editor:
    """A `marimo edit` server with its own state folder, and its notebook's kernel."""

    def __init__(self, root: pathlib.Path) -> None:
        self.state = root / "state"
        self.env = {**os.environ, **state_env(self.state)}
        notebook = root / "agents.py"
        notebook.write_text(NOTEBOOK)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "marimo",
                "edit",
                str(notebook),
                "--headless",
                "--port",
                str(self.port),
                "--no-token",
                "--skip-update-check",
            ],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        records = host_records(self.state)
        deadline = time.monotonic() + 60
        while not list(records.glob("*.json")):
            assert self.process.poll() is None, "marimo edit exited"
            assert time.monotonic() < deadline, "marimo edit published no host record"
            time.sleep(0.2)
        [path] = records.glob("*.json")
        record = json.loads(path.read_text())
        self.url, self.token = record["url"], record["token"]
        self.notebook = self._notebook_id()

    def _notebook_id(self) -> str:
        """Find the notebook in the host's catalog and start its kernel, as a browser would."""

        stream = open_response(
            method="GET",
            url=f"{self.url}/events?types=notebook",
            headers={"Authorization": f"Bearer {self.token}"},
            body=None,
            read_timeout=10,
        )
        try:
            [notebook] = [
                json.loads(event.data)["notebook"]["id"]
                for event in _until_ready(iter_sse(stream))
                if event.name == "notebook"
            ]
        finally:
            stream.close()
        request = urllib.request.Request(
            f"{self.url}/notebooks/{notebook}/runtime",
            data=b"{}",
            method="PUT",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        urllib.request.urlopen(request, timeout=30).close()
        deadline = time.monotonic() + 60
        while notebook not in self._pair("list"):
            assert time.monotonic() < deadline, "the notebook's kernel did not start"
            time.sleep(0.5)
        return notebook

    def run(self, code: str) -> str:
        """Run `code` in the notebook's kernel and return what it printed."""

        result = json.loads(
            self._pair("execute", "--session", self.notebook, "--file", "-", stdin=code)
        )
        assert not result.get("error"), result
        return result.get("stdout") or ""

    def _pair(self, *arguments: str, stdin: str | None = None) -> str:
        return subprocess.run(
            [sys.executable, "-m", "marimo", "pair", *arguments],
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout

    def stop(self) -> None:
        stop(self.process)


@pytest.fixture(scope="module")
def editor(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Editor]:
    started = Editor(tmp_path_factory.mktemp("agents"))
    try:
        yield started
    finally:
        started.stop()


_STATE = """
import json, sys, types
from marimo_lens._adapters.marimo_agents.messenger import MarimoAgents
state = sys.modules.setdefault("_lens_agents_contract", types.ModuleType("_lens_agents_contract"))
if not hasattr(state, "messenger"):
    state.messenger, state.seen, state.stop = MarimoAgents(), None, None
"""


class KernelMessenger:
    """`MarimoAgents` inside the editor's kernel, called across `pair execute`."""

    def __init__(self, editor: Editor) -> None:
        self._editor = editor

    def _call(self, body: str) -> Any:
        printed = self._editor.run(_STATE + textwrap.dedent(body))
        return json.loads(printed.strip().splitlines()[-1])

    def send(self, message: dict[str, Any], *, to: str) -> str:
        error, message_id = self._call(
            f"""
            try:
                sent = [None, state.messenger.send(json.loads({json.dumps(message)!r}), to={to!r})]
            except ValueError as error:
                sent = [str(error), None]
            print(json.dumps(sent))
            """
        )
        if error is not None:
            raise ValueError(error)
        return message_id

    def observe(
        self, callback: Callable[[tuple[Agent, ...]], None]
    ) -> Callable[[], None]:
        raise NotImplementedError("The driver observes inside the kernel.")

    def observe_in_kernel(self) -> Callable[[], None]:
        self._call(
            """
            def seen(agents):
                state.seen = agents
            state.stop = state.messenger.observe(seen)
            print("null")
            """
        )

        def stop() -> None:
            self._call("state.stop(); state.seen = None; print('null')")

        return stop

    def observed(self) -> tuple[Agent, ...] | None:
        seen = self._call(
            "print(json.dumps(None if state.seen is None else [[a.id, a.name] for a in state.seen]))"
        )
        return None if seen is None else tuple(Agent(i, n) for i, n in seen)


class _HostDriver:
    def __init__(self, editor: Editor) -> None:
        self._editor = editor
        self._kernel = KernelMessenger(editor)
        self._agents: list[StreamAgent] = []

    @property
    def messenger(self) -> KernelMessenger:
        return self._kernel

    def connect(self, name: str) -> Agent:
        agent = StreamAgent(
            self._editor.url, self._editor.token, self._editor.notebook, name
        )
        self._agents.append(agent)
        return Agent(agent.id, name)

    def leave(self, agent: Agent) -> None:
        for stream in self._agents:
            if stream.id == agent.id:
                stream.leave()

    def received(self, agent: Agent) -> list[dict[str, Any]]:
        return next((list(s.received) for s in self._agents if s.id == agent.id), [])

    def observe(self) -> Callable[[], None]:
        return self._kernel.observe_in_kernel()

    def observed(self) -> tuple[Agent, ...] | None:
        return self._kernel.observed()

    def close(self) -> None:
        for stream in self._agents:
            stream.leave()


class TestMarimoAgentsContract(AgentsContract):
    @pytest.fixture
    def agents(self, editor: Editor) -> Iterator[_HostDriver]:
        driver = _HostDriver(editor)
        try:
            yield driver
        finally:
            driver.close()


def test_outside_the_editor_marimo_agents_has_no_messaging() -> None:
    messenger = MarimoAgents()

    with pytest.raises(AgentsUnavailable, match="live editor notebook"):
        messenger.observe(lambda _agents: None)
    with pytest.raises(RuntimeError):
        messenger.send({"kind": "marimo-lens.request"}, to="claude")


def _prompt(editor: Editor) -> str:
    """Mount a Lens in the editor's kernel and return the pair prompt its sheet offers."""

    printed = editor.run(
        "import json, time, marimo_lens\n"
        "lens = marimo_lens.mount()\n"
        "deadline = time.monotonic() + 30\n"
        "while lens._agents['pair'] is None and time.monotonic() < deadline:\n"
        "    time.sleep(0.1)\n"
        "print(json.dumps(lens._agents['pair']))\n"
    )
    prompt = json.loads(printed.strip().splitlines()[-1])
    assert prompt is not None, "the Lens offered no pair prompt"
    return prompt


def _field(prompt: str, label: str) -> str:
    [value] = [
        line.removeprefix(f"{label}: ").split()[0]
        for line in prompt.splitlines()
        if line.startswith(f"{label}: ")
    ]
    return value


def test_an_agent_reaches_the_kernel_notebook_through_the_lens_pair_prompt(
    editor: Editor,
) -> None:
    prompt = _prompt(editor)
    try:
        url = _field(prompt, "URL")
        assert _field(prompt, "Notebook") == editor.notebook
        assert editor.token not in prompt
        # marimo's own prompt names no capability, so Lens's says how to read its skill.
        assert f"--notebook {editor.notebook} --code" in prompt
        assert "print(marimo_lens.skill().body)" in prompt

        # An agent that follows the prompt runs code in this notebook at that address.
        result = json.loads(
            editor._pair(
                "execute",
                "--url",
                url,
                "--notebook",
                editor.notebook,
                "--code",
                "print(6 * 7)",
            )
        )
        assert result.get("stdout", "").strip() == "42"
    finally:
        editor.run("import marimo_lens\nmarimo_lens.connect().close()\n")


def test_an_agent_attached_at_the_prompt_address_receives_what_the_kernel_sends(
    editor: Editor, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marimo._cli.pair.client import resolve_host

    prompt = _prompt(editor)
    use_state(monkeypatch, editor.state)
    # `marimo pair` finds the credential for the prompt's address in the host record.
    host = resolve_host(_field(prompt, "URL"))
    agent = StreamAgent(host.url, host.token, _field(prompt, "Notebook"), "Claude")
    try:
        printed = editor.run(
            "import json, time, marimo_lens\n"
            "from marimo_lens._adapters.marimo_agents.messenger import MarimoAgents\n"
            "lens = marimo_lens.connect()\n"
            "deadline = time.monotonic() + 30\n"
            f"while {agent.id!r} not in [a['id'] for a in lens._agents['agents']]"
            " and time.monotonic() < deadline:\n"
            "    time.sleep(0.1)\n"
            "print(json.dumps(MarimoAgents().send({'kind': 'marimo-lens.request'},"
            f" to={agent.id!r})))\n"
        )
        assert json.loads(printed.strip().splitlines()[-1])
        deadline = time.monotonic() + 10
        while not agent.received and time.monotonic() < deadline:
            time.sleep(0.05)
        assert agent.received == [{"kind": "marimo-lens.request"}]
    finally:
        agent.leave()
        editor.run("import marimo_lens\nmarimo_lens.connect().close()\n")


def test_marimo_agents_is_unavailable_in_a_marimo_without_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "marimo._agents", None)
    # The kernel composition imports the adapter whatever marimo offers.
    monkeypatch.delitem(sys.modules, "marimo_lens._adapters.marimo_agents.messenger")
    messenger = importlib.import_module("marimo_lens._adapters.marimo_agents.messenger")

    with pytest.raises(AgentsUnavailable, match="no agent messaging"):
        messenger.MarimoAgents().observe(lambda _agents: None)
    with pytest.raises(AgentsUnavailable, match="no agent messaging"):
        messenger.MarimoAgents().send({"kind": "marimo-lens.request"}, to="claude")


def _marimo_agents(**calls: object) -> types.ModuleType:
    module = types.ModuleType("marimo._agents")
    for name, call in calls.items():
        setattr(module, name, call)
    return module


def test_marimo_agents_is_unavailable_when_marimo_offers_other_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "marimo._agents", _marimo_agents(list=tuple))

    with pytest.raises(AgentsUnavailable, match="does not match"):
        MarimoAgents().observe(lambda _agents: None)


def test_marimo_agents_is_unavailable_when_it_lists_agents_lens_cannot_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped: list[bool] = []
    module = _marimo_agents(
        subscribe_connections=lambda _callback: lambda: stopped.append(True),
        list=lambda: (types.SimpleNamespace(id=7),),
        send=lambda *_args, **_options: "m-1",
    )
    monkeypatch.setitem(sys.modules, "marimo._agents", module)

    with pytest.raises(AgentsUnavailable, match="does not match"):
        MarimoAgents().observe(lambda _agents: None)
    assert stopped == [True]
