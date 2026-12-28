"""Run a Lens use case end to end on in-memory adapters and print what it recorded.

```console
$ python -m marimo_lens.dev list
$ python -m marimo_lens.dev scenario agent-interplay
$ python -m marimo_lens.dev scenario git-brief --brief
$ python -m marimo_lens.dev scenario agent-messaging
$ python -m marimo_lens.dev scenario agent-interplay --traits traits.json
```

Each scenario drives a headless Lens over a scripted notebook. It prints
each record line it wrote as JSON, one per line, and with `--brief` the brief
of the request it leaves open. `--traits` writes the traits the Lens published
to a file the widget playground opens with `?traits=<file>`.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime

from ._adapters.git.history import GitHistory
from ._adapters.memory.agents import ScriptedAgents
from ._compose.headless import HeadlessLens, headless, ticking_clock
from ._core.ports import Agent, Cause
from ._core.record.lines import Entry, serialize_line
from ._core.request import Author

CLAUDE = Author("Claude", color="crimson")
SALES = (
    ("load", "sales = [120, 95, -30, 60]", "load_sales"),
    ("net", "net = sum(sales)", "net_sales"),
    ("chart", "chart = net", "bar_chart"),
)


def agent_interplay(_folder: pathlib.Path) -> HeadlessLens:
    """The analyst asks, Claude points back, edits, and resolves, then reverts."""

    lens = headless(SALES)
    request = lens.select("chart", "Why is the bar so short?")
    lens.mark("chart", "The refunds pull it down", author=CLAUDE)
    lens.notebook.edit(
        "net", "net = sum(sale for sale in sales if sale > 0)", cause=Cause(run="run-1")
    )
    lens.notebook.run()
    lens.resolve(lens.requests[request.id], summary="Dropped refunds.", author=CLAUDE)
    lens.done(request)
    lens.notebook.edit("net", "net = sum(sales)", cause=Cause(run="run-2"))
    lens.notebook.run()
    lens.select("chart", "And now?")
    return lens


def attribution(_folder: pathlib.Path) -> HeadlessLens:
    """An agent works on the request whose brief it read, while the file changes and another request waits."""

    lens = headless(SALES)
    request = lens.select("chart", "Drop the refunds")
    lens.select("net", "Is this before tax?")
    lens.brief(request)
    lens.notebook.edit("chart", "chart = net / 2", cause=Cause(from_file=True))
    lens.notebook.edit("net", "net = sum(sales) - 30", cause=Cause(run="run-1"))
    lens.notebook.run()
    lens.resolve(lens.requests[request.id], summary="Subtracted 30.", author=CLAUDE)
    return lens


def agent_messaging(_folder: pathlib.Path) -> HeadlessLens:
    """Two requests wait for an agent, Claude connects and gets both, then Codex joins."""

    agents = ScriptedAgents()
    lens = headless(SALES, agents=agents)
    lens.select("chart", "Why is the bar so short?")
    lens.select("net", "Do refunds count against net?")
    agents.connect(Agent("claude", "Claude Code"))
    agents.connect(Agent("codex", "Codex"))
    lens.choose_agent("codex")
    lens.select("load", "Are the sales in euros?")
    for agent, messages in agents.inbox.items():
        for message in messages:
            sys.stderr.write(
                f"--- message to {agent}\n{json.dumps(message, indent=2)}\n"
            )
    return lens


def git_brief(folder: pathlib.Path) -> HeadlessLens:
    """Ana and Bo committed the notebook, and Claude changed it through Lens since."""

    notebook = folder / "sales.py"
    body = "\n\n".join(
        f"@app.cell\ndef {name}():\n    {code}\n    return" for _id, code, name in SALES
    )
    notebook.write_text(f"import marimo\n\napp = marimo.App()\n\n\n{body}\n")
    _git(folder, "init", "-q")
    _git(folder, "add", "sales.py")
    _git(folder, "commit", "-q", "-m", "Load the sales", author="Ana Smith")
    notebook.write_text(
        notebook.read_text().replace("net = sum(sales)", "net = sum(sales) - 30")
    )
    _git(folder, "commit", "-q", "-am", "Net out the chargebacks", author="Bo Chen")
    cells = [
        (cell_id, code.replace("sum(sales)", "sum(sales) - 30"), name)
        for cell_id, code, name in SALES
    ]
    # git dates its commits by the real clock, so Lens's clock starts now too.
    now = ticking_clock(datetime.now(UTC).isoformat())
    lens = headless(cells, clock=now, intent=(GitHistory(lambda: notebook),))
    first = lens.select("chart", "Why is the bar so short?")
    lens.notebook.edit("chart", "chart = net * 3", cause=Cause(run="run-1"))
    lens.resolve(lens.requests[first.id], summary="Tripled the bar.", author=CLAUDE)
    lens.select("chart", "Still short")
    return lens


def _git(folder: pathlib.Path, *arguments: str, author: str = "Ana Smith") -> None:
    subprocess.run(
        [
            "git",
            "-c",
            f"user.name={author}",
            "-c",
            "user.email=dev@example.com",
            *arguments,
        ],
        cwd=folder,
        check=True,
        capture_output=True,
    )


SCENARIOS: dict[str, Callable[[pathlib.Path], HeadlessLens]] = {
    "agent-interplay": agent_interplay,
    "agent-messaging": agent_messaging,
    "attribution": attribution,
    "git-brief": git_brief,
}


def _written_at(line: Entry) -> datetime:
    return datetime.fromisoformat(line.at)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m marimo_lens.dev")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="name every scenario")
    run = commands.add_parser("scenario", help="run a scenario and print its record")
    run.add_argument("name", choices=sorted(SCENARIOS))
    run.add_argument("--brief", action="store_true", help="also print the brief")
    run.add_argument(
        "--traits",
        type=pathlib.Path,
        help="write the traits the Lens published, for the widget playground",
    )
    arguments = parser.parse_args(argv)
    if arguments.command == "list":
        for name, scenario in SCENARIOS.items():
            print(f"{name}: {(scenario.__doc__ or '').strip()}")
        return 0
    with tempfile.TemporaryDirectory() as folder:
        lens = SCENARIOS[arguments.name](pathlib.Path(folder))
        assert lens.journal is not None
        read = lens.journal.read()
        written: list[Entry] = list(read.entries())
        for line in sorted(written, key=_written_at):
            sys.stdout.write(serialize_line(line).decode())
        if arguments.brief:
            print()
            print(lens.brief())
        if arguments.traits is not None:
            arguments.traits.write_text(json.dumps(lens.published, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
