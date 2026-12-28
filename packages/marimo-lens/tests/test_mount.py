from __future__ import annotations

import contextlib
import pathlib
import sys
import threading
from collections.abc import Callable, Generator, Iterator
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar

import ipywidgets
import marimo_lens
import pytest
from marimo._plugins.ui._core.ids import IDProvider
from marimo._plugins.ui._impl.anywidget.init import (
    CommLifecycleItem,
    init_marimo_widget,
)
from marimo._plugins.ui._impl.comm import MarimoComm
from marimo._runtime.cell_lifecycle_registry import CellLifecycleRegistry
from marimo._runtime.commands import DeleteCellCommand, ExecuteCellCommand
from marimo._runtime.dataflow import DirectedGraph
from marimo._runtime.runtime import Kernel, StartupCellCache
from marimo._runtime.virtual_file import read_virtual_file
from marimo._types.ids import CellId_t
from marimo._utils.http import HTTPException
from marimo_lens import Lens, LensError

from tests.support.browser import BrowserLens
from tests.support.factories import selection
from tests.support.kernel import FakeNotebook
from tests.support.marimo_runtime import NotebookKernel, notebook_kernel


def _running(notebook: FakeNotebook, cell_id: str | None) -> None:
    notebook.context.execution_context = (
        None if cell_id is None else SimpleNamespace(cell_id=cell_id)
    )


def test_mount_creates_the_runtime_lens_once(notebook: FakeNotebook) -> None:
    assert marimo_lens.mounted() is None

    lens = marimo_lens.mount()

    assert marimo_lens.mount() is lens
    assert marimo_lens.mounted() is lens
    assert marimo_lens.connect() is lens
    lens.close()


def test_closing_the_lens_unmounts_it(notebook: FakeNotebook) -> None:
    lens = marimo_lens.mount()
    lens.close()

    assert marimo_lens.mounted() is None
    replacement = marimo_lens.mount()
    assert replacement is not lens
    replacement.close()


def test_mount_outside_a_marimo_runtime_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marimo_lens._adapters.marimo_kernel import kernel
    from marimo_lens._compose import mount

    monkeypatch.setattr(mount, "current_runtime_scope", kernel.current_runtime_scope)

    with pytest.raises(LensError) as raised:
        marimo_lens.mount()

    assert raised.value.code == "lens_unavailable"
    assert marimo_lens.mounted() is None


def test_the_next_brief_follows_a_changed_policy(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    assert "Trace:" in lens.brief()

    _settings(tmp_path, '[tool.marimo-lens]\npolicy = { sections = ["dataflow"] }\n')
    marimo_lens.mount()

    assert "Trace:" not in lens.brief()
    assert "Upstream, nearest first" in lens.brief()
    lens.close()


def test_changed_settings_apply_in_place(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    before, comm, model = lens.synced_state(), lens.comm, lens._model_id

    _settings(tmp_path, '[tool.marimo-lens]\ndom_selector = "#report"\n')
    assert marimo_lens.mount() is lens

    assert (lens.dom_selector, lens._selector) == ("#report", "#report")
    assert lens.synced_state() == before
    assert (lens.comm, lens._model_id) == (comm, model)
    lens.close()


def test_mount_reports_invalid_file_settings(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[tool.marimo-lens]\nautoload = 1\n")

    with pytest.raises(LensError) as raised:
        marimo_lens.mount()

    assert raised.value.code == "settings_invalid"
    assert f"{pyproject}: [tool.marimo-lens] autoload" in str(raised.value)
    assert marimo_lens.mounted() is None


def _dispose(registry: Any, cell_id: str, *, deletion: bool) -> None:
    for item in registry.registry.pop(cell_id, set()):
        item.dispose(None, deletion)


@pytest.mark.parametrize("mode", ["run", "script", "test", None])
def test_automatic_lens_is_limited_to_the_editor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, mode: str | None
) -> None:
    notebook = FakeNotebook(monkeypatch, tmp_path / "sales.py", mode=str(mode))
    _running(notebook, "cell-data")
    notebook.set("cell-data", "import marimo as mo")

    assert marimo_lens.automatic_lens() is None


def test_automatic_lens_mounts_once_and_shows_again_in_its_cell(
    notebook: FakeNotebook,
) -> None:
    _running(notebook, "cell-data")
    lens = marimo_lens.automatic_lens()
    assert isinstance(lens, Lens)
    assert marimo_lens.mounted() is lens

    assert marimo_lens.automatic_lens() is lens
    _running(notebook, "cell-net")
    assert marimo_lens.automatic_lens() is None
    _running(notebook, "__scratch__")
    assert marimo_lens.automatic_lens() is None
    lens.close()


def test_a_mount_cell_takes_the_lens_from_the_import_cell(
    notebook: FakeNotebook,
) -> None:
    registry = notebook.context.cell_lifecycle_registry
    _running(notebook, "cell-data")
    lens = marimo_lens.automatic_lens()
    assert lens is not None
    _running(notebook, "cell-chart")
    assert marimo_lens.mount() is lens

    _running(notebook, "cell-data")
    assert marimo_lens.automatic_lens() is None

    _running(notebook, None)
    _dispose(registry, "cell-chart", deletion=True)
    _running(notebook, "cell-data")
    assert marimo_lens.automatic_lens() is lens
    lens.close()


@pytest.mark.parametrize("source", ["pyproject", "header"])
def test_autoload_off_mounts_nothing(
    notebook: FakeNotebook, tmp_path: pathlib.Path, source: str
) -> None:
    table = "[tool.marimo-lens]\nautoload = false\n"
    if source == "pyproject":
        (tmp_path / "pyproject.toml").write_text(table)
    else:
        (tmp_path / "sales.py").write_text(
            "# /// script\n"
            + "".join(f"# {line}\n" for line in table.splitlines())
            + "# ///\nimport marimo\n"
        )
    _running(notebook, "cell-data")

    assert marimo_lens.automatic_lens() is None
    assert marimo_lens.mounted() is None
    lens = marimo_lens.mount()
    assert marimo_lens.mounted() is lens
    lens.close()


def test_the_automatic_lens_carries_the_file_settings(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.marimo-lens]\nrecord = "session"\ndom_selector = "#report"\n'
    )
    _running(notebook, "cell-data")

    lens = marimo_lens.automatic_lens()

    assert lens is not None
    assert (lens._record, lens.dom_selector) == ({"keeps": "session"}, "#report")
    lens.close()


HIDDEN = "[tool.marimo-lens.editor]\nvisible = false\n"


def _settings(folder: pathlib.Path, table: str, *, source: str = "pyproject") -> None:
    if source == "pyproject":
        (folder / "pyproject.toml").write_text(table)
    else:
        (folder / "sales.py").write_text(
            "# /// script\n"
            + "".join(f"# {line}\n" for line in table.splitlines())
            + "# ///\nimport marimo\n"
        )


@pytest.mark.parametrize("source", ["pyproject", "header"])
def test_a_hidden_editor_lens_mounts_without_showing(
    notebook: FakeNotebook, tmp_path: pathlib.Path, source: str
) -> None:
    _settings(tmp_path, HIDDEN, source=source)
    _running(notebook, "cell-data")

    assert marimo_lens.automatic_lens() is None
    lens = marimo_lens.mounted()
    assert isinstance(lens, Lens)
    assert marimo_lens.connect() is lens

    assert marimo_lens.automatic_lens() is None
    _running(notebook, "cell-net")
    assert marimo_lens.automatic_lens() is None
    assert marimo_lens.mounted() is lens

    _running(notebook, "cell-chart")
    assert marimo_lens.mount() is lens
    lens.close()


def test_autoload_off_with_a_hidden_editor_mounts_nothing(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    _settings(
        tmp_path, "[tool.marimo-lens]\nautoload = false\n" + HIDDEN, source="header"
    )
    _running(notebook, "cell-data")

    assert marimo_lens.automatic_lens() is None
    assert marimo_lens.mounted() is None


def test_hiding_the_editor_lens_frees_its_import_cell(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    _running(notebook, "cell-data")
    lens = marimo_lens.automatic_lens()
    assert lens is not None

    _settings(tmp_path, HIDDEN, source="pyproject")
    assert marimo_lens.automatic_lens() is None
    assert marimo_lens.mounted() is lens

    _settings(
        tmp_path, "[tool.marimo-lens.editor]\nvisible = true\n", source="pyproject"
    )
    _running(notebook, "cell-net")
    assert marimo_lens.automatic_lens() is lens
    lens.close()


def test_mounted_never_creates_configures_or_shows_the_lens(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    _running(notebook, "cell-data")
    assert marimo_lens.mounted() is None
    assert marimo_lens.mounted() is None

    _running(notebook, None)
    lens = marimo_lens.mount()
    _settings(tmp_path, '[tool.marimo-lens]\ndom_selector = "#report"\n')
    _running(notebook, "cell-net")
    assert marimo_lens.mounted() is lens
    assert lens.dom_selector is None

    _running(notebook, "cell-data")
    assert marimo_lens.automatic_lens() is lens
    lens.close()


@pytest.fixture
def kernel(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> Iterator[Any]:
    """A notebook whose cells marimo's own kernel edits, deletes, and disposes."""

    notebook = FakeNotebook(
        monkeypatch,
        tmp_path / "notebook.py",
        {"imports": "import marimo_lens", "data": "value = 1"},
    )
    context = notebook.context
    registry = CellLifecycleRegistry()
    context.cell_lifecycle_registry = registry
    context.stream = None
    context.virtual_files_supported = False
    context.virtual_file_registry = SimpleNamespace(
        refcount=lambda name: 0, remove=lambda file: None
    )
    monkeypatch.setattr(
        "marimo._plugins.ui._impl.anywidget.init.get_context", lambda: context
    )
    monkeypatch.setattr(
        "marimo._plugins.ui._impl.comm.broadcast_notification", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        ipywidgets.Widget, "_widget_construction_callback", init_marimo_widget
    )
    # Inline assets keep anywidget's file watchers out of the lifecycle.
    monkeypatch.setattr(BrowserLens, "_esm", str(BrowserLens._esm))
    monkeypatch.setattr(BrowserLens, "_css", str(BrowserLens._css))
    # Keep native compilation, graph mutation, metadata, and disposal
    # ordering. Variable deletion and notifications have no consumers here.
    native: Any = object.__new__(Kernel)
    native._module = ModuleType("lens_mount_test")
    native.globals.update(context.globals)
    native.graph = DirectedGraph()
    native.cell_metadata = {}
    native._pending_execution_requests = {}
    native._planned = {}
    native._startup_cell_cache = StartupCellCache()
    native._last_variables_version = None
    native._last_variables = None
    native.errors = {}
    native.reactive_execution_mode = "autorun"
    native.module_registry = SimpleNamespace(
        missing_modules=lambda: set(), modules=lambda: set()
    )
    native.packages_callbacks = SimpleNamespace(
        should_update_script_metadata=lambda: False
    )
    native.autoreload_manager = SimpleNamespace(
        flag_if_imports_stale=lambda cell: None, forget_cell=lambda cell_id: None
    )
    native._delete_variables = lambda *args: None
    native._state_lock = threading.RLock()
    native.app_metadata = SimpleNamespace(agent_connection=object())
    context._kernel = native
    context.graph = native.graph
    context.globals = native.globals
    context.is_embedded = lambda: True
    context.state_registry = SimpleNamespace(lookup=lambda *args: None)
    monkeypatch.setattr("marimo._runtime.runtime.get_context", lambda: context)
    monkeypatch.setattr("marimo._runtime.runtime.get_mode", lambda: "edit")
    monkeypatch.setattr(
        "marimo._runtime.runtime.broadcast_notification", lambda *a: None
    )
    monkeypatch.setattr(
        "marimo._runtime.runtime.CellNotificationUtils.broadcast_error",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        "marimo._runtime.runtime.CellNotificationUtils.broadcast_output",
        lambda **kwargs: None,
    )

    def mutate(codes: dict[str, str], deleted: tuple[str, ...] = ()) -> None:
        # The host document takes the edit before the kernel runs it.
        for cell_id, code in codes.items():
            notebook.type(cell_id, code)
        for cell_id in deleted:
            notebook.remove(cell_id)
        native.mutate_graph(
            execution_requests=[
                ExecuteCellCommand(cell_id=CellId_t(cell_id), code=code)
                for cell_id, code in codes.items()
            ],
            deletion_requests=[
                DeleteCellCommand(cell_id=CellId_t(cell_id)) for cell_id in deleted
            ],
        )

    def running(cell_id: str | None) -> None:
        context.cell_id = cell_id
        _running(notebook, cell_id)
        if cell_id is not None:
            context.take_id = IDProvider(cell_id).take_id

    mutate(
        {
            "imports": "import marimo_lens",
            "data": "value = 1",
            "mount": "marimo_lens.mount()",
        }
    )
    yield SimpleNamespace(
        notebook=notebook, registry=registry, mutate=mutate, running=running
    )
    for cell_id in tuple(registry.registry):
        registry.dispose(cell_id, deletion=True)


def _mount_in(kernel: Any, cell_id: str) -> Lens:
    kernel.running(cell_id)
    try:
        return marimo_lens.mount()
    finally:
        kernel.running(None)


def _open(widget: Any) -> bool:
    return widget.comm is not None and not widget.comm._closed


def _comm_items(registry: CellLifecycleRegistry) -> list[object]:
    return [
        item
        for items in registry.registry.values()
        for item in items
        if isinstance(item, CommLifecycleItem)
    ]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda kernel: None, id="rerun"),
        pytest.param(
            lambda kernel: kernel.mutate({"data": "value = 2"}), id="upstream-edit"
        ),
        pytest.param(
            lambda kernel: kernel.mutate({"mount": "marimo_lens.mount()\n# edited"}),
            id="edit",
        ),
    ],
)
def test_the_lens_and_its_selections_outlive_its_cell(
    kernel: Any, change: Callable[[Any], None]
) -> None:
    kernel.running("mount")
    lens = BrowserLens()
    kernel.running(None)
    lens.put(selection(output_cell_id="data"))
    before, comm = lens.synced_state(), lens.comm
    assert comm is not None
    assert _comm_items(kernel.registry) == []

    change(kernel)
    kernel.registry.dispose(CellId_t("mount"), deletion=False)
    rerun = _mount_in(kernel, "mount")

    assert rerun is lens
    assert lens.comm is comm and not comm._closed
    assert _open(lens.layout)
    assert lens.synced_state() == before
    layout = lens.layout.comm
    lens.close()
    assert comm._closed
    assert layout is not None and layout._closed


def test_deleting_the_mount_cell_keeps_the_lens(kernel: Any) -> None:
    lens = _mount_in(kernel, "mount")

    kernel.mutate({}, deleted=("mount",))

    assert marimo_lens.mounted() is lens
    assert _open(lens)
    lens.close()


class _Opened:
    """Records the files under a folder that Python opens while it is watched."""

    watched: ClassVar[pathlib.Path | None] = None
    paths: ClassVar[list[pathlib.Path]] = []


def _audit(event: str, arguments: tuple[Any, ...]) -> None:
    folder = _Opened.watched
    if event == "open" and folder is not None and isinstance(arguments[0], str):
        path = pathlib.Path(arguments[0])
        if path.is_relative_to(folder):
            _Opened.paths.append(path)


sys.addaudithook(_audit)


@contextlib.contextmanager
def _opened(folder: pathlib.Path) -> Generator[list[pathlib.Path]]:
    _Opened.watched, _Opened.paths = folder, []
    try:
        yield _Opened.paths
    finally:
        _Opened.watched = None


def test_mount_reads_the_settings_again_once_a_file_changes(
    notebook: FakeNotebook, tmp_path: pathlib.Path
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[tool.marimo-lens]\nautoload = false\ndom_selector = "#report"\n'
    )
    (tmp_path / "sales.py").write_text("import marimo\n")
    _running(notebook, "cell-data")
    assert marimo_lens.automatic_lens() is None

    with _opened(tmp_path) as opened:
        assert marimo_lens.automatic_lens() is None
        _running(notebook, None)
        lens = marimo_lens.mount()
    assert opened == []
    assert lens.dom_selector == "#report"

    pyproject.write_text(
        '[tool.marimo-lens]\nautoload = false\ndom_selector = "#summary"\n'
    )
    with _opened(tmp_path) as opened:
        marimo_lens.mount()
    assert set(opened) == {pyproject, tmp_path / "sales.py"}
    assert lens.dom_selector == "#summary"
    lens.close()


@pytest.fixture
def editor(tmp_path: pathlib.Path) -> Iterator[NotebookKernel]:
    with notebook_kernel(tmp_path / "notebook.py") as kernel:
        yield kernel
        lens = marimo_lens.mounted()
        if lens is not None:
            lens.close()


def _shows(output: object, lens: Lens) -> bool:
    """Whether marimo shows `lens` in a cell's output."""

    return output is lens or (isinstance(output, tuple) and lens in output)


MOUNT = "from marimo_lens import mount as _mount\n_mount()"


@pytest.mark.parametrize("cells", [("first", "second"), ("second", "first")])
@pytest.mark.parametrize("deleted", ["first", "second"])
def test_two_mount_cells_agree_in_any_order(
    editor: NotebookKernel,
    tmp_path: pathlib.Path,
    cells: tuple[str, str],
    deleted: str,
) -> None:
    _settings(tmp_path, '[tool.marimo-lens]\ndom_selector = "#report"\n')
    for cell_id in cells:
        editor.run(**{cell_id: MOUNT})

    lens = marimo_lens.connect()
    assert lens.dom_selector == "#report"
    assert all(_shows(editor.output(cell_id), lens) for cell_id in cells)

    # The cell that stays still shows the Lens, so no import cell takes it.
    editor.delete(deleted)
    editor.run(imports="import marimo as mo")
    assert not _shows(editor.output("imports"), lens)

    [kept] = {*cells} - {deleted}
    editor.delete(kept)
    editor.run(imports="import marimo as mo")
    assert marimo_lens.connect() is lens
    assert _shows(editor.output("imports"), lens)


@pytest.mark.parametrize("shown_first", [True, False])
def test_an_import_cell_applies_changed_settings_to_the_mounted_lens(
    editor: NotebookKernel, tmp_path: pathlib.Path, shown_first: bool
) -> None:
    editor.run(imports="import marimo as mo", mount=MOUNT if shown_first else "")
    lens = marimo_lens.connect()
    assert lens.dom_selector is None

    _settings(tmp_path, '[tool.marimo-lens]\ndom_selector = "#report"\n')
    editor.run(imports="import marimo as mo")

    assert marimo_lens.connect() is lens
    assert lens.dom_selector == "#report"


def test_deleting_the_import_cell_lets_the_next_import_cell_show_the_lens(
    editor: NotebookKernel,
) -> None:
    editor.run(imports="import marimo as mo")
    lens = marimo_lens.connect()
    assert _shows(editor.output("imports"), lens)

    editor.delete("imports")
    editor.run(again="import marimo as mo")

    assert marimo_lens.connect() is lens
    assert _shows(editor.output("again"), lens)


def test_the_setup_cell_leaves_the_lens_to_a_cell_whose_output_shows(
    editor: NotebookKernel,
) -> None:
    editor.run(setup="import marimo as mo", chart="mo.md('Revenue')")

    # marimo's editor shows no output of its setup cell. Agents and hosts find
    # the Lens, and the next import cell shows it.
    lens = marimo_lens.connect()
    assert not _shows(editor.output("setup"), lens)

    editor.run(imports="import marimo")
    assert marimo_lens.connect() is lens
    assert _shows(editor.output("imports"), lens)
    editor.run(setup="import marimo as mo\nlimit = 5")
    assert marimo_lens.connect() is lens
    assert not _shows(editor.output("setup"), lens)
    editor.run(imports="import marimo")
    assert _shows(editor.output("imports"), lens)


def test_a_mount_in_the_setup_cell_leaves_the_lens_to_the_import_cell(
    editor: NotebookKernel,
) -> None:
    editor.run(setup=MOUNT, imports="import marimo as mo")

    lens = marimo_lens.connect()
    assert _shows(editor.output("imports"), lens)


def test_a_hidden_editor_lens_mounts_from_the_setup_cell(
    editor: NotebookKernel, tmp_path: pathlib.Path
) -> None:
    (tmp_path / "pyproject.toml").write_text(HIDDEN)

    editor.run(setup="import marimo as mo")

    # A host that shows the Lens outside the editor finds it.
    assert marimo_lens.mounted() is not None


def test_a_hidden_editor_lens_outlives_its_import_cell_and_shows_where_displayed(
    editor: NotebookKernel, tmp_path: pathlib.Path
) -> None:
    (tmp_path / "pyproject.toml").write_text(HIDDEN)
    editor.run(imports="import marimo as mo")
    lens = marimo_lens.connect()
    assert not _shows(editor.output("imports"), lens)

    editor.run(again="import marimo as mo")
    assert not _shows(editor.output("again"), lens)

    editor.run(view="import marimo_lens\nmarimo_lens.mounted()")
    assert _shows(editor.output("view"), lens)

    editor.delete("imports")
    editor.delete("view")
    editor.run(imports="import marimo as mo")
    assert marimo_lens.connect() is lens
    assert not _shows(editor.output("imports"), lens)


WIDGET_MODULE = pathlib.Path(marimo_lens.__file__).parent / "static" / "widget.js"

CELL_FILE = """import marimo as mo
import marimo._output.data.data as mo_data
note = mo_data.any_data(b"cell-owned", ext="txt").url"""


def _served(url: str) -> bytes:
    """What marimo's server answers for a virtual file `url`."""

    length, filename = url.removeprefix("./@file/").split("-", 1)
    return read_virtual_file(filename, int(length))


def test_a_hidden_editor_lens_serves_its_module_until_it_closes(
    editor: NotebookKernel, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # marimo's kernel process registers its widget formatter at launch.
    monkeypatch.setattr(
        ipywidgets.Widget, "_widget_construction_callback", init_marimo_widget
    )
    (tmp_path / "pyproject.toml").write_text(HIDDEN)
    editor.run(imports=CELL_FILE)
    lens = marimo_lens.connect()
    assert isinstance(lens.comm, MarimoComm) and lens.comm.esm_spec is not None
    module, note = lens.comm.esm_spec.url, editor.kernel.globals["note"]

    editor.run(imports=CELL_FILE)
    with pytest.raises(HTTPException):
        _served(note)
    editor.run(imports=f"{CELL_FILE}\n# edited")
    editor.delete("imports")
    editor.run(view="import marimo_lens\nmarimo_lens.mounted()")

    assert marimo_lens.connect() is lens
    assert _shows(editor.output("view"), lens)
    assert _served(module) == WIDGET_MODULE.read_bytes()
    lens.close()
    with pytest.raises(HTTPException):
        _served(module)


def test_a_published_editor_can_mount_without_agent_metadata(
    notebook: FakeNotebook, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _running(notebook, "cell-data")
    notebook.context._kernel.app_metadata.agent_connection = None
    monkeypatch.setattr("marimo_lens._compose.kernel.local_host", lambda: object())

    lens = marimo_lens.automatic_lens()

    assert lens is not None
    assert lens.record == tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    assert len(notebook.observers) == 1
    lens.close()
