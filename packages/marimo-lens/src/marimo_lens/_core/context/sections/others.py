"""The other open requests."""

from __future__ import annotations

from .view import ROWS, SHORT_NOTE, Section, View, quote


def render(view: View) -> str:
    others = view.cut["others"]
    if not others:
        return ""
    lines = ["Other open requests:"]
    for other in others[:ROWS]:
        note = f" {quote(other['note'], SHORT_NOTE)}" if other["note"] else ""
        lines.append(f"- {other['label'] or other['id']} ({other['channel']}){note}")
    if len(others) > ROWS:
        lines.append(f"- {len(others) - ROWS} more in {view.calls.requests}")
    return "\n".join(lines)


SECTION = Section(title="other open requests", render=render)
