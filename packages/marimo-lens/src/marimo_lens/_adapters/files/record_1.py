"""Read the lines Lens 0.2.6 wrote to a record, one per resolved request.

A `marimo-lens.record/1` line shares its requests file with the lines Lens
writes now, and carries its code texts itself. Reading gives it as the
`ResolvedLine` it stands for, and the file keeps it as it was written.

The line names no author, resolver, opening event, or read, so the
`ResolvedLine` has no author or resolver, takes event IDs derived from the
line, and stays unread until the analyst reads it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from ..._core.bounds import (
    AttentionText,
    Identifier,
    NoteText,
    Revision,
    SelectionLabel,
    TimestampText,
)
from ..._core.record.lines import (
    MAX_CHANGED_CELLS,
    MAX_DEFINED_NAMES,
    MAX_TRACE_CELLS,
    RESOLVED_SCHEMA,
    Channel,
    CodeHash,
    Kernel,
    RecordBaseline,
    RecordChange,
    RecordTrace,
    ResolvedLine,
    code_address,
)
from ..._core.record.read import line_codes
from ..._core.schema.model import TransportModel


class _Code(TransportModel):
    hash: CodeHash
    text: str
    defs: tuple[str, ...]

    @model_validator(mode="after")
    def _addressed_by_its_text(self) -> _Code:
        if code_address(self.text) != self.hash:
            raise ValueError("The code text does not match its hash.")
        return self


class _Line(TransportModel):
    schema_: Literal["marimo-lens.record/1"] = Field(alias="schema")
    id: Identifier
    channel: Channel
    label: SelectionLabel | None
    kernel: Kernel
    opened_at: TimestampText
    resolved_at: TimestampText
    revision: Revision
    note: NoteText
    summary: AttentionText | None
    trace: RecordTrace
    changes: Annotated[tuple[RecordChange, ...], Field(max_length=MAX_CHANGED_CELLS)]
    codes: Annotated[
        tuple[_Code, ...], Field(max_length=2 * MAX_CHANGED_CELLS + MAX_TRACE_CELLS)
    ]
    concurrent: Annotated[tuple[Identifier, ...], Field(max_length=256)]
    baseline: RecordBaseline


_ADAPTER = TypeAdapter(_Line)


@dataclass(frozen=True, slots=True)
class Converted:
    """The resolution a `record/1` line stands for, and the code texts it names."""

    line: ResolvedLine
    codes: Mapping[str, str]


def read_record_1(raw: bytes) -> Converted | None:
    """Return the resolution of one `record/1` line, or None for any other bytes."""

    try:
        found = _ADAPTER.validate_json(raw)
    except ValidationError:
        return None
    defines = {
        code.hash: tuple(name[:256] for name in sorted(code.defs)[:MAX_DEFINED_NAMES])
        for code in found.codes
    }
    line = ResolvedLine(
        schema=RESOLVED_SCHEMA,
        id=_event("resolved", found),
        request=found.id,
        opening=_event("opened", found),
        channel=found.channel,
        label=found.label,
        author=None,
        resolved_by=None,
        kernel=found.kernel,
        opened_at=found.opened_at,
        at=found.resolved_at,
        revision=found.revision,
        note=found.note,
        summary=found.summary,
        trace=found.trace.model_copy(
            update={
                "cells": tuple(
                    cell.model_copy(
                        update={"defines": defines.get(cell.code or "", ())}
                    )
                    for cell in found.trace.cells
                )
            }
        ),
        changes=found.changes,
        concurrent=found.concurrent,
        baseline=found.baseline,
    )
    named = line_codes(line)
    return Converted(
        line, {code.hash: code.text for code in found.codes if code.hash in named}
    )


def _event(kind: str, line: _Line) -> str:
    """The same event ID on every read and in every copy of `line`.

    Lens 0.2.6 told resolutions apart by kernel, request, and time.
    """

    key = f"{kind}\n{line.kernel}\n{line.id}\n{line.resolved_at}"
    return f"e-{hashlib.sha256(key.encode()).hexdigest()[:16]}"
