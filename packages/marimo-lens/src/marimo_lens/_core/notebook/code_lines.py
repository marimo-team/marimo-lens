"""Follow the selected lines of a code target through the cell's current code."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def follow_lines(code: str, lines: Mapping[str, Any]) -> tuple[int, int] | None:
    """Return where the selected `lines` are in `code` now, 1-based and inclusive.

    The recorded text, line for line, wins first: of its occurrences, the one
    nearest the recorded start. Otherwise the recorded range holds while the
    code still has those lines and one of them, not blank, still reads as
    recorded, as after an edit inside the range. Otherwise the lines are gone
    and None says the target is unavailable.

    The browser follows code targets by the same rule in the protocol
    package's `followLines`.
    """

    current = code.split("\n")
    selected = str(lines["text"]).split("\n")
    start, end = int(lines["start"]), int(lines["end"])
    found: int | None = None
    for at in range(1, len(current) - len(selected) + 2):
        if current[at - 1 : at - 1 + len(selected)] != selected:
            continue
        if found is None or abs(at - start) < abs(found - start):
            found = at
    if found is not None:
        return (found, found + len(selected) - 1)
    held = end <= len(current) and any(
        line.strip() and current[start - 1 + offset] == line
        for offset, line in enumerate(selected)
    )
    return (start, end) if held else None
