"""Build record lines and collect the code each one needs."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..bounds import utf16_text
from ..notebook.document import CellChange, Document, document_changes, with_code
from ..notebook.statements import code_facts
from .lines import (
    CLOSED_SCHEMA,
    EDIT_SCHEMA,
    MAX_CHANGED_CELLS,
    MAX_DEFINED_NAMES,
    MAX_TRACE_CELLS,
    MAX_UNDONE,
    OPENED_SCHEMA,
    RESOLVED_SCHEMA,
    Channel,
    ClosedLine,
    EditLine,
    OpenedLine,
    RecordActor,
    RecordCell,
    RecordChange,
    RecordImage,
    ResolvedLine,
    Undone,
    Written,
    code_address,
    event_id,
)

if TYPE_CHECKING:
    from ..ports import Ids
    from ..request import Request

MAX_CODE_TEXT = 256 * 1024


@dataclass(frozen=True, slots=True)
class OpenRequest:
    """Kernel-side facts about one open request.

    `baseline` is the host document when the request opened or reopened, or
    None when Lens could not follow the notebook then, for `unfollowed`.
    `concurrent` names every other request the record keeps that was open
    at the same time, in either channel. Only selection requests have an `owner` Lens. `author` made
    the request: the person who made a selection or who asked in chat, the
    analyst unless the agent that opened it named someone. `opening` names
    this opening, which its record lines name: a reopened request has a new
    one. `recorded` is the newest line that keeps this opening, or None for a
    selection whose note the person has not saved, which the record does not
    keep.

    `briefed`, `traced`, `excluded`, and `covered` say what happened while this
    opening was open, and end with it. `briefed` is the request as an agent
    last read its brief, without its image, or None when none did. `traced`
    holds the cells that brief traced: the request's own, those upstream, and
    those that change their objects. It is None when any cell may be the
    request's, as for one that names no cell. `excluded` maps cells to the
    code that changes serving other work left in them, and `covered` to the
    code that resolutions beside this request recorded.
    """

    id: str
    channel: Channel
    opened_at: str
    baseline: Document | None
    opening: str
    unfollowed: str | None = None
    concurrent: frozenset[str] = frozenset()
    owner: str | None = None
    note: str = ""
    cell_ids: tuple[str, ...] = ()
    author: RecordActor | None = None
    recorded: OpenedLine | None = None
    briefed: Request | None = None
    traced: frozenset[str] | None = None
    excluded: Mapping[str, str | None] = field(default_factory=dict)
    covered: Mapping[str, str | None] = field(default_factory=dict)

    @property
    def start(self) -> Document | None:
        """The document this request's resolution compares with, or None without a baseline."""

        if self.baseline is None:
            return None
        return with_code(self.baseline, self.excluded)

    @property
    def unresolved_start(self) -> Document | None:
        """The document that this request's changes no resolution recorded start from."""

        if self.baseline is None:
            return None
        return with_code(self.baseline, {**self.excluded, **self.covered})


@dataclass(frozen=True, slots=True)
class _Parts:
    """What a resolution line and an edit line share: changes, codes, and coverage."""

    changes: list[RecordChange]
    codes: dict[str, str]
    gaps: list[str]
    repeated: list[str]
    alike: list[str]


def _parts(
    changes: Sequence[CellChange],
    before: Document | None,
    *,
    traced: Sequence[tuple[str, str | None, str | None]] = (),
    shape: Callable[[str], object],
) -> tuple[_Parts, list[RecordCell]]:
    """Address every code text the line refers to, keeping the changed ones that fit its bounds.

    `traced` holds each traced cell's ID, name, and code now. A cell the
    request only pointed at keeps its address, which finds the cell again,
    and no text. `before` is
    the document the changes start from, whose cells tell which starting codes
    name no one cell. `shape` returns a code's statements without their
    formatting.
    """

    gaps: list[str] = []
    if len(changes) > MAX_CHANGED_CELLS:
        gaps.append(f"{len(changes)} cells changed; the line keeps {MAX_CHANGED_CELLS}")
        changes = changes[:MAX_CHANGED_CELLS]
    codes: dict[str, str] = {}
    oversized = False

    def keep(code: str | None) -> str | None:
        nonlocal oversized
        if code is None:
            return None
        address = code_address(code)
        if len(code) > MAX_CODE_TEXT:
            oversized = True
        else:
            codes[address] = code
        return address

    recorded = [
        RecordChange(
            cell_id=change.cell_id,
            name=_name(change.name),
            before=keep(change.before),
            after=keep(change.after),
        )
        for change in changes
    ]
    cells = [
        RecordCell(
            cell_id=cell_id,
            name=_name(name),
            code=None if code is None else code_address(code),
            defines=() if code is None else _defined(code),
        )
        for cell_id, name, code in traced[:MAX_TRACE_CELLS]
    ]
    if oversized:
        gaps.append(f"code longer than {MAX_CODE_TEXT:,} characters was left out")
    starting = [
        cell.code
        for cell in (before.cells.values() if before is not None else ())
        if cell.code is not None
    ]
    held = Counter(code_address(code) for code in starting)
    shapes = Counter(shape(code) for code in starting)
    repeated = sorted(
        {
            change.before
            for change in recorded
            if change.before and held[change.before] > 1
        }
    )
    alike = sorted(
        {
            address
            for change, kept in zip(changes, recorded)
            if (address := kept.before) is not None
            and change.before is not None
            and shapes[shape(change.before)] > 1
        }
    )
    return _Parts(recorded, codes, gaps, repeated, alike), cells


def _baseline(parts: _Parts, gaps: list[str]) -> dict[str, object]:
    reason = utf16_text("; ".join(dict.fromkeys(gaps)), 500) or None
    return {
        "status": "incomplete" if reason else "complete",
        "reason": reason,
        "repeated": parts.repeated,
        "alike": parts.alike,
    }


def build_opened(
    request: OpenRequest,
    *,
    kernel: str,
    at: str,
    ids: Ids,
    selection: Mapping[str, Any] | None = None,
) -> OpenedLine:
    """Return the line that keeps `request` as it is at `at`.

    `selection` is a selection request's browser-shaped payload.
    """

    payload = selection
    return OpenedLine.model_validate(
        {
            "schema": OPENED_SCHEMA,
            "id": event_id(ids),
            "request": request.id,
            "opening": request.opening,
            "channel": request.channel,
            "label": payload["label"] if payload is not None else None,
            "author": request.author,
            "kernel": kernel,
            "openedAt": request.opened_at,
            "at": at,
            "note": payload["note"] if payload is not None else request.note,
            "cells": tuple(payload["target"]["cellIds"])[:MAX_TRACE_CELLS]
            if payload is not None
            else request.cell_ids,
            "target": payload and payload["target"],
            "anchor": payload and payload["anchor"],
            "output": payload and payload.get("output"),
            "part": payload and payload.get("part"),
            "description": payload and payload["description"],
        },
        strict=False,
    )


def build_closed(request: OpenRequest, *, kernel: str, at: str, ids: Ids) -> ClosedLine:
    """Return the line that keeps `request` closing without a resolution."""

    return ClosedLine.model_validate(
        {
            "schema": CLOSED_SCHEMA,
            "id": event_id(ids),
            "request": request.id,
            "opening": request.opening,
            "kernel": kernel,
            "at": at,
        }
    )


def build_resolved(
    request: OpenRequest,
    document: Document | None,
    *,
    unfollowed: str | None,
    selection: Mapping[str, Any] | None = None,
    image: object | None = None,
    kernel: str,
    resolved_at: str,
    resolved_by: RecordActor | None,
    revision: int,
    summary: str | None,
    undoes: Sequence[Undone] = (),
    shape: Callable[[str], object],
    ids: Ids,
) -> Written:
    """Return the record line for one resolved request, with the code it names.

    `selection` is a selection request's browser-shaped payload, and
    `image` the selection image the record keeps, or None. Its changes are
    every cell whose code differs between the document when the request
    opened and the document now. When Lens could not follow the notebook at
    either end, the line records no changes and says why in its baseline.
    """

    payload = selection
    trace_ids = (
        tuple(payload["target"]["cellIds"]) if payload is not None else request.cell_ids
    )
    before = request.baseline
    current = document.cells if document is not None else {}
    changes = document_changes(before, document) if before and document else ()
    traced = (
        [
            (cell_id, cell.name, cell.code)
            for cell_id in trace_ids
            if (cell := current.get(cell_id)) is not None
        ]
        if document is not None
        else [(cell_id, None, None) for cell_id in trace_ids]
    )
    parts, cells = _parts(changes, before, traced=traced, shape=shape)
    reason = (
        request.unfollowed
        if before is None
        else unfollowed
        if document is None
        else None
    )
    coverage = (
        [f"Lens could not follow the notebook's changes: {reason}"] if reason else []
    )
    line = ResolvedLine.model_validate(
        {
            "schema": RESOLVED_SCHEMA,
            "id": event_id(ids),
            "request": request.id,
            "opening": request.opening,
            "channel": request.channel,
            "label": payload["label"] if payload is not None else None,
            "kernel": kernel,
            "author": request.author,
            "resolvedBy": resolved_by,
            "openedAt": request.opened_at,
            "at": resolved_at,
            "revision": revision,
            "note": payload["note"] if payload is not None else request.note,
            "summary": summary,
            "trace": {
                "cells": cells,
                "target": payload and payload["target"],
                "anchor": payload and payload["anchor"],
                "output": payload and payload.get("output"),
                "part": payload and payload.get("part"),
                "description": payload and payload["description"],
                "image": None
                if image is None
                else RecordImage.model_validate(image, from_attributes=True),
            },
            "changes": parts.changes,
            "concurrent": sorted(request.concurrent)[:256],
            "baseline": _baseline(parts, [*coverage, *parts.gaps]),
            "undoes": tuple(undoes)[:MAX_UNDONE],
        },
        strict=False,
    )
    return Written((line,), parts.codes)


def build_edit(
    changes: Sequence[CellChange],
    before: Document,
    *,
    event: str,
    kernel: str,
    started_at: str,
    at: str,
    serving: Sequence[str] = (),
    actor: RecordActor | None = None,
    run: str | None = None,
    shape: Callable[[str], object],
) -> Written:
    """Return the record line for code changes no resolution covers, with the code it names.

    `before` is the document the changes start from. `serving` names the
    requests the changes count for, when a gap or closure separated them
    from a resolution. It is empty for unrequested changes.
    """

    parts, _cells = _parts(changes, before, shape=shape)
    line = EditLine.model_validate(
        {
            "schema": EDIT_SCHEMA,
            "id": event,
            "kernel": kernel,
            "startedAt": started_at,
            "at": at,
            "serving": sorted(serving)[:256],
            "changes": parts.changes,
            "baseline": _baseline(parts, parts.gaps),
            "actor": actor,
            "run": run,
        },
        strict=False,
    )
    return Written((line,), parts.codes)


def _name(name: str | None) -> str | None:
    return None if name is None else name[:256]


def _defined(code: str) -> tuple[str, ...]:
    """The names `code` defines, as many as a line holds."""

    names = frozenset[str]().union(*code_facts(code).defines.values())
    return tuple(name[:256] for name in sorted(names)[:MAX_DEFINED_NAMES])
