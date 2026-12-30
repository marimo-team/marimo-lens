from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from hypothesis import strategies as st
from marimo_lens._core.identity import agent, named_person
from marimo_lens._core.record.lines import (
    DeliveryLine,
    EditLine,
    Entry,
    ProposalLine,
    ReadLine,
    ResolvedLine,
    StandingLine,
)

from tests.support.factories import resolution, selection

NOTES = st.text(max_size=35)
KINDS = ("resolved", "edit", "standing", "proposal", "read", "delivery")
PERSON = named_person("Ana")
AGENT = agent("Lee", agent_id="lee")


def event(kind: str, number: int, variant: int = 0) -> str:
    """A fixed event ID for one generated line, so a redrawn line is the same event."""

    digest = hashlib.sha256(f"{kind}:{number}:{variant}".encode()).hexdigest()
    return f"e-{digest[:16]}"


def entry(kind: str, number: int, note: str, variant: int = 0) -> Entry:
    request = f"request-{number}"
    at = f"2026-10-21T11:00:{number:02}+00:00"
    schema = f"marimo-lens.{kind}/2"
    if kind in {"edit", "resolved"}:
        [line] = resolution(
            request,
            {"a": "x = 0"},
            {"a": f"x = {note!r}"},
            resolved_at=at,
            trace=("a",),
        ).lines
        assert isinstance(line, ResolvedLine)
        if kind == "resolved":
            return line.model_copy(update={"id": event(kind, number, variant)})
        return EditLine.model_validate(
            {
                "schema": schema,
                "id": event(kind, number, variant),
                "kernel": line.kernel,
                "startedAt": at,
                "at": at,
                "serving": (),
                "changes": line.changes,
                "baseline": line.baseline,
            }
        )
    if kind == "standing":
        return StandingLine.model_validate(
            {
                "schema": schema,
                "id": event(kind, number, variant),
                "request": request,
                "standing": ("confirmed", "withdrawn", None)[variant],
                "author": PERSON,
                "quote": note,
                "at": at,
            }
        )
    if kind == "proposal":
        return ProposalLine.model_validate(
            {
                "schema": schema,
                "id": event(kind, number, variant),
                "request": request,
                "standing": ("withdrawn", "confirmed", "confirmed")[variant],
                "quote": note if note.strip() else "Keep it.",
                "by": AGENT,
                "at": at,
            }
        )
    if kind == "read":
        return ReadLine.model_validate(
            {
                "schema": schema,
                "id": event(kind, number, variant),
                "subject": "reply" if variant == 0 else "mark",
                "label": None if variant == 0 else "S1",
                "note": None if variant == 0 else note,
                "author": None if variant == 0 else AGENT,
                "cells": () if variant == 0 else ("a",),
                "request": request,
                "resolution": event("resolved", number) if variant == 0 else None,
                "by": PERSON,
                "at": at,
            }
        )
    return DeliveryLine.model_validate(
        {
            "schema": schema,
            "id": event(kind, number, variant),
            "request": request,
            "opening": event("opened", number),
            "agent": AGENT,
            "outcome": "sent" if variant == 0 else "failed",
            "messageId": request if variant == 0 else None,
            "error": None if variant == 0 else note,
            "at": at,
        }
    )


@st.composite
def record_entries(draw: st.DrawFn) -> list[Entry]:
    specs = draw(
        st.lists(
            st.tuples(st.sampled_from(KINDS), NOTES, st.integers(0, 2)),
            min_size=1,
            max_size=8,
        )
    )
    return [
        entry(kind, i, note, variant) for i, (kind, note, variant) in enumerate(specs)
    ]


@st.composite
def assignments(draw: st.DrawFn) -> list[str]:
    values = draw(st.lists(st.integers(-100, 100), min_size=1, max_size=6))
    return [f"v{i} = {value}" for i, value in enumerate(values)]


# One statement of each kind a cell holds, around a number an edit can change.
_STATEMENTS = (
    "a = {n}",
    "a, b = b, {n}",
    "a: int = {n}",
    "total += {n}",
    "df['x'] = {n}",
    "del rows[{n}]",
    "print(a, {n})",
    "a > {n}",
    "assert a < {n}",
    "import module{n} as a",
    "from module{n} import a",
    "from module{n} import *",
    "a = [f(i) for i in rows if i > {n}]",
    "a = sorted(rows, key=lambda row: row[{n}])",
    "a = df[(df.x > {n}) & (df.kind != 'refund')]",
    "a = mo.sql(f'SELECT * FROM t WHERE x > {n}')",
    "mo.md('Sales rose by {n} percent.')",
    "if (size := len(rows)) > {n}:\n    b = size\nelse:\n    b = 0",
    "for row in rows[{n}:]:\n    use(row)",
    "while a < {n}:\n    a += 1",
    "with scale({n}) as b:\n    draw(b)",
    "try:\n    b = int(a)\nexcept ValueError:\n    b = {n}",
    "match a:\n    case {n}:\n        b = 1",
    "def f(x):\n    'Return it.'\n    return x + {n}",
    "def f(x={n}):\n    return x",
    "@cached({n})\ndef f(x):\n    return x",
    "class C(Base):\n    size = {n}",
)


def statement() -> st.SearchStrategy[Callable[[int], str]]:
    """A kind of statement, as a function of the number it holds."""

    def write(template: str) -> Callable[[int], str]:
        return lambda number: template.replace("{n}", str(number))

    return st.sampled_from(_STATEMENTS).map(write)


def cell_code() -> st.SearchStrategy[str]:
    """A cell of a few statements of any kind, whose numbers have one digit."""

    written = st.builds(lambda write, n: write(n), statement(), st.integers(0, 9))
    return st.lists(written, min_size=1, max_size=4).map("\n".join)


# Valid view and source keys, a blank one, and one past the 128-unit bound.
VIEW_KEYS = ("report", "sales.py", "📉" * 64, "   ", "k" * 129)


@st.composite
def selection_inputs(draw: st.DrawFn) -> dict[str, Any]:
    value = selection(note=draw(NOTES))
    kind = draw(st.sampled_from(["code", "notebook", "dom"]))
    target = value["target"]
    target["kind"] = kind
    if kind == "code":
        text = draw(st.lists(NOTES, min_size=1, max_size=3))
        target["lines"] = {"start": 1, "end": len(text), "text": "\n".join(text)}
    elif kind == "dom":
        target.update(
            sources=[{"cellId": "cell-view", "selector": None}], domSelector="#totals"
        )
    else:
        for field in ("documentId", "documentPath"):
            if draw(st.booleans()):
                del target[field]
    for field in ("viewKey", "sourceKey"):
        key = draw(st.none() | st.sampled_from(VIEW_KEYS))
        if key is not None:
            target[field] = key
    return value


@st.composite
def notebooks(draw: st.DrawFn) -> list[tuple[str, str]]:
    width = draw(st.integers(1, 12))
    padding = draw(st.sampled_from([0, 100, 4_000]))
    chain = draw(st.booleans())
    cells = []
    for i in range(width):
        parents: list[int] = []
        if i:
            if chain:
                parents = [i - 1]
            else:
                parents = draw(
                    st.lists(st.integers(0, i - 1), unique=True, max_size=min(i, 4))
                )
        expression = " + ".join(f"x{index}" for index in parents) or str(i)
        cells.append((f"cell-{i}", f"x{i} = {expression}  #" + "x" * padding))
    return cells
