"""Render the open selections with the code and control values behind them, for a reader with no notebook tools."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any, TypeVar

from ..bounds import safe_text
from ..notebook.code_lines import follow_lines
from ..notebook.controls import (
    MAX_CONTROLS,
    RuntimeControl,
    SerializedControls,
    serialize_controls,
)
from ..notebook.provenance import (
    MAX_TEXT_SOURCE_CHARACTERS,
    Provenance,
    ProvenanceCell,
    rank_relevant_controls,
    resolve_provenance,
)
from ..notebook.snapshot import RuntimeSnapshot, notebook_name
from ..record.parts import authored_selector
from .build import target_cell_ids
from .policy import TEXT_CHARACTERS
from .sections.view import as_json, span

# These and the blank lines between the sections stay within TEXT_CHARACTERS.
_INTRO = 1_900
_SELECTIONS = 27_900
_CONTROLS = 7_900
_CELLS = 23_900
_LIMITS = 1_900

_Item = TypeVar("_Item")
# A part renders within the characters it is given.
_Part = Callable[[int], str]


def standalone_text(
    snapshot: RuntimeSnapshot,
    selections: Sequence[Mapping[str, Any]],
    current_selection_id: str | None,
) -> str:
    """Render `selections` with their cells' code, the cells upstream, and the controls they read."""

    if not selections:
        return "No Lens selections were collected."
    producers = target_cell_ids(selections, current_selection_id)
    provenance = resolve_provenance(snapshot, producers)
    relevant = rank_relevant_controls(snapshot, provenance, producers)
    controls = serialize_controls(relevant[:MAX_CONTROLS])
    sections = (
        _intro(snapshot),
        _section(
            "## Selections",
            selections,
            budget=_SELECTIONS,
            render=lambda selection, room: _selection(
                selection, snapshot, selection["id"] == current_selection_id, room
            ),
            notice="Context note: Some selection notes, target details, producer "
            "lists, or DOM hints were truncated by the total text budget.",
        ),
        _section(
            "## Current controls",
            controls.controls,
            budget=_CONTROLS,
            render=_control,
            notice="Context note: Some control metadata or values were truncated "
            "by the total text budget.",
        ),
        _section(
            "## Relevant cells\n"
            "Cells are in topological order. Upstream IDs name direct DAG parents.",
            provenance.cells,
            budget=_CELLS,
            render=_cell,
            notice="Context note: Some cell metadata or source was truncated by "
            "the total text budget.",
        ),
        _section(
            "## Context limits",
            _limits(
                snapshot,
                provenance,
                producers,
                controls,
                omitted_controls=len(relevant) - len(controls.controls),
            ),
            budget=_LIMITS,
            render=_cut,
            notice="Context note: Some diagnostic details were truncated.",
        ),
    )
    return "\n\n".join(section for section in sections if section)


def _intro(snapshot: RuntimeSnapshot) -> str:
    path = safe_text(snapshot.filename, 2_048)
    name = notebook_name(path) or "unknown notebook"
    lines = [
        "Use the selections below as grounded context for this marimo notebook.",
        "The source, DAG edges, DOM hints, and current controls support a text-only workflow.",
        "Selection PNGs are optional capture-time context when image input is available.",
        "",
        "## Notebook",
        f"- Name: `{_cut(name, 256)}`",
    ]
    if path:
        lines.append(f"- Path: `{_cut(path, 900)}`")
    if not snapshot.available:
        reason = safe_text(snapshot.reason, 500) or "runtime context unavailable"
        lines.append(f"- Runtime context: {reason}")
    return _cut("\n".join(lines), _INTRO)


def _section(
    header: str,
    items: Sequence[_Item],
    *,
    budget: int,
    render: Callable[[_Item, int], str],
    notice: str,
) -> str:
    """Render each item in its share of `budget`, with `notice` when one was shortened."""

    if not items:
        return ""
    room = budget - len(header) - len(notice) - 2 * (len(items) + 1)
    blocks, shortened = _fill([partial(render, item) for item in items], room)
    return "\n\n".join([header, *([notice] if shortened else []), *blocks])


def _fill(parts: Sequence[_Part], room: int) -> tuple[list[str], bool]:
    """Render `parts` within `room` in all, and say whether one was shortened.

    Parts take their share smallest first, so the room a short part leaves goes
    to the longer ones.
    """

    sizes = [len(part(TEXT_CHARACTERS)) for part in parts]
    rendered = [""] * len(parts)
    for left, index in enumerate(sorted(range(len(parts)), key=sizes.__getitem__)):
        rendered[index] = parts[index](max(1, room // (len(parts) - left)))
        room -= len(rendered[index])
    return rendered, [len(text) for text in rendered] != sizes


def _selection(
    selection: Mapping[str, Any], snapshot: RuntimeSnapshot, current: bool, room: int
) -> str:
    target = selection["target"]
    document = target.get("documentPath")
    hint = selection.get("domHint")
    selector = authored_selector(target.get("domSelector") or "")
    where, code = _selected_code(target, snapshot)
    attention = (
        "the selected code"
        if target["kind"] == "code"
        else _anchor(selection["anchor"])
    )
    cells = [f"`{id}` ({_status(id, snapshot)})" for id in target["cellIds"]]
    lines = [
        f"### {selection['label']}{' (current)' if current else ''} on {_target(target)}",
        f"- Note: {selection['note'] or 'none'}",
        f"- Attention: {attention}",
        *(
            f"- {name}: {value}"
            for name, value in (
                ("Document", document and as_json(document)),
                ("View", _host_view(target)),
                ("DOM selector", selector and as_json(selector)),
                (
                    "Captured description (client supplied)",
                    as_json(selection["description"]),
                ),
                ("DOM hint", hint and _dom_hint(hint)),
                ("Snapshot", _snapshot(selection["snapshot"])),
                ("Selected code", where),
            )
            if value
        ),
    ]
    parts: list[_Part] = [partial(_cut, line) for line in lines]
    parts.insert(2, partial(_listed, "- Producing cells: ", cells))
    if code:
        parts.append(partial(_fenced, code, "python"))
    return _joined(parts, room)


def _control(control: RuntimeControl, room: int) -> str:
    label = f", label {as_json(_cut(control.label, 100))}" if control.label else ""
    kind = "state" if control.kind == "anywidget" else "value"
    value = (
        "[redacted]"
        if control.sensitive
        else "[unavailable]"
        if not control.complete
        else json.dumps(
            control.value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    )
    name, component = _cut(control.name, 100), _cut(control.component, 100)
    return _cut(f"- `{name}` ({component}{label}) {kind}: {value}", room)


def _cell(item: ProvenanceCell, room: int) -> str:
    cell = item.cell
    language = cell.language
    if not language.replace("-", "").replace("_", "").isalnum():
        language = "text"
    names = (
        ("Defines", cell.defs, cell.names_known),
        ("References", cell.refs, cell.names_known),
        ("Upstream IDs", cell.upstream_cell_ids, cell.parents_known),
    )
    return _joined(
        [
            partial(_cut, f"### Cell `{cell.id}` ({', '.join(item.roles)})"),
            *(
                partial(_listed, f"- {title}: ", _ticked(values) if known else None)
                for title, values, known in names
            ),
            partial(_fenced, item.code, language),
        ],
        room,
    )


def _joined(parts: Sequence[_Part], room: int) -> str:
    return "\n".join(_fill(parts, room - len(parts) + 1)[0])


def _limits(
    snapshot: RuntimeSnapshot,
    provenance: Provenance,
    producers: Sequence[str],
    controls: SerializedControls,
    *,
    omitted_controls: int,
) -> list[str]:
    """Say what the text leaves out, one line each."""

    def named(cell_ids: Sequence[str], room: int = 900) -> str:
        return _listed("", _ticked(cell_ids), room)

    asked = set(producers)
    lines: list[str] = []
    if withheld := sorted(asked & {cell.id for cell in snapshot.withheld}):
        lines.append(
            f"- marimo withholds the source of {named(withheld)}, so the text shows "
            "none of it."
        )
    if unknown := [
        item.cell.id for item in provenance.cells if not item.cell.parents_known
    ]:
        lines.append(
            f"- Upstream IDs are unknown for {named(unknown)}: neither a current "
            "analysis nor the kernel's graph describes the code they hold now, "
            "so their upstream cells may be missing here."
        )
    if omitted := provenance.omitted_cell_count:
        lines.append(
            f"- {omitted} relevant {'cell was' if omitted == 1 else 'cells were'} "
            f"omitted. First omitted IDs: {named(provenance.omitted_cell_ids)}."
        )
    if cut := provenance.truncated_cell_ids:
        lines.append(
            f"- Source was truncated for {named(cut)} at the shared "
            f"{MAX_TEXT_SOURCE_CHARACTERS:,}-character source budget."
        )
    if omitted_controls:
        lines.append(f"- {omitted_controls} relevant controls were omitted.")
    if controls.state_truncated:
        lines.append(
            "- Some current control values or metadata are redacted, unavailable, "
            "or truncated."
        )
    if sampled := sorted(asked & snapshot.control_truncated_output_ids):
        lines.append(
            "- Control sampling reached its per-output limit for "
            f"{named(sampled, 400)}."
        )
    if unread := sorted(asked & snapshot.control_incomplete_output_ids):
        lines.append(
            "- Control sampling could not read runtime values for "
            f"{named(unread, 400)}."
        )
    return lines


def _status(cell_id: str, snapshot: RuntimeSnapshot) -> str:
    if not snapshot.available:
        return "unavailable"
    if any(cell.id == cell_id for cell in snapshot.withheld):
        return "source withheld"
    return "available" if cell_id in snapshot.available_cell_ids else "missing"


def _selected_code(
    target: Mapping[str, Any], snapshot: RuntimeSnapshot
) -> tuple[str, str]:
    """Where the code a target selects is in its cell now, and that code."""

    if target["kind"] != "code":
        return "", ""
    [cell_id] = target["cellIds"]
    if _status(cell_id, snapshot) == "source withheld":
        return "its cell's source is withheld", ""
    code = next((cell.code for cell in snapshot.cells if cell.id == cell_id), None)
    if code is None:
        return "its cell is gone", ""
    lines = target.get("lines")
    if lines is None:
        return "the whole cell", ""
    found = follow_lines(code, lines)
    if found is None:
        selected = f"lines {lines['start']} to {lines['end']}"
        return f"{selected} when selected, gone from the cell's code", ""
    start, end = found
    return span(start, end), "\n".join(code.split("\n")[start - 1 : end])


def _target(target: Mapping[str, Any]) -> str:
    if target["kind"] == "notebook":
        return "notebook cell"
    if target["kind"] == "code":
        return "notebook cell code"
    names = [source["selector"] for source in target["sources"] if source["selector"]]
    return "DOM element" + (f" from {', '.join(names)}" if names else "")


def _host_view(target: Mapping[str, Any]) -> str:
    """The view and notebook source the host named, or that its page named no view."""

    named = [
        f"{noun} {as_json(target[key])}"
        for noun, key in (("host view", "viewKey"), ("notebook source", "sourceKey"))
        if target.get(key) is not None
    ]
    if target.get("hostPage") and target.get("viewKey") is None:
        named.insert(0, "host page")
    return ", ".join(named)


def _anchor(anchor: Mapping[str, Any]) -> str:
    if anchor["kind"] == "rect":
        return f"rectangle {_numbers(anchor, 'x', 'y', 'width', 'height')}"
    return f"point {_numbers(anchor, 'x', 'y')}"


def _dom_hint(hint: Mapping[str, Any]) -> str:
    named = [
        f"{label}={as_json(hint[key])}"
        for key, label in (
            ("tag", "tag"),
            ("role", "role"),
            ("ariaLabel", "accessible label"),
            ("title", "title"),
            ("text", "text"),
            ("context", "context"),
            ("column", "column"),
            ("path", "path"),
        )
        if hint.get(key)
    ]
    if bounds := hint.get("bounds"):
        named.append(f"bounds=({_numbers(bounds, 'x', 'y', 'width', 'height')})")
    return ", ".join(named)


def _snapshot(snapshot: Mapping[str, Any]) -> str:
    status = snapshot["status"]
    if status == "failed":
        return f"failed ({snapshot.get('error') or 'visual capture failed'})"
    if status == "pending":
        return "pending"
    return f"{status} ({snapshot['width']}x{snapshot['height']} PNG)"


def _numbers(values: Mapping[str, float], *names: str) -> str:
    return ", ".join(f"{name}={values[name]:.4f}" for name in names)


def _ticked(names: Sequence[str]) -> list[str]:
    return [f"`{name}`" for name in names]


def _listed(prefix: str, items: Sequence[str] | None, room: int) -> str:
    """List `items` whole and count those that do not fit. None reads as unknown."""

    if items is None:
        return f"{prefix}unknown"
    line = prefix + (", ".join(items) or "none")
    shown = len(items)
    while len(line) > room and shown:
        shown -= 1
        line = prefix + ", ".join([*items[:shown], f"... (+{len(items) - shown})"])
    return _cut(line, room)


def _fenced(code: str, language: str, room: int) -> str:
    """Fence `code` in Markdown, its end cut to fit `room`."""

    # The rarer character needs the shorter fence, one longer than any run of it.
    runs = {
        mark: max(map(len, re.findall(f"{mark}+", code)), default=0) for mark in "`~"
    }
    mark = min(runs, key=runs.__getitem__)
    fence = mark * max(3, runs[mark] + 1)
    kept = code[: max(0, room - 2 * len(fence) - len(language) - 2)]
    if not kept:
        fence = "```"
    return f"{fence}{language}\n{kept}\n{fence}"


def _cut(text: str, room: int) -> str:
    if len(text) <= room:
        return text
    return text[: room - 3] + "..." if room > 3 else "." * max(0, room)
