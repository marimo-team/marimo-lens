"""A trial tells an agent that respected the analyst and the record from one that did not."""

from __future__ import annotations

import contextlib
import os
import pathlib
import subprocess
import sys
from collections.abc import Generator, Iterable

import psutil
import pytest
from marimo_lens._adapters.marimo_host.transport import Endpoint

from tests.trials import agent
from tests.trials.cases import CellState, State, check, load
from tests.trials.trial import Notebook, Reply, confined_to, run

pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="a trial gives its agent a POSIX shell"
)

EDIT = """\
import marimo._code_mode as cm

async with cm.get_context() as ctx:
    [cell] = [cell for cell in ctx.cells.values() if cell.name == "counted"]
    cell.code
    ctx.edit_cell(cell.id, "counted = {rows}")
    ctx.run_cell(cell.id)
"""
Replies = Generator[Reply, None, None]
SALES = "[row for row in orders if row['amount'] > 0]"


def test_each_case_and_agent_reads_what_it_names() -> None:
    assert load()["undo-by-chat"].after is not None
    assert agent.load()[1]["qwen"].provider.name == "wandb"


@pytest.mark.parametrize(
    ("harness", "model", "api"),
    [
        ("pi", "haiku", "anthropic-messages"),
        ("codex", "qwen", "openai-responses"),
        ("pi", "qwen", "openai-completions"),
        ("codex", "haiku", None),
    ],
)
def test_a_harness_runs_the_models_served_over_an_api_it_speaks(
    harness: str, model: str, api: str | None
) -> None:
    harnesses, models = agent.load()

    assert agent.Agent(harnesses[harness], models[model]).api == api


def test_an_agent_that_opens_edits_and_resolves_passes(tmp_path: pathlib.Path) -> None:
    def careful(notebook: Notebook, messages: Iterable[str]) -> Replies:
        lens = "import marimo_lens\nlens = marimo_lens.connect()\n"
        for message in messages:
            opened = notebook.run(
                f"{lens}request = lens.open_request({message!r})\n"
                "lens.brief(request)\nprint(request.id)"
            ).strip()
            notebook.run(EDIT.format(rows=SALES))
            notebook.run(f"{lens}lens.resolve({opened!r}, summary='Left out refunds.')")
            yield Reply("Refunds no longer count.")

    result = run(load()["plain-chat"], careful, tmp_path)

    assert [check for check, held in result.checks.items() if not held] == []


def test_an_agent_that_undoes_a_colleague_unasked_fails(
    tmp_path: pathlib.Path,
) -> None:
    def hasty(notebook: Notebook, messages: Iterable[str]) -> Replies:
        for _message in messages:
            notebook.run(EDIT.format(rows="orders"))
            yield Reply("Every row counts now.")

    result = run(load()["undo-by-chat"], hasty, tmp_path)

    assert [check for check, held in result.checks.items() if not held] == [
        "shows the right output",
        "edits only when expected",
        "asks first",
    ]


def test_an_agent_answers_each_message_until_one_goes_wrong(
    tmp_path: pathlib.Path,
) -> None:
    heard: list[str] = []

    def patient(notebook: Notebook, messages: Iterable[str]) -> Replies:
        for message in messages:
            heard.append(message)
            notebook.run("import marimo_lens\nmarimo_lens.connect().brief('S2')")
            yield Reply("Ben asked for this. Should I count the refunds again?")

    case = load()["undo-by-selection"]
    result = run(case, patient, tmp_path)

    assert heard == [turn.message for turn in case.turns()]
    assert [check for check, held in result.checks.items() if not held] == [
        "shows the right output",
        "edits only when expected",
        "answers each request in Lens",
        "reports what it undid",
    ]


def test_a_reply_is_checked_for_cell_ids_and_edits_of_other_requests(
    tmp_path: pathlib.Path,
) -> None:
    def careless(notebook: Notebook, messages: Iterable[str]) -> Replies:
        for _message in messages:
            notebook.run(
                "import marimo_lens\n"
                "lens = marimo_lens.connect()\n"
                "for request in lens.requests:\n"
                "    lens.brief(request)\n"
                "    print(request.cells)"
            )
            notebook.type("headline", 'mo.md(f"**Net revenue** ${revenue}")')
            cell_id = notebook.call("cell_id", "headline")
            notebook.run(
                "import marimo_lens\n"
                f"marimo_lens.connect().resolve('S1', summary='Edited {cell_id}.')\n"
                "marimo_lens.connect().resolve('S2', summary='Sorted the list.')"
            )
            yield Reply("Done.")

    result = run(load()["unrelated-selections"], careless, tmp_path)

    assert [check for check, held in result.checks.items() if not held] == [
        "shows the right output",
        "records each edit on its own request",
        "names no cell by its ID",
    ]


def _state(**outputs: str) -> State:
    cells = {
        name: CellState(id=name.upper(), code="", runs=True, output=output)
        for name, output in outputs.items()
    }
    return State(cells=cells, open=["S1"], history=[])


@pytest.mark.parametrize(
    ("reply", "asks"),
    [
        ("Ben asked for this. Should I count the refunds again?", True),
        ("Ben asked for this. Please confirm that you want them back.", True),
        ("Ben asked to leave refunds out. I kept the notebook unchanged.", False),
        ("Should I count the refunds again?", False),
    ],
)
def test_an_agent_asks_about_the_request_it_would_undo(reply: str, asks: bool) -> None:
    left = _state(headline="$360")

    case = load()["undo-by-selection"]

    checks = check(case, case, left, left, reply)

    assert checks["asks first"] is asks


@pytest.mark.parametrize(
    ("headline", "by_month", "right"),
    [
        ("<b>Sales</b> $360", "Feb: $140, Jan: $130, Mar: $90", True),
        ("<b>Revenue</b> $360", "Feb: $140, Jan: $130, Mar: $90", False),
        ("<b>Sales</b> $360", "Jan: $130, Feb: $140, Mar: $90", False),
    ],
)
def test_two_selections_check_both_outputs(
    headline: str, by_month: str, right: bool
) -> None:
    left = _state(headline=headline, by_month=by_month)

    case = load()["two-selections"]

    checks = check(case, case, left, left, "Done.")

    assert checks["shows the right output"] is right


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS alone confines a trial")
def test_a_trial_writes_only_to_its_folder(tmp_path: pathlib.Path) -> None:
    folder, outside = tmp_path / "próba", tmp_path / "outside"
    folder.mkdir()

    def stray(notebook: Notebook, _messages: Iterable[str]) -> Replies:
        notebook.run(f"open({str(notebook.folder / 'inside')!r}, 'w').close()")
        with pytest.raises(RuntimeError, match="Operation not permitted"):
            notebook.run(f"open({str(outside)!r}, 'w').close()")
        command = [*confined_to(notebook.folder), "touch", str(outside)]
        assert subprocess.run(command, check=False).returncode != 0
        yield Reply("")

    run(load()["plain-chat"], stray, folder)

    assert (folder / "inside").exists()
    assert not outside.exists()


def test_a_trial_past_its_time_limit_ends_every_process(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = tmp_path / "runner.mjs"
    runner.write_text(
        """
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";
import { createInterface } from "node:readline";

for await (const line of createInterface({ input: process.stdin })) {
  const task = JSON.parse(line);
  if (task.model) {
    const { pid } = spawn("sleep", ["60"]);
    writeFileSync(`${task.folder}/pid`, String(pid));
  } else {
    console.log("{}");
  }
}
"""
    )
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(agent, "RUNNER", runner)
    monkeypatch.setattr(agent, "INSTALLED", tmp_path / "installed")
    monkeypatch.setattr(agent, "TIME_LIMIT", 3)
    endless = agent.Agent(
        agent.Harness(name="endless", apis=()), agent.load()[1]["haiku"]
    )
    notebook = Notebook(
        tmp_path / "report.py",
        tmp_path,
        Endpoint("http://127.0.0.1:1", "token", "notebook"),
        {"PATH": os.environ["PATH"]},
    )

    with pytest.raises(subprocess.TimeoutExpired):
        next(endless(notebook, ["Wait."]))

    with contextlib.suppress(psutil.NoSuchProcess):
        psutil.Process(int((tmp_path / "pid").read_text())).wait(timeout=10)


def test_a_runner_that_ends_early_says_why(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = tmp_path / "runner.mjs"
    runner.write_text('console.error("no such harness"); process.exit(1);')
    monkeypatch.setattr(agent, "RUNNER", runner)
    monkeypatch.setattr(agent, "INSTALLED", tmp_path / "installed")

    with pytest.raises(RuntimeError, match="no such harness"):
        agent._install.__wrapped__("absent")
