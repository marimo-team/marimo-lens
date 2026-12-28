"""The cut as brief sections read it, and the wording they share."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ...notebook.snapshot import named_cell
from ...record.parts import authored_selector
from ...types import Cut, CutCell, CutMutator, CutRequest, CutStep
from ..calls import BriefCalls, reader_calls

# Earlier requests keep the reason an analyst gave, which follows the ask.
EARLIER_NOTE = 200
SHORT_NOTE = 80
# The most lines a list of comments, marks, writers, or other requests shows.
ROWS = 8
# The request's cells the trace names.
TRACED = 16


@dataclass(frozen=True, slots=True)
class View:
    """One public cut, with its cells by ID, its reader's calls, and the brief's budget.

    `traced` holds the cells whose output state the brief's trace gives.
    """

    cut: Cut
    cells: Mapping[str, CutCell]
    calls: BriefCalls
    budget: int
    traced: frozenset[str]

    @classmethod
    def of(cls, cut: Cut, budget: int, *, trace: bool = False) -> View:
        cells = {cell["id"]: cell for cell in cut["cells"]}
        traced = frozenset(cut["request"]["cellIds"][:TRACED] if trace else ())
        return cls(cut, cells, reader_calls(cut["reader"]), budget, traced)

    @property
    def request(self) -> CutRequest:
        return self.cut["request"]

    @property
    def title(self) -> str:
        """The request's label, or its ID when it has none."""

        return self.request["label"] or self.request["id"]

    @property
    def reach(self) -> set[str] | None:
        """The request's cells and upstream, or None for a request that names none."""

        if not self.request["cellIds"]:
            return None
        return {step["id"] for step in self.cut["dataflow"]}

    @property
    def layers(self) -> list[list[CutStep]]:
        """The dataflow's cells by distance, the request's own cells first."""

        layers: list[list[CutStep]] = []
        for step in self.cut["dataflow"]:
            if step["distance"] == len(layers):
                layers.append([])
            layers[step["distance"]].append(step)
        return layers

    @property
    def readers(self) -> list[str]:
        """The cells outside the dataflow that read it, in notebook order."""

        outside = {reader for step in self.cut["dataflow"] for reader in step["readBy"]}
        return [cell_id for cell_id in self.cells if cell_id in outside]

    def mutator(self, found: CutMutator) -> str:
        """Say what a cell outside the dataflow may change in place."""

        return (
            f"- Outside the graph: {self.located(found['id'])} may change "
            f"{names(found['names'])} in place, so it may run before or after "
            "these cells."
        )

    def label(self, cell_id: str, name: str | None = None) -> str:
        """Name a cell by its ID, with its name or the names it defines.

        `name` stands in when the notebook has no name for the cell, such
        as a name the record kept.
        """

        cell = self.cells.get(cell_id)
        if cell is None:
            return named_cell(cell_id, name, ())
        return named_cell(cell_id, cell["name"] or name, cell["defines"] or ())

    def located(self, cell_id: str) -> str:
        """Name a cell with its lines in the notebook file, when Lens read the file."""

        cell = self.cells.get(cell_id)
        label = self.label(cell_id)
        if cell is None or cell["lines"] is None:
            return label
        first, last = cell["lines"]
        return f"{label}, lines {first}-{last}"


@dataclass(frozen=True, slots=True)
class Section:
    """One brief section: the title the left-out notice names, and its renderer.

    `render` returns the section's text, or an empty string to leave it
    out. `follows` names the section this one continues: shown right after
    it, the two join without a blank line between them and fit the budget or
    stay out together.
    """

    title: str
    render: Callable[[View], str]
    follows: str | None = None


def quote(text: str, maximum: int) -> str:
    """Quote `text` in at most `maximum` characters.

    A longer text is cut to `maximum` and ends with `...` when
    `maximum` is above three.
    """

    flat = " ".join(text.split())
    if len(flat) > maximum:
        flat = flat[: maximum - 3] + "..." if maximum > 3 else flat[:maximum]
    return as_json(flat)


def dom_target(selector: str) -> str:
    """Name a DOM target by the selector its page's source holds, if any."""

    authored = authored_selector(selector)
    return (
        "an element with no unique id"
        if authored is None
        else f"the DOM target {as_json(authored)}"
    )


def as_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def span(start: int, end: int) -> str:
    return f"line {start}" if start == end else f"lines {start} to {end}"


def names(found: Sequence[str], limit: int = 6) -> str:
    shown = ", ".join(f"`{name}`" for name in found[:limit])
    return shown + (f" and {len(found) - limit} more" if len(found) > limit else "")
