"""Validate public Lens method arguments into typed values and wire addresses."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, cast

from pydantic import TypeAdapter, ValidationError

from ._core.bounds import (
    MAX_NOTE,
    MAX_OUTPUT_TEXT,
    NOTE_ADAPTER,
    OPTIONAL_ATTENTION_TEXT_ADAPTER,
    OUTPUT_TEXT_ADAPTER,
)
from ._core.identity import agent, named_person
from ._core.record.lines import RecordActor
from ._core.request import Author, Request, cell_id_of
from ._core.schema import selection as wire
from ._core.schema.model import dump_model
from ._core.schema.selection import anchor_at
from ._core.services.session import MAX_REQUEST_CELLS

NAMES_A_REQUEST = "a Request, its label, or its ID, such as 'S1'"
"""What an argument that names a request takes, as its error says it."""


def recorded_request(value: object, *, name: str) -> str:
    """The ID or label of the recorded request a `Request` or a string names."""

    if isinstance(value, Request):
        return value.id
    if not isinstance(value, str) or not value:
        raise TypeError(
            f"{name} must be {NAMES_A_REQUEST}. A history() row holds its ID in "
            "row['id']."
        )
    return value


def undone_requests(values: object) -> tuple[str, ...]:
    """The recorded requests `resolve(undoes=...)` names, by ID or label."""

    if isinstance(values, str) or not isinstance(values, Sequence):
        raise TypeError("undoes must be a list of requests, such as ['S1'].")
    return tuple(
        dict.fromkeys(
            recorded_request(value, name="Each of undoes") for value in values
        )
    )


def wire_author(value: object) -> wire.Author:
    """The wire author of `author=`: an `Author`, an agent's name, or None for "Agent"."""

    if value is None:
        author = Author("Agent")
    elif isinstance(value, str):
        author = Author(value)
    elif isinstance(value, Author):
        author = value
    else:
        raise TypeError("author must be an Author, an agent's name, or None.")
    if author.kind != "agent":
        raise ValueError(
            "An agent marks and comments as an agent, so author takes "
            "Author(name) or Author(name, color=...), without kind='person'."
        )
    return wire.Author(kind=author.kind, name=author.name, color=author.color)


def note_text(value: object, *, name: str, holds: str) -> str:
    """Nonblank text of at most 4,000 UTF-16 code units: a note, a comment, or a quote.

    `holds` says what belongs in it, for the error on blank text.
    """

    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string.")
    text = value.strip()
    if not text:
        raise ValueError(f"{name} must {holds}.")
    try:
        return NOTE_ADAPTER.validate_python(text)
    except ValidationError:
        raise ValueError(
            f"{name} must contain at most {MAX_NOTE:,} UTF-16 code units."
        ) from None


def request_note(value: object) -> str:
    """A chat request's note: the analyst's message, quoted."""

    return note_text(value, name="note", holds="quote the analyst's request")


def requester(value: object) -> str | None:
    """The name of the person who made a chat request, or None when the agent cannot say."""

    if value is None:
        return None
    if isinstance(value, str):
        value = Author(value, kind="person")
    if not isinstance(value, Author):
        raise TypeError("requester must be a person's name, an Author, or None.")
    if value.kind != "person":
        raise ValueError(
            "A requester is the person who asked, so pass their name or "
            "Author(name, kind='person')."
        )
    return value.name


def standing(value: object) -> Literal["confirmed", "withdrawn"]:
    if value not in ("confirmed", "withdrawn"):
        raise ValueError("standing must be 'confirmed' or 'withdrawn'.")
    return cast(Literal["confirmed", "withdrawn"], value)


def resolver(value: object) -> RecordActor:
    """The agent that resolves requests, as `author=` names it."""

    return agent(wire_author(value).name)


def recorded_resolver(value: object) -> RecordActor:
    """Who resolved a request `files.resolve()` records, as `author=` names them.

    A notebook file's history may hold a request a person resolved, so
    `Author(name, kind="person")` names that person.
    """

    if isinstance(value, Author) and value.kind == "person":
        return named_person(value.name)
    return resolver(value)


def request_cells(value: object) -> tuple[str, ...]:
    """Cell IDs from cell IDs or cells such as `ctx.cells[...]`."""

    if isinstance(value, str) or not isinstance(value, Sequence):
        raise TypeError("cells must be a sequence of cell IDs or cells.")
    if len(value) > MAX_REQUEST_CELLS:
        raise ValueError(f"cells must contain at most {MAX_REQUEST_CELLS} cells.")
    cell_ids = tuple(cell_id_of(item) for item in value)
    if len(cell_ids) != len(set(cell_ids)):
        raise ValueError("cells must not contain duplicates.")
    return cell_ids


def validated_identifier(
    adapter: TypeAdapter[str],
    value: object,
    *,
    name: str,
) -> str:
    try:
        return adapter.validate_python(value)
    except ValidationError as error:
        error_type, message = validation_detail(error)
        if error_type == "string_type":
            raise TypeError(f"{name} must be a string.") from None
        raise ValueError(f"{name} {message}.") from None


def optional_text(
    value: object,
    *,
    name: str,
    adapter: TypeAdapter[str | None] = OPTIONAL_ATTENTION_TEXT_ADAPTER,
) -> str | None:
    try:
        return adapter.validate_python(value)
    except ValidationError as error:
        error_type, message = validation_detail(error)
        if error_type in {"string_type", "none_required"}:
            raise TypeError(f"{name} must be a string or None.") from None
        length = (
            f" It has {len(value.encode('utf-16-le')) // 2:,}."
            if isinstance(value, str) and "at most" in message
            else ""
        )
        raise ValueError(f"{name} {message}.{length}") from None


def resolution_summary(value: object) -> str:
    """A resolution's summary: nonblank text of at most 240 UTF-16 code units."""

    if not isinstance(value, str):
        raise TypeError("summary must be a string.")
    summary = optional_text(value, name="summary")
    if summary is None:
        raise ValueError(
            "summary must say what changed and what you verified, or the "
            "finding when nothing changed."
        )
    return summary


def validation_detail(error: ValidationError) -> tuple[str, str]:
    detail = error.errors(
        include_url=False,
        include_context=False,
        include_input=False,
    )[0]
    return str(detail["type"]), str(detail["msg"])


def output_text(value: object) -> str | None:
    """Text an output shows, which finds the element to mark, or None for the whole output."""

    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("text must be a string the output shows.")
    try:
        return OUTPUT_TEXT_ADAPTER.validate_python(" ".join(value.split()))
    except ValidationError:
        raise ValueError(
            f"text must be nonblank and at most {MAX_OUTPUT_TEXT} UTF-16 code units."
        ) from None


def mark_anchor(at: object) -> dict[str, Any]:
    """The anchor of `at`: `(x, y)`, `(x, y, width, height)`, or None for the whole output."""

    if at is None:
        return {"kind": "rect", "x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0}
    if (
        not isinstance(at, tuple)
        or len(at) not in (2, 4)
        or not all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in at
        )
    ):
        raise ValueError(
            "at must be (x, y) for a point or (x, y, width, height) for a "
            f"region, in fractions of the output. Got {at!r}."
        )
    values = [float(value) for value in at]
    try:
        anchor = anchor_at(values)
    except ValidationError:
        raise ValueError(
            f"at {at!r} must lie inside the output: each value between 0 "
            "and 1, a region's width and height above 0, and x + width and "
            "y + height at most 1."
        ) from None
    return dump_model(anchor)
