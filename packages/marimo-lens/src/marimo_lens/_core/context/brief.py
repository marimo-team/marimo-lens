"""Render the brief: an index of where to look for the current request, and why.

The brief names the producing cells and their dataflow, with each cell's
lines in the notebook file, and the earlier requests on those cells with each
change's status, reach, and standing. It holds no cell code, values, images,
or control state, so the agent reads the code of the cells it names, through
Lens calls or its own notebook tools, which the brief names as its reader's
host spells them.

The brief renders from the public `Cut` alone, so a cut stored as JSON
renders the same brief again under the same `Policy`. `sections/` holds one module per section.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from ..bounds import MAX_ATTENTION_MESSAGE
from ..types import Cut, CutReader
from .calls import LIVE_READER, lens_request, reader_calls, request_name
from .policy import BRIEF_CHARACTERS, BriefSection, Policy
from .sections import SECTIONS, View
from .sections.view import quote

_NOTE = 1_000
# Comments and marks never push out the rule's verdicts.
_PRIORITY: tuple[BriefSection, ...] = (
    "trace",
    "earlier",
    "rule",
    "part",
    "checks",
    "dataflow",
    "who_wrote",
    "comments",
    "marks",
    "others",
)


def render_brief(cut: Cut, policy: Policy | None = None) -> str:
    """Render the brief for a cut `cut()` returned, under a policy.

    The cut may come back from JSON: the brief reads its data alone, so a
    stored cut rendered under its Lens's policy gives the brief that Lens
    gave, with the calls of the reader the cut names.

    The brief fits the policy's budget. Between the request's title and note
    and the calls that fetch more, the policy's sections appear in its order,
    each whole or left out, and a notice names each section left out when the
    budget holds it. The title, note, and calls stay whole while the budget
    holds them, and a smaller budget cuts the brief to its length.

    Args:
        cut: The cut, as `cut()` returned it or read back from JSON.
        policy: What the brief shows and how long it may be. None is `Policy()`.

    Raises:
        TypeError: `cut` is None, as with no open request, or is not a mapping.
        KeyError: `cut` lacks a key of `Cut`, as one another version stored can.
    """

    if cut is None:
        raise TypeError(
            "render_brief() takes a cut and got None. cut() returns None "
            "when no request is open, so check the cut before rendering it."
        )
    if not isinstance(cut, Mapping):
        raise TypeError(
            "render_brief() takes a cut that cut() returned, or one read "
            f"back from JSON. Got {type(cut).__name__}."
        )
    policy = policy or Policy()
    view = View.of(cut, policy.budget, trace="trace" in policy.sections)
    request = view.request
    note = request["note"]
    selection = request["selection"]
    untraced = (
        selection is not None
        and selection["target"]["kind"] == "dom"
        and not request["cellIds"]
    )
    head = "\n\n".join(
        [
            f"# Request {view.title} ({request['channel']})",
            "An index of where to look. Inspect the marked page element and "
            "any render source the trace names."
            if untraced
            else "An index of where to look. Read the code of the cells it names.",
            f"Note: {quote(note, _NOTE) if note else '(none)'}",
        ]
    )
    menu = _next(view)
    room = policy.budget - len(head) - (len(menu) + 2 if menu else 0)
    body, left = _body(view, policy, room)
    if "trace" in left:
        # The checks take over the output states a left-out trace would give.
        body, _ = _body(replace(view, traced=frozenset()), policy, room)
    return _bounded(
        "\n\n".join(part for part in (head, *body, menu) if part),
        policy.budget,
    )


def idle_brief(
    *,
    reader: CutReader = LIVE_READER,
    budget: int = BRIEF_CHARACTERS,
) -> str:
    """The brief when no request is open: what the agent can do next."""

    calls = reader_calls(reader)
    menu = []
    if calls.mounted:
        menu.append(
            '- lens.open_request("<the analyst\'s message>", cells=[...]) '
            "records a request made in chat."
        )
    menu.append(
        f"- {calls.history} lists every recorded request and "
        "whether its changes are still present in the code."
    )
    return _bounded(
        "No open request. The analyst has no open selection, and no chat "
        "request is open.\n\nNext:\n" + "\n".join(menu),
        budget,
    )


def _body(
    view: View, policy: Policy, room: int
) -> tuple[list[str], list[BriefSection]]:
    """Render the sections that fit `room` and a notice of the ones left out, with their names."""

    rendered = _units(
        (name, text)
        for name in policy.sections
        if (text := SECTIONS[name].render(view))
    )
    kept, left = _fit(rendered, room)
    if not left:
        return kept, left
    # The notice takes room too, so fit again around the longest one. A
    # budget with no room for it keeps the title, note, and calls whole.
    longest = _left_out(policy.budget, [name for name, _ in rendered])
    kept, left = _fit(rendered, room - len(longest) - 2)
    if len(longest) + 2 <= room:
        kept.append(_left_out(policy.budget, left))
    return kept, left


def _fit(
    rendered: Sequence[tuple[BriefSection, str]], room: int
) -> tuple[list[str], list[BriefSection]]:
    """The sections that fit `room`, chosen in `_PRIORITY` order and kept in display order."""

    chosen: set[BriefSection] = set()
    used = 0
    for name, text in sorted(rendered, key=lambda item: _PRIORITY.index(item[0])):
        if used + len(text) + 2 <= room:
            chosen.add(name)
            used += len(text) + 2
    return (
        [text for name, text in rendered if name in chosen],
        [name for name, _ in rendered if name not in chosen],
    )


def _units(
    rendered: Iterable[tuple[BriefSection, str]],
) -> list[tuple[BriefSection, str]]:
    """Join each section to the one it follows when it comes right after it.

    A joined pair fits or stays out as one unit, under the leading section's
    name and priority, as the rule does with the earlier requests it judges.
    """

    units: list[tuple[BriefSection, str]] = []
    previous: BriefSection | None = None
    for name, text in rendered:
        if units and previous is not None and SECTIONS[name].follows == previous:
            units[-1] = (units[-1][0], f"{units[-1][1]}\n{text}")
        else:
            units.append((name, text))
        previous = name
    return units


def _left_out(budget: int, names: Sequence[BriefSection]) -> str:
    if not names:
        return ""
    return (
        f"[Left out to fit the {budget:,}-character budget: "
        f"{', '.join(SECTIONS[name].title for name in names)}.]"
    )


def _next(view: View) -> str:
    request, calls = view.request, view.calls
    key = view.title
    lines = [
        "Next Lens calls:",
        f"- {calls.request_history(key)}: earlier requests on its cells "
        "and upstream, with each statement a change added or removed "
        "and where it is now."
        if request["cellIds"]
        else f"- {calls.history}: every recorded request, with each statement "
        "a change added or removed and where it is now.",
    ]
    if request["cellIds"]:
        lines.append(
            f"- {calls.dataflow(key)}: every cell upstream of the request's cells, "
            # The kernel knows no file, so only a reader of one gets lines.
            f"nearest first, with {'' if calls.mounted else 'its lines, '}the names "
            "it defines and reads, and the cells that read it."
        )
    if calls.text is not None and request["selection"] is not None:
        lines.append(
            f"- {calls.text}: the code of the selected cells and the cells "
            "upstream, with what each defines and reads."
        )
    if not calls.mounted:
        return "\n".join(lines)
    lines.append(
        "- lens.check() after editing: stale or failed outputs, changed "
        "cells, and record issues."
    )
    lines.append(
        f"- lens.reveal({lens_request(key) if request['selection'] else 'cell'}, ...), "
        f"then lens.resolve({request_name(key)}, summary=...), "
        f"with a summary of at most {MAX_ATTENTION_MESSAGE} characters."
    )
    return "\n".join(lines)


def _bounded(text: str, maximum: int) -> str:
    if len(text) <= maximum:
        return text
    notice = f"\n[Brief shortened to its {maximum:,}-character budget.]"
    if len(notice) >= maximum:
        return text[:maximum]
    return text[: maximum - len(notice)].rstrip() + notice
