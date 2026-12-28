"""The calls a brief names for its reader to fetch more."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace

from ..types import CutReader


@dataclass(frozen=True, slots=True)
class BriefCalls:
    """The calls that fetch more, as the brief's reader makes them.

    Each callable takes the request's label, or its ID when it has none.
    `history` lists every recorded request and `request_history` those on
    the request's cells and upstream. `image` names where a selection's PNG
    is. `dataflow` lists every cell upstream of the request's cells and the
    cells they feed. `text` fetches the code of the request's cells, or is
    None for a reader whose notebook tools read code. `mounted` adds the
    calls on a live Lens: open a request, check, reveal, and resolve.
    `marks` lists every mark, agents' included.
    """

    history: str
    request_history: Callable[[str], str]
    requests: str
    marks: str
    image: Callable[[str], str]
    dataflow: Callable[[str], str]
    text: str | None
    mounted: bool


def request_name(key: str) -> str:
    """A request's label or ID as a call that takes a request names it."""

    return json.dumps(key, ensure_ascii=False)


def lens_request(key: str) -> str:
    """The expression that reads an open request on a live Lens."""

    return f"lens.requests[{request_name(key)}]"


LIVE_READER = CutReader(kind="lens", image=None)
FILE_READER = CutReader(kind="file", image=None)

_LIVE = BriefCalls(
    history="lens.history()",
    request_history=lambda key: f"lens.history({lens_request(key)})",
    requests="lens.requests",
    marks="lens.marks",
    image=lambda key: f"{lens_request(key)}.mark.image",
    dataflow=lambda key: f"lens.dataflow({request_name(key)})",
    text=None,
    mounted=True,
)
# A notebook-file Lens reads but neither checks edits nor resolves.
_FILE = replace(_LIVE, text="lens.text()", mounted=False)


def reader_calls(reader: CutReader) -> BriefCalls:
    """The calls a brief names for `reader`."""

    if reader["kind"] == "lens":
        return _LIVE
    if reader["kind"] == "file":
        return _FILE
    image = reader["image"]
    return BriefCalls(
        history="`--format history` output",
        request_history=lambda _key: "`--format history` output",
        requests="`--format json` output",
        marks="`--format json` output",
        # The brief names an image only when --image gave one.
        image=lambda _key: f"`{image}`",
        dataflow=lambda _key: "`--format dataflow` output",
        text="`--format text` output",
        mounted=False,
    )
