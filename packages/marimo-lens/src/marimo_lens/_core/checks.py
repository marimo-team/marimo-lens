"""Check open selections and the notebook's record against the notebook now.

marimo already reports cells that define the same name. These rules test what
only Lens knows: whether a selected output still reflects its code (`LV`),
whether a target's published sources name real definitions (`LT`), and
whether the record still lines up with the notebook's cells (`LR`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Literal

from .notebook.document import Document
from .notebook.snapshot import RuntimeCell, RuntimeSnapshot, cell_label, cell_state
from .record.lines import ResolvedLine
from .record.read import RecordRead
from .record.rule import (
    Asking,
    Reversal,
    asked,
    protects,
    settle,
    unasked_message,
)
from .record.standing import disagreements
from .record.status.chain import UNRECORDED, row_id
from .record.status.rows import RecordStatus
from .record.status.wording import UNRECORDED_EDIT, edit_title
from .types import Diagnostic, RecordedChange, RecordedRequest

_LEADING_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LOST = {"removed": "removed", "rewritten": "rewrote"}


def check_selections(
    selections: Sequence[Mapping[str, Any]],
    baselines: Mapping[str, Document | None],
    snapshot: RuntimeSnapshot,
) -> list[Diagnostic]:
    """Run the `LV` and `LT` rules on open selections."""

    cells = snapshot.notebook_cells()
    diagnostics: list[Diagnostic] = []
    for selection in selections:
        label = str(selection["label"])
        selection_id = str(selection["id"])
        baseline = baselines.get(selection_id)
        for cell_id in selection["target"]["cellIds"]:
            cell = cells.get(cell_id)
            if cell is None:
                continue
            where = _cell(cell)
            state = cell_state(cell)
            if state == "stale":
                diagnostics.append(
                    _diagnostic(
                        "LV001",
                        "stale-output",
                        "warning",
                        f"{label} shows the output of {where}, which is stale: "
                        "its code or inputs changed since it last ran.",
                        cell_id,
                        selection_id,
                    )
                )
            elif state == "failed":
                diagnostics.append(
                    _diagnostic(
                        "LV002",
                        "failed-output",
                        "warning",
                        f"{label} shows the output of {where}, whose last run failed.",
                        cell_id,
                        selection_id,
                    )
                )
            earlier = baseline.cells.get(cell_id) if baseline else None
            if (
                earlier is not None
                and earlier.code is not None
                and earlier.code != cell.code
            ):
                diagnostics.append(
                    _diagnostic(
                        "LV003",
                        "changed-since-selected",
                        "info",
                        f"{label} was selected before {where} changed, so its "
                        "note and image describe the earlier output.",
                        cell_id,
                        selection_id,
                    )
                )
        for source in selection["target"].get("sources", ()):
            diagnostics.extend(
                _check_source(source, label, selection_id, cells, snapshot)
            )
    return diagnostics


def check_marks(marks: Sequence[Mapping[str, Any]]) -> list[Diagnostic]:
    """Run the `LV004` rule on the marks agents left."""

    return [
        _diagnostic(
            "LV004",
            "mark-not-shown",
            "warning",
            f"{mark['label']} by {mark['author']['name']} cannot show: "
            f"{mark['snapshot'].get('error') or 'the browser could not place it.'}",
            mark["target"]["cellIds"][0],
            str(mark["id"]),
        )
        for mark in marks
        if mark["snapshot"]["status"] == "failed"
    ]


def check_record(
    read: RecordRead,
    status: RecordStatus,
    *,
    has_image: Callable[[str], bool],
    asking: Sequence[Asking] = (),
) -> list[Diagnostic]:
    """Run the `LR` rules on the record, and the rule for acting for each of `asking`."""

    diagnostics: list[Diagnostic] = []
    if read.error is not None:
        diagnostics.append(
            _diagnostic(
                "LR005",
                "unreadable-record",
                "warning",
                f"{read.error}, so its requests went unchecked.",
                None,
                None,
            )
        )
    if read.truncated:
        diagnostics.append(
            _diagnostic(
                "LR006",
                "partial-record",
                "info",
                "The record is larger than Lens reads at once, so its oldest "
                "requests went unchecked.",
                None,
                None,
            )
        )
    if read.skipped:
        lines = "line" if read.skipped == 1 else "lines"
        diagnostics.append(
            _diagnostic(
                "LR001",
                "unreadable-record-line",
                "warning",
                f"The record holds {read.skipped} {lines} Lens cannot read: a "
                "fragment of an interrupted write, an edit by hand, or a schema it does not read.",
                None,
                None,
            )
        )
    requests = status.requests()
    titles = {line.request: line.label or line.request for line, _row in requests}
    titles.update(
        {row_id(edit): edit_title(edit.at, edit.serving) for edit in status.edits()}
    )
    for line, row in requests:
        title = line.label or line.request
        for change, recorded in zip(line.changes, row["changes"], strict=True):
            # A change whose cell is gone is LR003's.
            cell_id = recorded["cellId"]
            if recorded["status"] in _LOST and cell_id is not None:
                cell = cell_label(cell_id, status.cells.get(cell_id), recorded["name"])
                diagnostics.append(
                    _lost_change(title, line.request, cell, recorded, titles)
                )
            hashes = (change.before, change.after)
            if any(value is not None and read.code(value) is None for value in hashes):
                diagnostics.append(
                    _diagnostic(
                        "LR002",
                        "missing-code",
                        "info",
                        f"The record kept no code for a change {title} made, so "
                        "whether it is still present in the code is unknown.",
                        recorded["cellId"],
                        line.request,
                    )
                )
            elif (
                change.after is not None
                and recorded["cellId"] is None
                and recorded["status"] != "unknown"
            ):
                diagnostics.append(
                    _lost(title, line.request, change.cell_id, "changed")
                )
        recorded = line.trace.image
        if recorded is not None and not has_image(recorded.sha256):
            diagnostics.append(
                _diagnostic(
                    "LR004",
                    "missing-image",
                    "info",
                    f"The record no longer holds the image {title} showed "
                    f"(images/{recorded.sha256}.png).",
                    None,
                    line.request,
                )
            )
        for cell_id in status.gone(line):
            if not _deleted(line, cell_id):
                diagnostics.append(_lost(title, line.request, cell_id, "pointed at"))
    rows = [row for _line, row in requests]
    diagnostics.extend(
        _unasked(reversal, status)
        for reversal in settle(rows, status.cells, asking).unasked
    )
    diagnostics.extend(
        diagnostic for each in asking for diagnostic in _edited(rows, status, each)
    )
    for request_id, heads in disagreements(read).items():
        said = " ".join(
            f"{head.author.name} said {head.standing or 'unset'}." for head in heads
        )
        diagnostics.append(
            _diagnostic(
                "LR009",
                "conflicting-standing",
                "warning",
                f"{titles.get(request_id, request_id)} has standings that were "
                f"recorded apart, as on two branches. {said} Ask the analyst "
                "which holds, and propose it.",
                None,
                request_id,
            )
        )
    return diagnostics


def _unasked(reversal: Reversal, status: RecordStatus) -> Diagnostic:
    """An open request's edits removed or rewrote a change the rule for acting protects."""

    asking, change = reversal.asking, reversal.change
    return _diagnostic(
        "LR008",
        "unasked-reversal",
        "warning",
        unasked_message(reversal, status.cells),
        change["cellId"],
        asking.id,
    )


def _edited(
    rows: Sequence[RecordedRequest], status: RecordStatus, asking: Asking
) -> Iterable[Diagnostic]:
    """An open request's edits changed a protected statement, which may still hold.

    The rule for acting never stops on what Lens cannot tell, so this is where
    an agent learns that the reading is its own to make.
    """

    baseline = asking.baseline or {}
    for row in rows:
        if not protects(row, asking):
            continue
        title = row["label"] or row["id"]
        author = row["author"]["name"] if row["author"] else "someone else"
        for change in row["changes"]:
            cell_id = change["cellId"]
            cell = None if cell_id is None else status.cells.get(cell_id)
            if (
                change["status"] != "unknown"
                or change["changedBy"] != UNRECORDED
                or cell is None
                or baseline.get(cell.id) in (None, cell.code)
            ):
                continue
            yield _diagnostic(
                "LR010",
                "edited-change",
                "warning",
                f"Edits made while {asking.title} is open changed what {title} "
                f"added to {cell_label(cell.id, cell, change['name'])}. "
                f"{change['reason']} Lens cannot tell whether it still does what "
                f"{author} asked for. Read both. If it does, resolve and name "
                f"{title} in your summary. If not, restore it or ask "
                f"{asked(asking)}.",
                cell.id,
                asking.id,
            )


def _lost_change(
    title: str,
    request_id: str,
    cell: str,
    change: RecordedChange,
    titles: Mapping[str, str],
) -> Diagnostic:
    """A recorded change whose code `cell` no longer shows."""

    by = change["changedBy"]
    if by == UNRECORDED:
        since = f" since {UNRECORDED_EDIT}"
    elif by is not None:
        since = f" since {titles.get(by, by)}"
    else:
        since = ""
    return _diagnostic(
        "LR007",
        "lost-change",
        "info",
        f"The change {title} made to {cell} was {change['status']}{since}. "
        "lens.history() shows where each of its statements is now.",
        change["cellId"],
        request_id,
    )


def _check_source(
    source: Mapping[str, Any],
    label: str,
    selection_id: str,
    cells: Mapping[str, RuntimeCell],
    snapshot: RuntimeSnapshot,
) -> Iterable[Diagnostic]:
    cell_id = str(source["cellId"])
    cell = cells.get(cell_id)
    if cell is None:
        if snapshot.complete and not snapshot.omitted_cell_count:
            yield _diagnostic(
                "LT001",
                "missing-source-cell",
                "warning",
                f"{label} names source cell `{cell_id}`, which is not in the notebook.",
                None,
                selection_id,
            )
        return
    selector = source.get("selector")
    match = _LEADING_NAME.match(selector or "")
    if (
        cell.names_known
        and cell.language == "python"
        and match
        and match.group() not in cell.defs
    ):
        yield _diagnostic(
            "LT002",
            "undefined-source",
            "warning",
            f"{label} names the value {selector!r} in {_cell(cell)}, which "
            f"defines no {match.group()}.",
            cell_id,
            selection_id,
        )


def _deleted(line: ResolvedLine, cell_id: str) -> bool:
    return any(
        change.cell_id == cell_id and change.after is None for change in line.changes
    )


def _lost(title: str, request_id: str, cell_id: str, verb: str) -> Diagnostic:
    return _diagnostic(
        "LR003",
        "lost-cell",
        "info",
        f"{title} {verb} cell `{cell_id}`, which is no longer in the notebook.",
        None,
        request_id,
    )


def _cell(cell: RuntimeCell) -> str:
    return f"cell `{cell.id}`" + (f" ({cell.name})" if cell.name else "")


def _diagnostic(
    code: str,
    name: str,
    severity: Literal["warning", "info"],
    message: str,
    cell_id: str | None,
    request_id: str | None,
) -> Diagnostic:
    return Diagnostic(
        code=code,
        name=name,
        severity=severity,
        message=message,
        cellId=cell_id,
        requestId=request_id,
    )
