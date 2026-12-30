"""The marks agents left on the request's cells and upstream."""

from __future__ import annotations

from .view import ROWS, SHORT_NOTE, Section, View, as_json, quote


def render(view: View) -> str:
    shown = view.cut["marks"]
    if not shown:
        return ""
    scope = "on these cells and upstream" if view.request["cellIds"] else "anywhere"
    lines = [f"Marks agents left {scope}:"]
    for mark in shown[:ROWS]:
        where = ", ".join(view.label(cell_id) for cell_id in mark["cellIds"]) + (
            f", on {as_json(mark['text'])}" if mark["text"] is not None else ""
        )
        replies = mark["comments"]
        said = f" ({replies} comment{'s' if replies != 1 else ''})" if replies else ""
        lines.append(
            f"- {mark['label']} by {mark['author']} on {where}: "
            f"{quote(mark['note'], SHORT_NOTE)}{said}"
        )
    if len(shown) > ROWS:
        lines.append(f"- {len(shown) - ROWS} more in {view.calls.marks}")
    return "\n".join(lines)


SECTION = Section(title="marks", render=render)
