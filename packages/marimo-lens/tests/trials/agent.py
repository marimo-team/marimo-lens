"""An agent is a harness running a model, both from `agents.toml`.

An agent sees the prompt and the files of `workspace/`, and none of the caller's
own configuration. macOS confines it to the trial's folder and its harness's
state, and to signaling its own processes. Elsewhere nothing confines it, so
trials run there only on a CI runner.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import tomllib
from collections.abc import Callable, Generator, Iterable
from dataclasses import dataclass
from typing import Any, Literal

from marimo._cli.pair.prompts import render_prompt
from marimo._server.host import HOST_API_PATH
from marimo_lens._adapters.marimo_host.discovery import pair_prompt
from pydantic import BaseModel, ConfigDict

from tests.trials.trial import HERE, Notebook, Reply, confined_to

RUNNER = HERE.parents[3] / "tests" / "trial-agent" / "agent.ts"
STATE = ".ai-sdk-harness"
"""The folder of its home directory that a harness installs itself into."""

INSTALLED = pathlib.Path.home() / ".cache" / "marimo-lens-trials"
"""The home directory that holds the harnesses for every trial."""

NETWORK = ("SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY", "NO_PROXY")
"""What a harness needs of the caller's environment to reach its model from any machine."""

TIME_LIMIT = 300
"""The seconds an agent has for each message."""

_RAISED = re.compile(r"\bLensError: (\w+): ")


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Harness(_Entry):
    """The program that runs the agent's loop, such as Codex."""

    name: str
    apis: tuple[str, ...]


class Provider(_Entry):
    name: str
    url: str
    key: str
    apis: tuple[str, ...]


class Model(_Entry):
    """The LLM a harness runs, and who serves it."""

    name: str
    id: str
    provider: Provider
    reasoning_effort: bool = True


def load(
    path: pathlib.Path = HERE / "agents.toml",
) -> tuple[dict[str, Harness], dict[str, Model]]:
    """Read the harnesses and the models by name."""

    held = tomllib.loads(path.read_text(encoding="utf-8"))
    named = {
        kind: {name: {"name": name, **entry} for name, entry in entries.items()}
        for kind, entries in held.items()
    }
    return (
        {name: Harness(**entry) for name, entry in named["harness"].items()},
        {
            name: Model.model_validate(
                {**entry, "provider": named["provider"][entry["provider"]]}
            )
            for name, entry in named["model"].items()
        },
    )


@dataclass(frozen=True, slots=True)
class Agent:
    """A harness running a model, paired with the prompt Lens or marimo offers to copy."""

    harness: Harness
    model: Model
    paired: Literal["lens", "marimo"] = "lens"

    @property
    def name(self) -> str:
        return f"{self.harness.name}-{self.model.name}"

    @property
    def api(self) -> str | None:
        """The wire API the harness reaches the model over, None when they share none."""

        served = self.model.provider.apis
        return next((api for api in self.harness.apis if api in served), None)

    def __call__(
        self, notebook: Notebook, messages: Iterable[str]
    ) -> Generator[Reply, None, None]:
        _install(self.harness.name)
        home = notebook.folder / "home"
        home.mkdir()
        (home / STATE).symlink_to(INSTALLED / STATE)
        env = {
            **{name: os.environ[name] for name in NETWORK if name in os.environ},
            **notebook.env,
            "HOME": str(home),
            "TMPDIR": str(home),
            "PATH": f"{notebook.env['PATH']}:{_folder_of('node')}",
        }
        task = {
            "harness": self.harness.name,
            "model": self.model.model_dump(),
            "api": self.api,
            "folder": str(notebook.path.parent),
            "env": env,
        }
        pairing = f"{self._pairing(notebook)}\n\n"
        with _runner(within=_confined(notebook.folder)) as tell:
            tell(task)
            for message in messages:
                turn = tell(f"{pairing}{message}")
                pairing = ""
                yield Reply(
                    text=turn["text"],
                    lens_errors=tuple(_RAISED.findall(json.dumps(turn["steps"]))),
                    tokens=turn["tokens"],
                    steps=turn["steps"],
                )

    def _pairing(self, notebook: Notebook) -> str:
        host = notebook.host
        prompt = (
            pair_prompt(host)
            if self.paired == "lens"
            else render_prompt(
                url=host.url.removesuffix(HOST_API_PATH), notebook_id=host.notebook_id
            )
        )
        # The marimo on the agent's path is the one this Lens is tested with.
        return prompt.replace("uvx marimo@latest", "marimo").strip()


@functools.cache
def _install(harness: str) -> None:
    """Install a harness once, while the other workers of a test run wait."""

    import fcntl

    INSTALLED.mkdir(parents=True, exist_ok=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(INSTALLED)}
    with (INSTALLED / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with _runner() as tell:
            tell({"harness": harness, "folder": str(INSTALLED), "env": env})


def _confined(folder: pathlib.Path) -> tuple[str, ...]:
    if sys.platform != "darwin" and "CI" not in os.environ:
        raise RuntimeError("Trials run on macOS, which confines the agent, or in CI.")
    return confined_to(folder, INSTALLED / STATE)


@contextlib.contextmanager
def _runner(
    within: tuple[str, ...] = (),
) -> Generator[Callable[[object], dict[str, Any]], None, None]:
    """Start `tests/trial-agent`, and give the call that hands it a line and reads its reply.

    The harness and the commands it starts share the runner's process group, so
    they all end with the block.
    """

    with (
        tempfile.TemporaryFile("w+") as errors,
        subprocess.Popen(
            [*within, "node", RUNNER],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
            start_new_session=True,
        ) as runner,
    ):
        asked, replies = runner.stdin, runner.stdout
        assert asked is not None and replies is not None

        def end() -> None:
            # macOS refuses a signal to a group whose processes have all ended.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(runner.pid, signal.SIGKILL)

        def tell(line: object) -> dict[str, Any]:
            late = threading.Event()
            timer = threading.Timer(TIME_LIMIT, lambda: (late.set(), end()))
            timer.start()
            try:
                print(json.dumps(line), file=asked, flush=True)
                printed = replies.readline()
            except BrokenPipeError:
                printed = ""
                # Closing it again would raise again and hide the errors.
                with contextlib.suppress(BrokenPipeError):
                    asked.close()
            finally:
                timer.cancel()
            if late.is_set():
                raise subprocess.TimeoutExpired(runner.args, TIME_LIMIT)
            if not printed:
                errors.seek(0)
                raise RuntimeError(f"The runner ended: {errors.read()}")
            reply = json.loads(printed)
            if "error" in reply:
                raise RuntimeError(reply["error"])
            return reply

        try:
            yield tell
        finally:
            end()


def _folder_of(command: str) -> pathlib.Path:
    found = shutil.which(command)
    if found is None:
        raise RuntimeError(f"no {command} on PATH")
    return pathlib.Path(found).parent
