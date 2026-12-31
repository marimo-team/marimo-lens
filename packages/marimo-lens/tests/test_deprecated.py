"""Code written for marimo-lens 0.2.x runs, and its warning says what to write instead."""

from __future__ import annotations

import itertools
import pathlib
import subprocess
import sys
import tomllib
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, get_args

import marimo_lens
import pytest
from marimo_lens._compose.deprecated import Record

from tests.support.browser import BrowserLens
from tests.support.factories import png, record_lines, selection
from tests.support.kernel import FakeNotebook

# The names that 0.2.x exported and `__all__` leaves out.
PACKAGE: Any = marimo_lens


def _settings(folder: pathlib.Path, table: str) -> None:
    (folder / "pyproject.toml").write_text(f"[tool.marimo-lens]\n{table}\n")


def _running(notebook: FakeNotebook, cell_id: str) -> None:
    notebook.context.execution_context = SimpleNamespace(cell_id=cell_id)


def _warned(call: Callable[[], Any]) -> tuple[Any, str]:
    """What `call` returns, and the text of its one warning, which points at this file."""

    with pytest.warns(FutureWarning) as caught:
        value = call()
    [warning] = caught
    assert warning.filename == __file__
    message = str(warning.message)
    # marimo's console does not wrap, and Python prints the file path first.
    assert message.startswith("\n")
    assert all(len(line) <= 80 for line in message.splitlines())
    return value, message


def _table(message: str) -> dict[str, Any]:
    """The `[tool.marimo-lens]` table a warning tells the reader to add."""

    _before, _header, rest = message.partition("\n[tool.marimo-lens]\n")
    lines = itertools.takewhile(lambda line: " = " in line, rest.splitlines())
    return tomllib.loads("\n".join(lines))


@pytest.mark.parametrize(
    ("setting", "writes"), [("notebook", True), ("session", False)]
)
def test_lens_returns_the_mounted_lens_and_says_whether_it_writes_files(
    notebook: FakeNotebook, tmp_path: pathlib.Path, setting: str, writes: bool
) -> None:
    _settings(tmp_path, f'record = "{setting}"')

    lens, message = _warned(lambda: marimo_lens.Lens())

    assert marimo_lens.connect() is lens
    assert message.startswith(
        "\nmarimo_lens.Lens() is deprecated.\nmarimo-lens 0.4.0 removes it.\n"
        "Call marimo_lens.mount() instead."
    )
    assert ('set record = "session"' in message) is writes
    comm = lens.comm
    assert _warned(lambda: marimo_lens.Lens())[0] is lens
    assert lens.comm is comm


@pytest.mark.parametrize(
    ("files", "record", "table"),
    [
        ("notebook", True, {}),
        ("notebook", False, {"record": "session"}),
        ("notebook", {"keep": "session", "images": True}, {"record": "session"}),
        ("notebook", {"images": False, "history": False}, {"record_images": False}),
        (
            "notebook",
            Record(keep="session", images=False),
            {"record": "session", "record_images": False},
        ),
        ("session", True, {"record": "notebook"}),
        ("session", False, {}),
    ],
)
def test_each_form_of_record_applies_and_names_what_the_files_lack(
    notebook: FakeNotebook,
    tmp_path: pathlib.Path,
    files: str,
    record: Any,
    table: dict[str, Any],
) -> None:
    _settings(tmp_path, f'record = "{files}"')

    lens, message = _warned(lambda: marimo_lens.Lens(record=record))

    assert _table(message) == table
    assert lens._record["keeps"] == table.get("record", files)


@pytest.mark.parametrize(
    "arguments",
    [{"record": {"keep": "disk"}}, {"record": {"images": 1}}, {"dom_selector": " "}],
)
def test_an_invalid_argument_mounts_nothing(
    notebook: FakeNotebook, arguments: dict[str, Any]
) -> None:
    with pytest.raises(marimo_lens.LensError, match=r"marimo_lens\.Lens\(\)"):
        marimo_lens.Lens(**arguments)

    assert marimo_lens.mounted() is None


@pytest.mark.parametrize(
    ("table", "record"), [("", {"images": False}), ("record_images = false", True)]
)
def test_a_record_without_images_writes_no_png(
    notebook: FakeNotebook, tmp_path: pathlib.Path, table: str, record: Any
) -> None:
    _settings(tmp_path, table)
    lens = BrowserLens()
    _warned(lambda: marimo_lens.Lens(record=record))

    lens.put(selection(output_cell_id="cell-chart"), image=png(), commit=True)
    lens.resolve(lens.requests["selection-1"], summary="Done.")

    [line] = record_lines(tmp_path / "sales.py")
    assert line["trace"]["image"] is None


def test_arguments_hold_over_the_files_until_the_cell_is_edited(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    _settings(tmp_path, 'dom_selector = "#file"')
    _running(notebook, "cell-chart")
    _warned(lambda: marimo_lens.Lens(dom_selector="#first-run"))
    lens, message = _warned(lambda: marimo_lens.Lens(dom_selector=' #a["b"] '))
    assert _table(message) == {"dom_selector": ' #a["b"] '}

    _running(notebook, "cell-data")
    for mount in (marimo_lens.mount, marimo_lens.automatic_lens):
        mount()
        assert lens.dom_selector == '#a["b"]'

    # marimo disposes a cell's items when the analyst edits it.
    for item in notebook.context.cell_lifecycle_registry.registry.pop("cell-chart"):
        item.dispose(None, True)
    marimo_lens.mount()

    assert lens.dom_selector == "#file"


def test_an_old_import_warns_once_at_its_line_and_current_ones_never(
    tmp_path: pathlib.Path,
) -> None:
    script = tmp_path / "script.py"
    script.write_text(
        "from marimo_lens import *\nimport marimo_lens.agent\n"
        "from marimo_lens import Record\n"
    )

    ran = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, check=True
    )

    assert ran.stderr.count("Warning") == 1
    assert f"{script}:3: FutureWarning: \nmarimo_lens.Record is" in ran.stderr


def test_notebook_lens_returns_the_mounted_lens(notebook: FakeNotebook) -> None:
    found, message = _warned(lambda: PACKAGE.notebook_lens())
    assert found is None
    assert "Call marimo_lens.mounted() instead." in message

    lens = marimo_lens.mount()

    assert _warned(lambda: PACKAGE.notebook_lens())[0] is lens


@pytest.mark.parametrize(
    "name",
    ["Diagnostic", "RecordedChange", "RecordedImage", "RecordedRequest", "RevealStep"],
)
def test_a_type_that_moved_names_its_new_import(name: str) -> None:
    found, message = _warned(lambda: getattr(PACKAGE, name))

    assert found is getattr(marimo_lens.types, name)
    assert f"\nfrom marimo_lens.types import {name}" in message


@pytest.mark.parametrize(
    "name",
    [
        "ActivityHandle",
        "CellReference",
        "ChatRequestReference",
        "LensContext",
        "LensReferences",
        "NotebookReference",
        "RequestReference",
        "SelectionReference",
        "SelectionTargetReference",
    ],
)
def test_a_type_without_a_successor_works_in_annotations_alone(name: str) -> None:
    found, message = _warned(lambda: getattr(PACKAGE, name))

    assert get_args(found | None) == (found, type(None))
    assert "No type replaces it" in message
    with pytest.raises(TypeError):
        found()


def test_the_agent_module_calls_the_current_functions(notebook: FakeNotebook) -> None:
    agent = marimo_lens.agent
    assert _warned(lambda: agent.discover(notebook.context))[0] == ()
    created: list[str] = []
    context = SimpleNamespace(
        cells=SimpleNamespace(find=lambda _marker: []),
        create_cell=lambda code, **_keywords: created.append(code) or "lens-cell",
        run_cell=lambda _cell_id: None,
    )

    cell_id, message = _warned(
        lambda: agent.add_lens_cell(context, record={"keep": "session"})
    )

    assert cell_id == "lens-cell"
    assert len(created) == 1
    assert _table(message) == {"record": "session"}
    lens = marimo_lens.mount()
    assert lens._record == {"keeps": "session"}
    assert _warned(lambda: agent.connect(notebook.context))[0] is lens
    assert _warned(lambda: agent.discover())[0] == (lens,)
    assert _warned(lambda: agent.skill())[0].body == marimo_lens.skill().body
    assert _warned(lambda: agent.plugin())[0].manifest.name == "marimo-lens"


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("context", r"lens\.brief\(\)"),
        ("start_activity", r"lens\.brief\(\)"),
        ("stop_activity", r"lens\.resolve\(\)"),
        ("identity", r"marimo_lens\.connect\(\)"),
        ("lense", "has no attribute 'lense'"),
    ],
)
def test_a_removed_lens_member_names_its_replacement(
    notebook: FakeNotebook, name: str, message: str
) -> None:
    with pytest.raises(AttributeError, match=message):
        getattr(marimo_lens.mount(), name)


def test_an_unknown_package_name_is_an_attribute_error() -> None:
    with pytest.raises(AttributeError, match="has no attribute 'lense'"):
        _ = PACKAGE.lense
