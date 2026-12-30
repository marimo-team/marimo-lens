"""The pytest options that choose a trial's harness and model, and what trials cost."""

from __future__ import annotations

import statistics
from collections import defaultdict

import pytest

from tests.trials import cases
from tests.trials.agent import Agent, load


def pytest_addoption(parser: pytest.Parser) -> None:
    harnesses, models = load()
    group = parser.getgroup("trials", "agent trials, which -m trial runs")
    group.addoption(
        "--model",
        action="append",
        choices=models,
        help=f"the LLM to try, {next(iter(models))} by default. Repeatable.",
    )
    group.addoption(
        "--harness",
        choices=harnesses,
        default=next(iter(harnesses)),
        help="the program that runs the model, %(default)s by default",
    )
    group.addoption("--repeat", type=int, default=1, help="trials of each case")
    group.addoption(
        "--paired",
        choices=("lens", "marimo"),
        default="lens",
        help="whose pair prompt the agent starts from",
    )


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if metafunc.definition.get_closest_marker("trial") is None:
        return
    given, held = metafunc.config.option, cases.load()
    harnesses, models = load()
    agents = [
        Agent(harnesses[given.harness], models[name], given.paired)
        for name in given.model or [next(iter(models))]
    ]
    metafunc.parametrize("case", held.values(), ids=held)
    metafunc.parametrize("agent", agents, ids=[agent.name for agent in agents])
    metafunc.parametrize("attempt", range(1, given.repeat + 1))


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Print what each agent passed and read, which the test results leave out."""

    trials = defaultdict(list)
    for outcome in ("passed", "failed"):
        for report in terminalreporter.stats.get(outcome, []):
            read = dict(report.user_properties)
            if "tokens" in read:
                trials[read["agent"]].append((outcome == "passed", read))
    if not trials:
        return
    terminalreporter.section("agent trials")
    for name, results in trials.items():
        passed = sum(held for held, _read in results)
        tokens = statistics.median(read["tokens"] for _held, read in results)
        errors = sum(read["lens_errors"] for _held, read in results)
        terminalreporter.line(
            f"{name}: {passed}/{len(results)} passed, "
            f"{tokens:,.0f} input tokens at the median, {errors} Lens errors"
        )
