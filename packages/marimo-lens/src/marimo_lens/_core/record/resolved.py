"""Project one row per request and restore recorded selections in their view."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

from pydantic import ValidationError

from ..bounds import MAX_SHOWN_NOTE, parse_timestamp, utf16_prefix
from ..notebook.snapshot import RuntimeSnapshot
from ..schema.selection import SELECTION_ADAPTER, Author, Selection
from ..types import RecordedActor, RecordedEdit, RecordedRequest
from .build import OpenRequest
from .lines import OpenedLine, ResolvedLine, StandingLine
from .read import RecordRead, interrupted
from .receipts import MAX_RECEIPTS, receipt_place
from .standing import heads
from .status.rows import RecordStatus

MAX_RESOLVED = 100

MAX_RESOLVED_BYTES = 96_000

MAX_DISAGREEING = 8

_LOST = frozenset({"removed", "rewritten"})
_UNREACHED = frozenset({"detached", "shadowed", "unknown"})


def request_rows(
    status: RecordStatus,
    read: RecordRead,
    *,
    kernel: str,
    notebook: RuntimeSnapshot,
    opened: Sequence[OpenRequest],
) -> list[dict[str, Any]]:
    """Give live chats and interrupted selections room first, then replies before read requests."""

    rows: list[dict[str, Any]] = []
    left = MAX_RESOLVED_BYTES - 2

    def include(entry: dict[str, Any]) -> None:
        nonlocal left
        size = _size(entry) + 1
        if size <= left:
            rows.append(entry)
            left -= size

    seen = {request.id for request in opened}
    for request in opened:
        if request.channel == "chat":
            include(
                {
                    "state": "open",
                    "channel": "chat",
                    "id": request.id,
                    "opening": request.opening,
                    "openedAt": request.opened_at,
                    "note": utf16_prefix(request.note, MAX_SHOWN_NOTE),
                }
            )
    cells = frozenset(cell.id for cell in notebook.cells)
    held = [
        line
        for line in interrupted(read)
        if line.kernel != kernel
        and line.channel == "selection"
        and line.label
        and line.request not in seen
    ]
    seen.update(line.request for line in held)
    for line in held[-MAX_RESOLVED:]:
        if entry := _interrupted(line, cells):
            include(entry)
    by_opening = {reply.opening: reply for reply in read.resolved}
    answers = heads(read.standings)
    earlier: list[dict[str, Any]] = []
    replies = 0
    for row in reversed(status.history(None, edits=False)):
        if row["channel"] == "edit" or row["id"] in seen:
            continue
        seen.add(row["id"])
        reply = by_opening[row["opening"]]
        target = _current_target(reply, status.trace(reply))
        entry = _reply(row, reply, target, status, answers.get(row["id"], []))
        if row["state"] == "replied":
            if replies < MAX_RECEIPTS and (
                place := receipt_place(row, notebook, target)
            ):
                entry["receipt"] = place
            replies += 1
            include(entry)
        elif len(earlier) < MAX_RESOLVED:
            earlier.append(entry)
    for entry in earlier:
        include(entry)
    return sorted(rows, key=lambda entry: parse_timestamp(entry["openedAt"]))


def _reply(
    row: RecordedRequest,
    line: ResolvedLine,
    target: dict[str, Any] | None,
    status: RecordStatus,
    said: Sequence[StandingLine],
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": row["id"],
        "channel": row["channel"],
        "opening": row["opening"],
        "note": utf16_prefix(row["note"], MAX_SHOWN_NOTE),
        "openedAt": row["openedAt"],
        "resolvedAt": row["resolvedAt"],
        "state": row["state"],
    }
    for key in ("label", "summary", "readAt"):
        if row.get(key) is not None:
            entry[key] = row[key]
    if (
        target is not None
        and line.trace.anchor is not None
        and line.trace.description is not None
    ):
        entry["selection"] = {
            "target": target,
            "anchor": _dump(line.trace.anchor),
            "description": _dump(line.trace.description),
        }
    if line.trace.image is not None:
        entry["image"] = _dump(line.trace.image)
    undone = {
        item["request"]: _reference(item["request"], item["label"], item["author"])
        for item in row["undoes"]
    }
    if undone:
        entry["undid"] = list(undone.values())[:16]

    code: dict[str, Any] = {}
    gone = sum(change["status"] in _LOST for change in row["changes"])
    loss = None
    if gone:
        code["lost"] = "all" if gone == len(row["changes"]) else "partly"
        if undo := status.loss(line):
            loss = _loss(undo)
            code["lostBy"] = loss
    for kind, changes in (
        ("unknown", [c for c in row["changes"] if c["status"] == "unknown"]),
        (
            "unreached",
            [
                c
                for c in row["changes"]
                if c["status"] == "present" and c["effect"] in _UNREACHED
            ],
        ),
    ):
        if changes:
            code[kind] = {
                "count": len(changes),
                "reason": utf16_prefix(changes[0]["reason"] or "", MAX_SHOWN_NOTE),
            }
    if code:
        entry["code"] = code

    if standing := row["standing"]:
        entry["standing"] = {
            "value": standing["value"],
            "by": standing["author"]["name"],
            "at": standing["setAt"],
        }
    if len(said) > 1:
        entry["question"] = {
            "about": "disagreement",
            "said": [
                {"standing": head.standing, "by": head.author.name, "at": head.at}
                for head in said[-MAX_DISAGREEING:]
            ],
        }
    elif proposal := row["proposal"]:
        entry["question"] = {
            "about": "answer",
            "standing": proposal["value"],
            "quote": utf16_prefix(proposal["quote"], MAX_SHOWN_NOTE),
            "by": proposal["by"]["name"],
            "at": proposal["proposedAt"],
        }
    elif gone and (
        not said or (loss and parse_timestamp(loss["at"]) > parse_timestamp(said[0].at))
    ):
        entry["question"] = {"about": "undone"}
    return entry


def _reference(
    request: str, label: str | None, author: RecordedActor | None
) -> dict[str, str]:
    result = {"request": request}
    if label is not None:
        result["label"] = label
    if author is not None:
        result["author"] = author["name"]
    return result


class AskingDocument(TypedDict):
    """A browser document, with the keys of the view and source it shows.

    `viewKey` and `sourceKey` are absent when the host names no view or
    source, as in marimo's own editor. `hostPage` is True in a page outside
    marimo and absent in marimo's own.
    """

    documentId: str
    documentPath: str
    viewKey: NotRequired[str]
    sourceKey: NotRequired[str]
    hostPage: NotRequired[Literal[True]]


def document_shows(document: AskingDocument, target: Mapping[str, Any]) -> bool:
    """Whether `document` shows the view and source `target` was made in.

    Open selections, marks, receipts, and reopened requests all follow this
    rule, and the browser applies the same one in
    `notebook/document-identity.ts`. A document's ID ends when its page
    reloads, so the ID alone never decides:

    - Both name the same `viewKey` and the same `sourceKey`, or neither
      names one. A target without a document, as an agent's mark for every
      view, needs only the keys it names.
    - Without a `viewKey`, the page path stands in for the view where a
      page can tell two views apart. A DOM target needs the same path, since
      its selector describes that page's markup. So does a target that names
      a `sourceKey`, since a host can render one source on many pages,
      except in the page load that made it.
    """

    keys = [(target.get(key), document.get(key)) for key in ("viewKey", "sourceKey")]
    if "documentId" not in target:
        return all(named is None or named == shown for named, shown in keys)
    if any(named != shown for named, shown in keys):
        return False
    bound_to_page = "viewKey" not in target and (
        target["kind"] == "dom"
        or ("sourceKey" in target and target["documentId"] != document["documentId"])
    )
    return not bound_to_page or target["documentPath"] == document["documentPath"]


def target_in_document(
    target: Mapping[str, Any], document: AskingDocument
) -> dict[str, Any]:
    """Return `target` owned by `document`, which must show its view and source.

    Raises:
        ValueError: `document` shows another view, source, or page.
    """

    if not document_shows(document, target):
        raise ValueError("The selection belongs to another view, source, or page.")
    # Every key the target names is the document's, so the document's fields
    # replace them, and a document of marimo's own leaves `hostPage` out.
    kept = {key: value for key, value in target.items() if key != "hostPage"}
    return {**kept, **document}


def reopened_selection(
    line: ResolvedLine,
    trace: Mapping[str, str | None],
    *,
    opened_at: str,
    author: Author,
    document: AskingDocument,
) -> Selection:
    """Return the selection a resolved request reopens in the asking document.

    The recorded target moves to the document that asked, when that
    `document_shows` it. Cell IDs follow each cell to the notebook
    now, since marimo renumbers cells when a kernel restarts.

    Raises:
        ValueError: The line holds no selection, one of its cells is gone,
            `document` shows another view, source, or page, or the recorded
            selection no longer validates.
    """

    if line.channel != "selection" or line.trace.target is None or line.label is None:
        raise ValueError("Only a recorded selection can reopen.")
    target = _current_target(line, trace)
    if target is None:
        raise ValueError("One of the selection's cells is gone.")
    previous: dict[str, Any] = {"opening": line.opening}
    if line.summary is not None:
        previous["summary"] = line.summary
    return _selection(
        {
            "id": line.request,
            "label": line.label,
            "note": line.note,
            "target": target_in_document(target, document),
            "createdAt": opened_at,
            "anchor": _dump(line.trace.anchor),
            "description": _dump(line.trace.description),
            "previousResolution": previous,
        }
        | ({} if line.trace.output is None else {"output": line.trace.output})
        | ({} if line.trace.part is None else {"part": line.trace.part}),
        author,
    )


def resumed_selection(
    line: OpenedLine,
    cells: Collection[str],
    *,
    opened_at: str,
    author: Author,
    document: AskingDocument,
) -> Selection:
    """Return the selection an interrupted request reopens in the asking document.

    Raises:
        ValueError: The line holds no selection, one of its cells is not in
            `cells`, `document` shows another view, source, or page, or
            the recorded selection no longer validates.
    """

    entry = _interrupted(line, cells)
    if entry is None:
        raise ValueError("One of the selection's cells is gone.")
    found = entry["selection"]
    return _selection(
        {
            "id": line.request,
            "label": line.label,
            "note": line.note,
            "target": target_in_document(found["target"], document),
            "createdAt": opened_at,
            "anchor": found["anchor"],
            "description": found["description"],
        }
        | ({} if line.output is None else {"output": line.output})
        | ({} if line.part is None else {"part": line.part}),
        author,
    )


def _interrupted(line: OpenedLine, cells: Collection[str]) -> dict[str, Any] | None:
    """The sheet entry of an interrupted selection, or None when it cannot reopen."""

    if (
        line.target is None
        or line.anchor is None
        or line.description is None
        or not all(cell_id in cells for cell_id in line.target.cell_ids)
    ):
        return None
    entry: dict[str, Any] = {
        "id": line.request,
        "channel": "selection",
        "state": "open",
        "opening": line.opening,
        "interrupted": True,
        "label": line.label,
        "note": utf16_prefix(line.note, MAX_SHOWN_NOTE),
        "openedAt": line.opened_at,
        "selection": {
            "target": _dump(line.target),
            "anchor": _dump(line.anchor),
            "description": _dump(line.description),
        },
    }
    if line.author is not None:
        entry["author"] = line.author.name
    return entry


def _selection(fields: Mapping[str, Any], author: Author) -> Selection:
    try:
        return SELECTION_ADAPTER.validate_python(
            {
                **fields,
                "snapshot": {"status": "pending"},
                "author": author.model_dump(by_alias=True),
            }
        )
    except ValidationError as error:
        raise ValueError(
            "This recorded selection can no longer be reopened."
        ) from error


def _current_target(
    line: ResolvedLine, trace: Mapping[str, str | None]
) -> dict[str, Any] | None:
    """Return the recorded target with each cell followed to the notebook now.

    marimo renumbers cells when a kernel loads a notebook, so the recorded
    cell IDs and source cell IDs may name other cells. None means a cell is
    gone.
    """

    if line.trace.target is None:
        return None
    target = _dump(line.trace.target)
    sources = target.get("sources", [])
    current: dict[str, str] = {}
    for cell_id in (*target["cellIds"], *(source["cellId"] for source in sources)):
        followed = trace.get(cell_id, cell_id)
        if followed is None:
            return None
        current[cell_id] = followed
    target["cellIds"] = sorted({current[cell_id] for cell_id in target["cellIds"]})
    for source in sources:
        source["cellId"] = current[source["cellId"]]
    return target


def _dump(model: Any) -> Any:
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


def _size(state: object) -> int:
    return len(
        json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )


def _loss(undo: RecordedRequest | RecordedEdit) -> dict[str, str]:
    if undo["channel"] == "edit":
        return {"at": undo["at"], "kind": "file" if undo["actor"] else "edit"}
    return {
        "kind": "request",
        "at": undo["resolvedAt"],
        **_reference(undo["id"], undo["label"], undo["author"]),
    }
