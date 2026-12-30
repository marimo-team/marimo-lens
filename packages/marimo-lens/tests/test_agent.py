from __future__ import annotations

import os
import pathlib
import pydoc
import re
import subprocess
import sys
import threading
import traceback
from importlib import import_module
from importlib.metadata import distribution
from types import SimpleNamespace

import agent_plugins as ap
import marimo._code_mode as code_mode
import marimo_lens
import pytest
from marimo._runtime.cell_lifecycle_registry import CellLifecycleRegistry
from marimo_lens import LensError
from marimo_lens._adapters.marimo_kernel.reads import KernelReads

from tests.support.browser import BrowserLens
from tests.support.factories import png, selection, start_capture
from tests.support.kernel import no_ui_ids


class _RuntimeScope:
    pass


@pytest.fixture(autouse=True)
def _active_runtime(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    import marimo._runtime.context as context_module

    state = SimpleNamespace(
        context=SimpleNamespace(
            ui_element_registry=_RuntimeScope(),
            graph=SimpleNamespace(cells={}, lock=threading.Lock()),
            cell_lifecycle_registry=CellLifecycleRegistry(),
            take_id=no_ui_ids,
            execution_context=None,
        )
    )
    monkeypatch.setattr(context_module, "get_context", lambda: state.context)
    return state


def test_marimo_code_mode_loads_the_registered_lens_capability() -> None:
    [capability] = [
        entry_point
        for entry_point in distribution("marimo-lens").entry_points
        if entry_point.group == "marimo.agent.capability"
    ]

    assert (capability.name, capability.value) == ("lens", "marimo_lens._capability")
    assert capability.load() is import_module(code_mode.capabilities()["lens"])


def test_skill_resolves_the_packaged_lens_skill() -> None:
    skill = marimo_lens.skill()

    assert skill.path.name == "marimo-lens"
    assert (skill / "SKILL.md").is_file()
    assert (skill / "agents" / "openai.yaml").is_file()
    assert skill.file("references/workflow.md").is_file()
    assert skill.frontmatter.splitlines()[0] == "name: marimo-lens"


def test_capability_help_contains_every_line_of_the_core_skill() -> None:
    capability = import_module(code_mode.capabilities()["lens"])
    rendered = pydoc.plain(pydoc.render_doc(capability))

    assert all(
        line.strip() in rendered for line in marimo_lens.skill().body.splitlines()
    )


def test_capability_help_fits_the_external_provider_output_limit() -> None:
    capability = import_module(code_mode.capabilities()["lens"])
    # Python 3.11 indents blank lines too.
    rendered = re.sub(r"(?m)^$", " " * 4, pydoc.plain(pydoc.render_doc(capability)))

    # A host cuts help() at 10,000 characters, which leaves 300 for the install
    # path the text ends with.
    path = capability.__file__
    assert path is not None
    assert len(rendered) - len(path) < 9_700


def test_capability_help_reads_the_installed_skill_on_each_retrieval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capability = import_module(code_mode.capabilities()["lens"])
    reads: list[str] = []

    def locate(distribution_name: str) -> SimpleNamespace:
        reads.append(distribution_name)
        return SimpleNamespace(
            skill=lambda _name: SimpleNamespace(
                body=f"Installed Lens skill {len(reads)}"
            )
        )

    monkeypatch.setattr(ap, "locate", locate)
    first = pydoc.plain(pydoc.render_doc(capability))
    assert reads == ["marimo-lens"]
    assert "Installed Lens skill 1" in first
    second = pydoc.plain(pydoc.render_doc(capability))
    assert reads == ["marimo-lens", "marimo-lens"]
    assert "Installed Lens skill 2" in second


def test_capability_help_carries_the_skill_through_a_windows_code_page() -> None:
    # A Windows kernel whose output is redirected reports the locale code page,
    # and pydoc's help() escapes characters that code page cannot encode.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib\n"
                "import marimo._code_mode as cm\n"
                "help(importlib.import_module(cm.capabilities()['lens']))"
            ),
        ],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=True,
    )
    help_text = result.stdout.decode("cp1252")

    skill_lines = [
        line.strip() for line in marimo_lens.skill().body.splitlines() if line.strip()
    ]
    assert [line for line in skill_lines if line not in help_text] == []


def test_package_import_defers_reading_agent_resources() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import agent_plugins as ap\n"
                "read, locate = ap.read, ap.locate\n"
                "def unavailable(*args, **kwargs):\n"
                "    raise AssertionError('Unexpected resource access')\n"
                "ap.read = ap.locate = unavailable\n"
                "from importlib import import_module\n"
                "from importlib.metadata import distribution\n"
                "import marimo._code_mode as cm\n"
                "import marimo_lens\n"
                "assert callable(marimo_lens.connect)\n"
                "module_name = cm.capabilities()['lens']\n"
                "capability = next(\n"
                "    entry for entry in distribution('marimo-lens').entry_points\n"
                "    if entry.group == 'marimo.agent.capability' and entry.name == 'lens'\n"
                ").load()\n"
                "assert capability is import_module(module_name)\n"
                "ap.read, ap.locate = read, locate\n"
                "skill = marimo_lens.skill()\n"
                "assert skill.body.strip() in capability.__doc__\n"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def _code_mode_context(
    cells: list[SimpleNamespace], created: list[str], runs: list[str]
) -> SimpleNamespace:
    def create_cell(code: str, **_kwargs: object) -> str:
        created.append(code)
        return "lens-cell"

    return SimpleNamespace(
        cells=SimpleNamespace(find=lambda _marker: cells),
        create_cell=create_cell,
        run_cell=runs.append,
    )


def test_add_lens_cell_requires_a_code_mode_context() -> None:
    with pytest.raises(TypeError, match="ctx must be a live marimo code-mode context"):
        marimo_lens.add_lens_cell(SimpleNamespace())


def test_add_lens_cell_refuses_several_agent_managed_cells() -> None:
    context = _code_mode_context(
        [SimpleNamespace(id="lens-1"), SimpleNamespace(id="lens-2")], [], []
    )

    with pytest.raises(LensError) as raised:
        marimo_lens.add_lens_cell(context)

    assert raised.value.code == "lens_cell_exists"


@pytest.mark.parametrize(
    ("status", "runs"),
    [
        ("stale", ["lens-1"]),
        ("exception", ["lens-1"]),
        ("idle", ["lens-1"]),
        ("queued", []),
        ("running", []),
        ("disabled", []),
    ],
)
def test_add_lens_cell_runs_its_cell_while_no_lens_is_mounted(
    status: str, runs: list[str]
) -> None:
    created: list[str] = []
    queued: list[str] = []
    context = _code_mode_context(
        [SimpleNamespace(id="lens-1", status=status, code=LENS_CELL)],
        created,
        queued,
    )

    assert marimo_lens.add_lens_cell(context) == "lens-1"
    assert (created, queued) == ([], runs)


def test_add_lens_cell_queues_nothing_while_a_lens_is_mounted() -> None:
    lens = BrowserLens()
    created: list[str] = []
    queued: list[str] = []
    cell = SimpleNamespace(id="lens-1", status="idle", code=LENS_CELL)

    assert marimo_lens.add_lens_cell(_code_mode_context([cell], created, queued)) == (
        "lens-1"
    )
    assert marimo_lens.add_lens_cell(_code_mode_context([], created, queued)) is None
    assert (created, queued) == ([], [])
    lens.close()


def test_add_lens_cell_names_the_cell_that_shows_the_mounted_lens(
    _active_runtime: SimpleNamespace,
) -> None:
    _active_runtime.context.graph.cells["Hbol"] = SimpleNamespace(code="")
    _active_runtime.context.execution_context = SimpleNamespace(cell_id="Hbol")
    lens = marimo_lens.mount()
    _active_runtime.context.execution_context = None

    assert marimo_lens.add_lens_cell(_code_mode_context([], [], [])) == "Hbol"
    lens.close()


def test_add_lens_cell_writes_a_cell_that_mounts_with_the_file_settings(
    _active_runtime: SimpleNamespace, tmp_path: pathlib.Path
) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text("import marimo\n")
    (tmp_path / "pyproject.toml").write_text('[tool.marimo-lens]\nrecord = "session"\n')
    _active_runtime.context.filename = str(notebook)
    created: list[str] = []
    runs: list[str] = []

    cell_id = marimo_lens.add_lens_cell(_code_mode_context([], created, runs))

    [code] = created
    assert (cell_id, runs) == ("lens-cell", ["lens-cell"])
    assert code == LENS_CELL
    exec(code, {})  # noqa: S102 - execute the generated notebook cell
    lens = marimo_lens.connect()
    assert lens._record == {"keeps": "session"}
    lens.close()


LENS_CELL = """# marimo-lens: agent-managed Lens cell
from marimo_lens import mount as _mount

_mount()
"""


def test_connect_returns_the_mounted_lens() -> None:
    lens = BrowserLens()

    assert marimo_lens.connect() is lens
    assert marimo_lens.connect() is lens
    lens.close()


def test_connect_returns_a_lens_before_its_browser_view_renders() -> None:
    lens = BrowserLens(displayed=False)

    assert marimo_lens.connect() is lens
    lens.close()


def test_connect_returns_the_next_lens_after_the_mounted_one_closes() -> None:
    lens = BrowserLens()
    lens.close()

    with pytest.raises(LensError) as raised:
        marimo_lens.connect()
    assert raised.value.code == "lens_unavailable"

    replacement = BrowserLens()
    assert marimo_lens.connect() is replacement
    replacement.close()


def test_unavailable_connection_reports_its_code_in_the_traceback() -> None:
    with pytest.raises(LensError) as raised:
        marimo_lens.connect()

    assert traceback.format_exception_only(raised.value)[-1].startswith(
        "marimo_lens.LensError: lens_unavailable: "
    )
    assert "add_lens_cell(ctx)" in str(raised.value)


def test_connect_outside_a_kernel_points_to_notebook_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import marimo._runtime.context as context_module
    from marimo._runtime.context.types import ContextNotInitializedError
    from marimo_lens._adapters.marimo_kernel import kernel
    from marimo_lens._compose import mount

    def no_context() -> object:
        raise ContextNotInitializedError

    monkeypatch.setattr(context_module, "get_context", no_context)
    monkeypatch.setattr(mount, "current_runtime_scope", kernel.current_runtime_scope)

    with pytest.raises(LensError) as raised:
        marimo_lens.connect()

    assert raised.value.code == "lens_unavailable"
    assert "marimo_lens.files.read()" in str(raised.value)


def test_connect_scopes_lenses_by_ui_registry(
    _active_runtime: SimpleNamespace,
) -> None:
    first_scope = _RuntimeScope()
    second_scope = _RuntimeScope()
    _active_runtime.context = SimpleNamespace(ui_element_registry=first_scope)
    first = BrowserLens()
    _active_runtime.context = SimpleNamespace(ui_element_registry=second_scope)
    second = BrowserLens()

    assert marimo_lens.connect() is second
    _active_runtime.context = SimpleNamespace(ui_element_registry=first_scope)
    assert marimo_lens.connect() is first
    first.close()
    second.close()


def test_connected_lens_drives_brief_reveal_capture_and_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(KernelReads, "cell_status", lambda _self, _cell_id: "available")
    lens = BrowserLens()
    data = png()
    lens.put(selection(), image=data)
    connected = marimo_lens.connect()

    assert connected.marks["S1"].image == data
    connected.brief("S1")
    started = lens.sent[-1][0]["payload"]
    connected.reveal("cell-view", duration_ms=8_000, label="Updated", message="Done.")
    revealed = lens.sent[-1][0]["payload"]
    start_capture(connected, "cell-view")
    capture = lens.sent[-1][0]
    connected.resolve(connected.requests["S1"], summary="Grouped by region.")

    assert started["address"]["selectionId"] == "selection-1"
    assert revealed["durationMs"] == 8_000
    assert revealed["steps"] == [
        {
            "address": {"kind": "cell", "cellId": "cell-view"},
            "label": "Updated",
            "message": "Done.",
        }
    ]
    assert (capture["type"], capture["payload"]) == (
        "output.capture",
        {"viewId": "view-1", "outputCellId": "cell-view"},
    )
    assert connected.requests == ()
    [reply] = lens.synced_requests()
    assert reply["opening"] == started["activityId"]
    assert (reply["state"], reply["summary"]) == ("replied", "Grouped by region.")
    lens.close()


def test_browser_state_cannot_replace_the_lens_agent_routing() -> None:
    lens = BrowserLens()
    canonical = lens.get_state("_agents")["_agents"]
    lens.set_state(
        {
            "_agents": {
                "messaging": True,
                "agents": [{"id": "browser-agent", "name": "Browser agent"}],
                "recipient": "browser-agent",
                "chosen": "browser-agent",
                "deliveries": {},
                "pair": None,
            }
        }
    )
    assert lens.get_state("_agents")["_agents"] == canonical
