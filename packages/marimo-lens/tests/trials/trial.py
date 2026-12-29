"""Run one case: a colleague works, the analyst asks, and the agent answers.

Each person opens the notebook on a server of their own, under their own git
identity, so the record beside it tells them apart as it does for a team. Each
server publishes its host record in the trial's folder, so `marimo pair list`
shows an agent this notebook alone. An agent also runs code in the kernel, so
the server writes only to the trial's folder.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from marimo_lens._adapters.marimo_host.transport import Endpoint

from tests.support.host import change, marimo_edit, post, started
from tests.trials.cases import Case, State, check

HERE = pathlib.Path(__file__).parent
PACKAGE = HERE.parents[1]
COMMANDS = pathlib.Path(sys.executable).parent
ANALYST = "Ana"
_SANDBOX = """\
(version 1)
(allow default)
(deny signal (target others))
(allow signal (target same-sandbox))
(deny file-write*)
(allow file-write* {folders}
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper")
  (literal "/dev/tty") (literal "/dev/ptmx") (regex #"^/dev/ttys[0-9]+$")
  (subpath "/dev/fd"))
"""


def confined_to(*folders: pathlib.Path) -> tuple[str, ...]:
    """The command that runs another so it writes only to `folders`.

    It also signals only its own processes. Only macOS has `sandbox-exec`, so
    the command is empty elsewhere.
    """

    if sys.platform != "darwin":
        return ()
    allowed = " ".join(
        # The profile holds non-ASCII characters as they are.
        f"(subpath {json.dumps(str(folder.resolve()), ensure_ascii=False)})"
        for folder in folders
    )
    return ("sandbox-exec", "-p", _SANDBOX.format(folders=allowed))


@dataclass(frozen=True, slots=True)
class Notebook:
    """The notebook one person has open.

    `folder` is the trial's own, which holds everything it writes. `env`
    reaches this notebook and holds nothing of the caller's agent session.
    """

    path: pathlib.Path
    folder: pathlib.Path
    host: Endpoint
    env: Mapping[str, str]

    def run(self, code: str) -> str:
        """Run `code` in the kernel as an agent's code run, and return what it prints."""

        done = subprocess.run(
            [
                *("marimo", "pair", "execute", "--file", "-"),
                *("--notebook", self.host.notebook_id),
            ],
            input=code,
            env=dict(self.env),
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        result = json.loads(done.stdout)
        if not result["success"]:
            raise RuntimeError(result["stderr"] or result["error"])
        return result["stdout"] or ""

    def call(self, name: str, *arguments: object) -> Any:
        """Call a function of `kernel.py` in the notebook's kernel."""

        printed = self.run(
            "import json\n"
            "from tests.trials import kernel\n"
            f"print(json.dumps(await kernel.{name}(*{arguments!r})))"
        )
        # Code mode first prints a line for each cell it edited or ran.
        return json.loads(printed.splitlines()[-1])

    def type(self, cell: str, code: str) -> None:
        """Edit and run a cell in the editor, as a person does."""

        cell_id = self.call("cell_id", cell)
        changed = {"id": cell_id, "name": cell, "code": code}
        change(self.host, {"kind": "replace_cell", "base_etag": "*", "cell": changed})
        runs = {"cells": [{"id": cell_id}]}
        post(self.host, "runtime/runs", runs, ok=(200, 201, 202))


@dataclass(frozen=True, slots=True)
class Reply:
    """What the agent said to one message, and the run behind it as its harness reports it."""

    text: str
    lens_errors: tuple[str, ...] = ()
    tokens: int = 0
    steps: Sequence[Mapping[str, Any]] = ()


Answer = Callable[[Notebook, Iterable[str]], Generator[Reply, None, None]]
"""How an agent answers what the analyst says about the notebook, one message after another."""


@dataclass(frozen=True, slots=True)
class Result:
    """The replies to each message until one missed a check, and the last one's checks."""

    checks: Mapping[str, bool]
    replies: Sequence[Reply]


def run(case: Case, answer: Answer, folder: pathlib.Path) -> Result:
    """Run `case` in the empty `folder`, which keeps the notebook and its record."""

    folder = folder.resolve()
    path = shutil.copytree(HERE / "workspace", folder / "work") / "report.py"
    if case.after is not None:
        with _opened(path, folder, case.after.asker) as notebook:
            notebook.call("select", case.after.cell, case.after.note)
            notebook.call("work", "S1", case.after.edits)
            notebook.call("resolve", "S1", case.after.summary)
    with _opened(path, folder, ANALYST) as notebook:
        for draft in case.drafts:
            notebook.type(draft.cell, draft.code)
        for pointed in case.selections:
            notebook.call(
                "select", pointed.cell, pointed.note, pointed.at, pointed.image
            )
        turns, replies = case.turns(), []
        checks: Mapping[str, bool] = {}
        state: State = notebook.call("state")
        with contextlib.closing(
            answer(notebook, (turn.message for turn in turns))
        ) as answers:
            for turn, reply in zip(turns, answers, strict=True):
                before, state = state, notebook.call("state")
                checks = check(case, turn, before, state, reply.text)
                replies.append(reply)
                if not all(checks.values()):
                    break
    return Result(checks, replies)


@contextlib.contextmanager
def _opened(
    path: pathlib.Path, folder: pathlib.Path, person: str
) -> Generator[Notebook, None, None]:
    """Serve the notebook to `person` with every cell run, until the block ends."""

    home = pathlib.Path(tempfile.mkdtemp(prefix=f"{person}-", dir=folder))
    identity = home / "gitconfig"
    identity.write_text(
        f"[user]\n\tname = {person}\n\temail = {person.lower()}@example.com\n"
    )
    env = {
        "HOME": str(home),
        "TMPDIR": str(home),
        "USER": os.environ.get("USER", person),
        "PATH": f"{COMMANDS}:/usr/bin:/bin",
        "GIT_CONFIG_GLOBAL": str(identity),
        "XDG_STATE_HOME": str(home),
    }
    # The kernel imports `kernel.py`, so its server alone finds this package.
    served = {**env, "PYTHONPATH": str(PACKAGE)}
    with marimo_edit(path, home, env=served, within=confined_to(folder)) as record:
        notebook = Notebook(path, folder, started(path, record), env)
        notebook.call("run_all")
        yield notebook
