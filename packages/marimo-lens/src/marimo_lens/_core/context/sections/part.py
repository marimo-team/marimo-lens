"""The part of the output or code the request points at, and where its image is."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ...types import CodeLines, CutSelection, CutSnapshot, Target
from .view import Section, View, as_json, dom_target, quote, span

# Lens holds the image of a capture in one of these states.
_IMAGED = ("available", "outdated")


def render(view: View) -> str:
    request = view.request
    selection = request["selection"]
    if selection is None or request["part"] is None:
        return "Part: none. A chat request points at no output."
    target = selection["target"]
    if target["kind"] == "code":
        return _code(view, selection, target.get("lines"))
    at = request["part"]["at"]
    kind = "a point" if len(at) == 2 else "a region"
    where = (
        f"the element showing {as_json(target['text'])} in the output of its "
        "producing cell"
        if target["kind"] == "notebook" and "text" in target
        else "the output of its producing cell"
        if target["kind"] == "notebook"
        else dom_target(target["domSelector"])
    )
    description = selection["description"]
    label = description.get("label")
    if label == target.get("text"):
        label = None
    lines = [
        f"Part: {kind} on {where}" + (f", {quote(label, 120)}" if label else "") + "."
    ]
    host_view = _host_view(target)
    if host_view:
        lines.append(host_view)
    if request["part"]["output"] is not None:
        lines.append(f"Output ID: {as_json(request['part']['output'])}")
    if request["part"]["id"] is not None:
        lines.append(f"Part ID: {as_json(request['part']['id'])}")
    detail = description.get("detail")
    if detail:
        lines.append(f"Detail: {quote(detail, 200)}.")
    pointed = _pointed(selection["domHint"])
    if pointed:
        lines.append(f"Pointed element: {pointed}.")
    element = request["part"]["element"]
    if element:
        lines.append(f"Element: `{element}` in the output.")
    snapshot = selection["snapshot"]
    lines.append(
        f"Image: the analyst's view is in {view.calls.image(view.title)}"
        + _position(at, snapshot)
        + "."
        + (
            " The marker moved after the image was taken, so it shows the earlier mark."
            if snapshot["status"] == "outdated"
            else ""
        )
        if snapshot["status"] in _IMAGED
        else f"Image: none ({snapshot['status']})."
    )
    return "\n".join(lines)


def _code(view: View, selection: CutSelection, lines: CodeLines | None) -> str:
    """Name the code a code target selects and where its lines are now."""

    if lines is None:
        part = "Part: the whole code of its cell."
    else:
        found = selection["lines"]
        part = f"Part: {span(lines['start'], lines['end'])} of its cell's code" + (
            "."
            if found == [lines["start"], lines["end"]]
            else f", now {span(*found)}."
            if found
            else ", which are gone from the cell's code."
        )
    host_view = _host_view(selection["target"])
    return "\n".join(
        (
            part,
            *((host_view,) if host_view else ()),
            f"Code: {view.calls.text} shows the cell's code with the selected lines."
            if view.calls.text is not None
            else "Code: read the cell's code with your notebook tools.",
            f"Image: the analyst's view of the code is in {view.calls.image(view.title)}."
            if selection["snapshot"]["status"] in _IMAGED
            else f"Image: none ({selection['snapshot']['status']}).",
        )
    )


def _host_view(target: Target) -> str | None:
    """Say where a target outside marimo's editor was made, quoted as data.

    The view the host named says it, or else the path of the host's page.
    """

    view, source = target.get("viewKey"), target.get("sourceKey")
    path = target.get("documentPath") if target.get("hostPage") else None
    named = [
        f"{noun} {quote(value, 128)}"
        for noun, value in (
            ("host view", view),
            ("page", path if view is None else None),
            ("notebook source", source),
        )
        if value is not None
    ]
    return f"View: {', '.join(named)}." if named else None


def _pointed(hint: Mapping[str, object] | None) -> str | None:
    """Name the element the analyst selected by its label, title, or text, and its surroundings.

    The surroundings are the text around it, such as its table row or the
    label beside a bar, and a table cell's column heading.
    """

    if hint is None:
        return None
    label = next(
        (
            value
            for key in ("ariaLabel", "title", "text")
            if isinstance(value := hint.get(key), str) and value.strip()
        ),
        None,
    )
    context, column = hint.get("context"), hint.get("column")
    if label is None and not context:
        return None
    parts = [f"`{hint.get('tag') or 'element'}`"]
    if label is not None:
        parts.append(f"labeled {quote(label, 160)}")
    if isinstance(context, str) and context:
        parts.append(f"in {quote(context, 160)}")
    if isinstance(column, str) and column:
        parts.append(f"in column {quote(column, 80)}")
    return " ".join(parts)


def _position(at: Sequence[float], snapshot: CutSnapshot) -> str:
    """Place the mark in the image's pixels, which the mark's fractions of the output map onto."""

    width, height = snapshot["width"], snapshot["height"]
    if width is None or height is None:
        return ""
    x, y = at[0], at[1]
    if len(at) == 4:
        right, bottom = x + at[2], y + at[3]
        if (x, y, right, bottom) == (0, 0, 1, 1):
            return ""
        return (
            f", where the analyst marked the box from pixel ({round(x * width)}, "
            f"{round(y * height)}) to ({round(right * width)}, {round(bottom * height)}) "
            f"of {width}x{height}"
        )
    return (
        f", where the analyst pointed at pixel ({round(x * width)}, {round(y * height)}) "
        f"of {width}x{height}"
    )


SECTION = Section(title="the part pointed at", render=render)
