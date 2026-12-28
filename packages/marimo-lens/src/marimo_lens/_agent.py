"""Reach the notebook's Lens from code mode: `connect`, `add_lens_cell`, and `skill`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, cast

import agent_plugins

from ._compose.kernel import Lens
from ._compose.mount import in_runtime, mounted
from ._compose.registry import shown_in
from ._core.errors import LensError

_DISTRIBUTION_NAME = "marimo-lens"
_SKILL_NAME = "marimo-lens"
_LENS_CELL_MARKER = "# marimo-lens: agent-managed Lens cell"
# Private bindings introduce no public names into marimo's dataflow graph.
_LENS_CELL_CODE = f"""\
{_LENS_CELL_MARKER}
from marimo_lens import mount as _mount

_mount()
"""


class _CodeModeCell(Protocol):
    id: object
    status: object


def skill() -> agent_plugins.Skill:
    """Return Lens's packaged Agent Skill.

    Its `body` is the skill's text, and `file()` finds a reference.

    Examples:
        ```python
        print(marimo_lens.skill().body)
        print(marimo_lens.skill().file("references/workflow.md").read_text())
        ```
    """

    return agent_plugins.locate(_DISTRIBUTION_NAME).skill(_SKILL_NAME)


def connect() -> Lens:
    """Return the Lens mounted in the active marimo notebook.

    Call it at the start of each code-mode call. It is cheap and returns the
    same Lens until the notebook closes it.

    Examples:
        ```python
        lens = marimo_lens.connect()
        print(lens.requests)
        ```

    Raises:
        LensError: `lens_unavailable`: no Lens is mounted, or no marimo kernel is active.
    """

    if not in_runtime():
        raise LensError(
            "lens_unavailable",
            "connect() runs in a marimo notebook's kernel, and none is active "
            "here. Read a notebook file with marimo_lens.files.read().",
        )
    lens = mounted()
    if lens is None:
        raise LensError(
            "lens_unavailable",
            "No Lens is mounted in this notebook. Mount one with "
            "marimo_lens.add_lens_cell(ctx) in code mode, or "
            "marimo_lens.mount() in a cell.",
        )
    return lens


def add_lens_cell(ctx: object) -> str | None:
    """Queue a collapsed notebook cell that mounts the notebook's Lens, and return its ID.

    The cell calls `mount()`, so the Lens takes the notebook's file settings.
    The code-mode context creates and runs cells when its context manager
    exits, so call `connect()` in a later kernel call.

    When a Lens is mounted, this queues nothing and returns the agent-managed
    cell's ID, or the ID of the cell that shows the Lens, or None when no cell
    shows it. When the notebook holds the agent-managed cell and no Lens is
    mounted, that cell runs again unless it is queued, running, or disabled.

    Examples:
        ```python
        async with cm.get_context() as ctx:
            marimo_lens.add_lens_cell(ctx)
        ```

    Args:
        ctx: The open code-mode context, from `cm.get_context()`.

    Raises:
        LensError: `lens_cell_exists`: the notebook holds several agent-managed cells.
        TypeError: The context lacks the code-mode cell calls.
    """

    create_cell = getattr(ctx, "create_cell", None)
    run_cell = getattr(ctx, "run_cell", None)
    find_cells = getattr(getattr(ctx, "cells", None), "find", None)
    if not callable(create_cell) or not callable(run_cell) or not callable(find_cells):
        raise TypeError("ctx must be a live marimo code-mode context")

    existing = cast(Sequence[_CodeModeCell], find_cells(_LENS_CELL_MARKER))
    if len(existing) > 1:
        raise LensError(
            "lens_cell_exists",
            "The notebook has several agent-managed Lens cells. "
            "Delete all but one before adding another.",
        )
    lens = mounted()
    if lens is not None:
        return str(existing[0].id) if existing else shown_in(lens)
    if existing:
        cell_id = str(existing[0].id)
        if existing[0].status not in {"queued", "running", "disabled"}:
            run_cell(cell_id)
        return cell_id
    cell_id = create_cell(_LENS_CELL_CODE, hide_code=True)
    run_cell(cell_id)
    return str(cell_id)
