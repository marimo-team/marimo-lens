"""What people and agents do in a trial's notebook, called from inside its kernel."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime

import marimo._code_mode as cm
import marimo_lens
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION

from tests.trials.cases import State


def _ids() -> dict[str, str]:
    return {cell.name: str(cell.id) for cell in cm.get_context().cells.values()}


async def cell_id(name: str) -> str:
    return _ids()[name]


async def run_all() -> None:
    async with cm.get_context() as ctx:
        for cell in ctx.cells.values():
            ctx.run_cell(cell.id)


async def select(cell: str, note: str) -> None:
    """Point at the output of `cell` and commit `note`, as the browser does."""

    lens = marimo_lens.connect()
    waiting = len(lens.requests)
    lens._handle_custom_msg(
        {
            "protocol": "marimo-lens.command",
            "version": PROTOCOL_VERSION,
            "requestId": str(uuid.uuid4()),
            "type": "selection.put",
            "payload": {
                "selection": {
                    "id": f"selection-{uuid.uuid4()}",
                    "label": lens._state["nextLabel"],
                    "note": note,
                    "description": {"label": cell},
                    "target": {
                        "kind": "notebook",
                        "cellIds": [_ids()[cell]],
                        "documentId": "document-1",
                        "documentPath": "/",
                    },
                    "createdAt": datetime.now(UTC).isoformat(),
                    "anchor": {"kind": "point", "x": 0.5, "y": 0.5},
                    "snapshot": {"status": "pending"},
                },
                "expectedRevision": lens._state["revision"],
                "imageAction": "clear",
                "commit": True,
            },
        },
        [],
    )
    assert len(lens.requests) == waiting + 1, "Lens refused the selection"


async def work(label: str, edits: Mapping[str, str]) -> None:
    """Read the brief of an open request and edit cells for it, as an agent does."""

    marimo_lens.connect().brief(label)
    ids = _ids()
    async with cm.get_context() as ctx:
        for name, code in edits.items():
            # marimo refuses an edit to a cell whose code this run has not read.
            _ = ctx.cells[ids[name]].code
            ctx.edit_cell(ids[name], code)
            ctx.run_cell(ids[name])


async def resolve(label: str, summary: str) -> None:
    marimo_lens.connect().resolve(label, summary=summary, author="Claude")


async def state() -> State:
    lens = marimo_lens.connect()
    return {
        "cells": {
            cell.name: {
                "code": cell.code,
                "runs": cell.status == "idle" and not cell.errors,
                "output": "" if cell.output is None else str(cell.output.data),
            }
            for cell in cm.get_context().cells.values()
        },
        "open": [request.id for request in lens.requests],
        "history": lens.history(),
    }
