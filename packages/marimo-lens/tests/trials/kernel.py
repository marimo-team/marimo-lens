"""What people and agents do in a trial's notebook, called from inside its kernel."""

from __future__ import annotations

import pathlib
import struct
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import marimo._code_mode as cm
import marimo_lens
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION

from tests.support.factories import snapshot_metadata
from tests.trials.cases import State


def _ids() -> dict[str, str]:
    return {cell.name: str(cell.id) for cell in cm.get_context().cells.values()}


async def cell_id(name: str) -> str:
    return _ids()[name]


async def run_all() -> None:
    async with cm.get_context() as ctx:
        for cell in ctx.cells.values():
            ctx.run_cell(cell.id)


async def select(
    cell: str,
    note: str,
    at: tuple[float, float] = (0.5, 0.5),
    image: str | None = None,
) -> None:
    """Point at the output of `cell` and commit `note`, as the browser does.

    `at` is the place on the output, each way from 0 to 1. `image` names the
    picture of the output that a browser took, beside this file.
    """

    lens = marimo_lens.connect()
    waiting = len(lens.requests)
    selection_id = f"selection-{uuid.uuid4()}"
    taken = (
        [] if image is None else [pathlib.Path(__file__).with_name(image).read_bytes()]
    )
    lens._handle_custom_msg(
        {
            "protocol": "marimo-lens.command",
            "version": PROTOCOL_VERSION,
            "requestId": str(uuid.uuid4()),
            "type": "selection.put",
            "payload": {
                "selection": {
                    "id": selection_id,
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
                    "anchor": {"kind": "point", "x": at[0], "y": at[1]},
                    "snapshot": _metadata(selection_id, *taken),
                },
                "expectedRevision": lens._state["revision"],
                "imageAction": "replace" if taken else "clear",
                "commit": True,
            },
        },
        taken,
    )
    assert len(lens.requests) == waiting + 1, "Lens refused the selection"


def _metadata(selection_id: str, image: bytes | None = None) -> dict[str, Any]:
    """Describe a selection's PNG, or say that the browser has taken none yet."""

    if image is None:
        return {"status": "pending"}
    width, height = struct.unpack(">II", image[16:24])
    return snapshot_metadata(
        image, selection_id=selection_id, width=width, height=height
    )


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
                "id": str(cell.id),
                "code": cell.code,
                "runs": cell.status == "idle" and not cell.errors,
                "output": "" if cell.output is None else str(cell.output.data),
            }
            for cell in cm.get_context().cells.values()
        },
        "open": [request.id for request in lens.requests],
        "history": lens.history(),
    }
