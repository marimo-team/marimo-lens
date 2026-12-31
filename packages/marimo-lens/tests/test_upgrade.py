"""Cells and a record from marimo-lens 0.2.6 keep working in a real `marimo edit`."""

from __future__ import annotations

import json
import pathlib

import pytest
from marimo._core import protocol

from tests.support.host import (
    change,
    claimed,
    marimo_edit,
    post,
    settle,
    widget_model,
)
from tests.support.record_1 import old_line

CELLS = {
    "head": "import marimo as mo",
    "types": """\
from marimo_lens import LensContext, RecordedRequest

def notes(rows: list[RecordedRequest], context: LensContext | None = None):
    return [row["note"] for row in rows]
""",
    # What `marimo_lens.agent.add_lens_cell(ctx, record=True)` wrote on 0.2.6.
    "lens": """\
# marimo-lens: agent-managed Lens cell
import marimo as _mo
from marimo_lens import Lens as _Lens

_lens = _Lens(record=True)
_mo.output.append(_lens)
""",
}
READ = """\
import json, pathlib, marimo_lens
_notes = [_row["note"] for _row in marimo_lens.connect().history()]
pathlib.Path({notes!r}).write_text(json.dumps(_notes))
marimo_lens.notebook_lens()
"""


def test_a_0_2_6_notebook_keeps_its_lens_cell_and_its_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    notebook = tmp_path / "project" / "sales.py"
    record = notebook.parent / "__marimo__" / "lens" / "sales.py.jsonl"
    record.parent.mkdir(parents=True)
    notebook.write_text("import marimo\n\napp = marimo.App()\n")
    record.write_text(json.dumps(old_line()) + "\n", newline="\n")
    written, notes = record.read_bytes(), tmp_path / "notes.json"

    with marimo_edit(notebook, tmp_path / "state") as server:
        host = claimed(notebook, server, monkeypatch, tmp_path)
        for cell_id, code in CELLS.items():
            change(host, {"kind": "create_cell", "cell": {"id": cell_id, "code": code}})
        post(host, "runtime", None, method="PUT", ok=(200, 201, 202, 204))
        ran = settle(
            host, "runtime/runs", {"cells": [{"id": cell_id} for cell_id in CELLS]}
        )
        read = settle(host, "runtime/execute", {"code": READ.format(notes=str(notes))})

    for outcome, _media in (*ran.values(), *read.values()):
        assert isinstance(outcome, protocol.SucceededOutcome)
    [(_outcome, mounted)] = read.values()
    assert widget_model(ran["lens"][1]) == widget_model(mounted)
    assert json.loads(notes.read_text()) == ["Keep the refunds out"]
    assert record.read_bytes() == written
