"""The related requests a requests sheet shows for one open selection, projected from its cut.

The browser asks for them with `related.get` and receives them in the
response alone, so no trait carries them. A related request is an earlier
resolved request on the same part of the selection's output, or one on the
selection's producing cell that names no part to compare. Each keeps its
label, its bounded note, who asked, and when it resolved.
"""

from __future__ import annotations

from typing import Any

from ..._core.bounds import MAX_CELL_NAME, MAX_SHOWN_NOTE, utf16_prefix, utf16_text
from ..._core.types import Cut, CutEarlierRequest

MAX_RELATED = 16


def related_payload(selection_id: str, cut: Cut) -> dict[str, Any]:
    """Return the related requests of `selection_id` from its cut, bounded for the wire.

    `requests` holds the earlier requests whose relation is `same-part` or
    `same-producer`, newest first. `history` is how much of the record Lens
    read: `complete`, `partial` when older lines lie beyond one read, or
    `unreadable`. `omitted` counts the related requests past the bound.
    """

    latest: dict[str, CutEarlierRequest] = {}
    for row in reversed(cut["earlier"]):
        if row["relation"] in ("same-part", "same-producer"):
            latest.setdefault(row["id"], row)
    related = list(latest.values())
    return {
        "selectionId": selection_id,
        "history": cut["coverage"],
        "requests": [_request(row) for row in related[:MAX_RELATED]],
        "omitted": max(0, len(related) - MAX_RELATED),
    }


def _request(row: CutEarlierRequest) -> dict[str, Any]:
    author = row["author"]
    return {
        "id": row["id"],
        "label": row["label"],
        "note": utf16_prefix(row["note"], MAX_SHOWN_NOTE),
        "asker": None if author is None else utf16_text(author["name"], MAX_CELL_NAME),
        "resolvedAt": row["resolvedAt"],
    }
