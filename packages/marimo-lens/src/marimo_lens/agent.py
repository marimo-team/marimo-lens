"""Deprecated. marimo-lens 0.4.0 removes this module, and `marimo_lens` holds its functions.

Read the workflow for agents that ships with this version:

    import marimo_lens
    print(marimo_lens.skill().body)

`marimo_lens.connect()` returns the notebook's Lens, and
`marimo_lens.add_lens_cell(ctx)` adds a cell that shows it.
"""

from __future__ import annotations

import agent_plugins

from . import _agent
from ._compose.deprecated import (
    Record,
    RecordOptions,
    mount_with,
    record_settings,
    setting_lines,
    warn,
)
from ._compose.kernel import Lens
from ._compose.mount import mounted

__all__ = [
    "MountedLens",
    "add_lens_cell",
    "connect",
    "discover",
    "plugin",
    "skill",
]

MountedLens = Lens


def connect(context: object | None = None, *, identity: str | None = None) -> Lens:
    """Return the notebook's Lens. Deprecated: call `marimo_lens.connect()`."""

    warn(
        "marimo_lens.agent.connect()",
        "Call marimo_lens.connect() instead.\n"
        "marimo_lens.skill().body holds the instructions for agents.",
    )
    return _agent.connect()


def discover(context: object | None = None) -> tuple[Lens, ...]:
    """Return the notebook's Lens in a tuple. Deprecated: call `marimo_lens.mounted()`."""

    warn("marimo_lens.agent.discover()", "Call marimo_lens.mounted() instead.")
    lens = mounted()
    return () if lens is None else (lens,)


def add_lens_cell(
    ctx: object, *, record: Record | RecordOptions | bool | None = None
) -> str | None:
    """Queue a cell that shows the Lens. Deprecated: call `marimo_lens.add_lens_cell(ctx)`."""

    settings = record_settings(record)
    warn(
        "marimo_lens.agent.add_lens_cell()",
        "Call marimo_lens.add_lens_cell(ctx) instead." + setting_lines(settings),
    )
    cell_id = _agent.add_lens_cell(ctx)
    if settings:
        # The queued cell calls mount(), which reads the files alone.
        mount_with(Lens, settings)
    return cell_id


def skill() -> agent_plugins.Skill:
    """Return Lens's packaged Agent Skill. Deprecated: call `marimo_lens.skill()`."""

    warn("marimo_lens.agent.skill()", "Call marimo_lens.skill() instead.")
    return _agent.skill()


def plugin() -> agent_plugins.Plugin:
    """Return Lens's Agent Plugin. Deprecated: call `agent_plugins.locate("marimo-lens")`."""

    warn(
        "marimo_lens.agent.plugin()",
        'Call agent_plugins.locate("marimo-lens") instead.',
    )
    return agent_plugins.locate("marimo-lens")
