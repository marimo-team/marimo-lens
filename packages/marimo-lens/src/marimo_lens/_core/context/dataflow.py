"""Render every cell a request depends on, for an agent that needs more than the brief's nearest steps."""

from __future__ import annotations

import builtins
from collections.abc import Mapping

from ..types import Cut, CutStep
from .policy import DATAFLOW_CHARACTERS
from .sections.view import View, count, names


def render_dataflow(cut: Cut | None) -> str:
    """Every cell of the cut's dataflow, one line each, nearest first, bounded in characters.

    It holds no code: each cell appears by ID, name, lines in the notebook file,
    and the names it defines and reads, so an agent opens only the cells it
    needs.
    """

    if cut is None:
        return "No open request, so no cells to lay out."
    view = View.of(cut, DATAFLOW_CHARACTERS)
    changed = _changed(cut)
    layers = view.layers
    asked = ", ".join(view.located(step["id"]) for step in layers[0]) if layers else ""
    # A live kernel knows no file lines.
    located = any(cell["lines"] is not None for cell in cut["cells"])
    legend = (
        "Cells appear nearest first, by ID and name, with "
        f"{'their lines in the notebook file, ' if located else ''}the names they "
        "define and read, and the cells outside this list that read them. A "
        "step is one dependency hop upstream."
    )
    blocks = [
        f"# Dataflow of request {view.title}: {asked or 'no cells'}",
        legend,
        *(
            "\n".join(
                [
                    f"{count(distance, 'step')} upstream:"
                    if distance
                    else "The request's cells:",
                    *(_line(view, step["id"], changed, step) for step in layer),
                ]
            )
            for distance, layer in enumerate(layers)
        ),
    ]
    if any(step["parents"] is None for step in cut["dataflow"]):
        blocks.append(
            "Parents are unknown where the kernel compiled other code than the "
            "notebook holds and no analysis of the current notebook names "
            "them. The list stops at such a cell, so read its code for what "
            "it depends on."
        )
    if view.readers:
        lines = (_line(view, cell_id, changed) for cell_id in view.readers)
        blocks.append("\n".join(["Cells outside this list that read it:", *lines]))
    if cut["mutates"]:
        heading = (
            "Cells that may change these cells' objects in place, which "
            "marimo's graph does not link:"
        )
        blocks.append("\n".join([heading, *map(view.mutator, cut["mutates"])]))
    text = "\n\n".join(blocks)
    if len(text) <= DATAFLOW_CHARACTERS:
        return text
    notice = f"\n[Dataflow shortened to its {DATAFLOW_CHARACTERS:,}-character budget.]"
    return text[: DATAFLOW_CHARACTERS - len(notice)].rsplit("\n", 1)[0] + notice


def _line(
    view: View,
    cell_id: str,
    changed: Mapping[str, list[str]],
    step: CutStep | None = None,
) -> str:
    """One cell. `step` is its place in the dataflow, or None for a cell outside that reads it."""

    cell = view.cells[cell_id]
    parts = [f"- {view.located(cell_id)}"]
    if cell["withheld"]:
        parts.append("source withheld")
    if cell["defines"] is None:
        parts.append("names unknown")
    if cell["defines"]:
        parts.append(f"defines {names(cell['defines'])}")
    if refs := [name for name in cell["reads"] or () if not hasattr(builtins, name)]:
        parts.append(f"reads {names(refs)}")
    if step is not None and step["parents"] is None:
        parts.append("parents unknown")
    if step is not None and step["readBy"]:
        parts.append(f"also read by {count(len(step['readBy']), 'other cell')}")
    if cell_id in changed:
        parts.append("requests " + ", ".join(changed[cell_id]))
    return "; ".join(parts)


def _changed(cut: Cut) -> dict[str, list[str]]:
    """Each cell's recorded changes, as request label and status."""

    changed: dict[str, list[str]] = {}
    if cut["request"]["cellIds"]:
        for row in cut["earlier"]:
            for change in row["changes"]:
                if change["cellId"]:
                    changed.setdefault(change["cellId"], []).append(
                        f"{row['label'] or row['id']} {change['status']}"
                    )
    return changed
