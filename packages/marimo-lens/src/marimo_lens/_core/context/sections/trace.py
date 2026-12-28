"""The request's cells with the state of each output, and where the output came from."""

from __future__ import annotations

from ...types import CutCell
from .view import TRACED, Section, View

_UNKNOWN = 3


def render(view: View) -> str:
    request = view.request
    lines = ["Trace:"]
    unavailable = view.cut["unavailable"]
    if unavailable is not None:
        lines.append(f"- Lens could not read the notebook: {unavailable[:200]}")
    for cell_id in request["cellIds"][:TRACED]:
        cell = view.cells.get(cell_id)
        if cell is None:
            lines.append(f"- Cell {view.label(cell_id)}: not in the notebook")
        elif cell["withheld"]:
            lines.append(
                f"- Cell {view.located(cell_id)}: source withheld, {_state(cell)}"
            )
        else:
            lines.append(f"- Cell {view.located(cell_id)}: {_state(cell)}")
    if len(request["cellIds"]) > TRACED:
        lines.append(f"- {len(request['cellIds']) - TRACED} more cells")
    unknown = [step["id"] for step in view.cut["dataflow"] if step["parents"] is None]
    if unknown:
        named = ", ".join(view.label(cell_id) for cell_id in unknown[:_UNKNOWN])
        more = f" and {len(unknown) - _UNKNOWN} more" if len(unknown) > _UNKNOWN else ""
        lines.append(
            f"- Parents unknown for {named}{more}: neither a current analysis "
            "nor the kernel's graph describes the current code, so the "
            "dataflow stops there."
        )
    selection = request["selection"]
    target = selection["target"] if selection else None
    sources = (
        target["sources"] if target is not None and target["kind"] == "dom" else []
    )
    if target is not None and target["kind"] == "dom" and not target["cellIds"]:
        lines.append(
            "- Lens traced no notebook cell to the DOM target. Its markup may "
            "belong to the page around the notebook."
        )
    for source in sources[:TRACED]:
        selector = source.get("selector")
        value = f", value {selector}" if selector else ""
        lines.append(f"- Source: cell {view.label(source['cellId'])}{value}")
    render_source = selection["description"].get("renderSource") if selection else None
    if render_source:
        location = render_source["path"] + "".join(
            f":{value}"
            for value in (render_source.get("line"), render_source.get("column"))
            if value is not None
        )
        symbol = f" ({render_source['symbol']})" if "symbol" in render_source else ""
        lines.append(f"- Render source: {location[:300]}{symbol[:120]}")
    if len(lines) == 1:
        lines.append(
            "- No cells named. The record keeps each cell the request changes."
        )
    return "\n".join(lines)


def _state(cell: CutCell) -> str:
    if cell["state"] != "unrun":
        return str(cell["state"])
    return (
        "not run" if cell["lines"] is None else "not run, read from the notebook file"
    )


SECTION = Section(title="the trace", render=render)
