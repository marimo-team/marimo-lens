from __future__ import annotations

import pathlib
from types import SimpleNamespace

import marimo_lens
from marimo_lens._adapters.anywidget.protocol.messages import PROTOCOL_VERSION


def test_the_mounted_lens_renders_directly_in_marimo() -> None:
    from marimo._output.formatting import try_format

    lens = marimo_lens.mount()

    formatted = try_format(lens)

    assert formatted.mimetype == "text/html"
    assert "marimo-anywidget" in formatted.data
    lens.close()


def test_add_lens_cell_mounts_a_lens_that_connects() -> None:
    notebook: list[SimpleNamespace] = []

    class Cells:
        def find(self, substring: str) -> list[SimpleNamespace]:
            return [cell for cell in notebook if substring in cell.code]

    class Context:
        def __init__(self) -> None:
            self.code = ""
            self.hidden = False
            self.runs: list[str] = []
            self.cells = Cells()

        def create_cell(self, code: str, *, hide_code: bool) -> str:
            self.code = code
            self.hidden = hide_code
            notebook.append(SimpleNamespace(id="lens-cell", code=code, status="queued"))
            return "lens-cell"

        def run_cell(self, cell_id: str) -> None:
            self.runs.append(cell_id)

    context = Context()

    cell_id = marimo_lens.add_lens_cell(context)
    retry_context = Context()
    retry_cell_id = marimo_lens.add_lens_cell(retry_context)
    exec(context.code, {})  # noqa: S102 - execute the generated notebook cell

    assert cell_id == "lens-cell"
    assert retry_cell_id == cell_id
    assert context.hidden is True
    assert context.runs == ["lens-cell"]
    assert retry_context.runs == []
    assert len(notebook) == 1
    lens = marimo_lens.connect()
    lens._handle_custom_msg(
        {
            "protocol": "marimo-lens.event",
            "version": PROTOCOL_VERSION,
            "type": "output.capture.ready",
            "payload": {
                "viewId": "view-1",
                "documentId": "document:notebook",
                "documentPath": "/",
            },
        },
        [],
    )
    assert marimo_lens.add_lens_cell(Context()) == "lens-cell"
    lens.close()


def test_lens_loads_the_built_widget_assets() -> None:
    static_dir = pathlib.Path(__file__).parents[1] / "src" / "marimo_lens" / "static"
    lens = marimo_lens.mount()

    assert lens._esm == (static_dir / "widget.js").read_text(encoding="utf-8")
    assert lens._css == (static_dir / "widget.css").read_text(encoding="utf-8")
    lens.close()
