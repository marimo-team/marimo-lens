"""How the brief and the checks name an edit."""

from __future__ import annotations

from collections.abc import Sequence

from ...types import RecordedChange

# The author of an `UNRECORDED` reversion.
UNRECORDED_EDIT = "an edit the record does not hold, such as one for an open request"


def edit_title(at: str, serving: Sequence[str]) -> str:
    """Name an edit by its time, with no author."""

    when = at[:16].replace("T", " ")
    if serving:
        return f"an edit at {when} while {', '.join(serving)} stayed unresolved"
    return f"an unrequested edit at {when}"


def shown_reach(change: RecordedChange) -> str | None:
    """A missing cell or an uncertain effect cannot establish that a change is unrelated."""

    if change["reach"] == "upstream":
        return "upstream"
    if (
        change["reach"] == "unrelated"
        and change["cellId"]
        and change["effect"] != "unknown"
    ):
        return "unrelated"
    return None
