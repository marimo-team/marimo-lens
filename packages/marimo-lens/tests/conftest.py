from __future__ import annotations

import getpass
import os
import pathlib

import pytest
from hypothesis import settings

from tests.support.kernel import SALES, FakeNotebook

pytest_plugins = ("tests.trials.plugin",)

settings.register_profile(
    "lens", max_examples=20, stateful_step_count=18, derandomize=True, deadline=None
)
settings.register_profile(
    "deep", max_examples=200, stateful_step_count=50, deadline=None
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "lens"))


@pytest.fixture(autouse=True)
def analyst(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> str:
    """The user the kernel runs as, whom Lens names as the analyst.

    Git reads no global or system configuration, so the machine's git identity
    stays out of the tests and Lens names the analyst by login.
    """

    empty = tmp_path_factory.getbasetemp() / "gitconfig"
    empty.touch()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(getpass, "getuser", lambda: "Analyst")
    return "Analyst"


class _Runtime:
    """Stands in for a marimo runtime's identity, which a mounted Lens belongs to."""


@pytest.fixture(autouse=True)
def runtime(monkeypatch: pytest.MonkeyPatch) -> object:
    """Give a test that runs no marimo kernel a runtime to mount its one Lens in.

    Kernel reads still find no kernel, as in plain Python. A test that
    installs a `FakeNotebook` mounts in that notebook's runtime instead.
    """

    from marimo_lens._compose import mount

    scope = _Runtime()
    kernel_scope = mount.current_runtime_scope
    monkeypatch.setattr(mount, "current_runtime_scope", lambda: kernel_scope() or scope)
    return scope


@pytest.fixture
def notebook(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> FakeNotebook:
    """The `SALES` notebook saved as `sales.py` in a temporary folder."""

    return FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))
