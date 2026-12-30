"""The cells upstream of the request's cells, nearest first, and the cells they feed."""

from __future__ import annotations

from .view import Section, View, count

# The brief names the cells of its nearest steps and counts the rest.
STEPS = 3
CELLS_PER_STEP = 6
_SHOWN = 3


def render(view: View) -> str:
    asked, *upstream = view.layers or [[]]
    readers, mutates = view.readers, view.cut["mutates"]
    if not upstream and not readers and not mutates:
        return ""
    cells = len(view.cut["dataflow"]) - len(asked)
    lines = [f"Upstream, nearest first ({count(cells, 'cell')} in all):"]
    for distance, layer in enumerate(upstream[:STEPS], start=1):
        shown = ", ".join(view.located(step["id"]) for step in layer[:CELLS_PER_STEP])
        more = len(layer) - CELLS_PER_STEP
        lines.append(
            f"- {count(distance, 'step')}: {shown}"
            + (f", and {more} more" if more > 0 else "")
        )
    if further := upstream[STEPS:]:
        lines.append(
            f"- {STEPS + 1} to {len(upstream)} steps: "
            f"{count(sum(map(len, further)), 'cell')} in {view.calls.dataflow(view.title)}"
        )
    if readers:
        named = ", ".join(view.label(cell_id) for cell_id in readers[:_SHOWN])
        lines.append(
            f"- These cells also feed {count(len(readers), 'other cell')}, such as {named}. "
            "A change upstream reruns them too."
        )
    lines.extend(map(view.mutator, mutates[:_SHOWN]))
    if len(mutates) > _SHOWN:
        lines.append(f"- {len(mutates) - _SHOWN} more cells outside the graph")
    return "\n".join(lines)


SECTION = Section(title="the dataflow", render=render)
