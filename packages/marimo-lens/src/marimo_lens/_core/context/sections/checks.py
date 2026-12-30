"""The checks about the request that the trace does not already state."""

from __future__ import annotations

from .view import Section, View

# The rules about a stale or failed output, which the trace states for its cells.
_OUTPUT_STATE = frozenset({"LV001", "LV002"})
_SHOWN = 8


def render(view: View) -> str:
    shown = [
        item
        for item in view.cut["checks"]
        if item["code"] not in _OUTPUT_STATE or item["cellId"] not in view.traced
    ]
    if not shown:
        return ""
    lines = ["Checks:"]
    lines.extend(
        f"- {item['code']} {item['name']}: {item['message']}" for item in shown[:_SHOWN]
    )
    return "\n".join(lines)


SECTION = Section(title="checks", render=render)
