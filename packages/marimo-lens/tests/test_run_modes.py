"""What each marimo run mode mounts, and when it releases the Lens."""

from __future__ import annotations

import gc
import importlib.util
import json
import pathlib
import subprocess
import sys
import textwrap
import weakref
from typing import Any

import pytest
from marimo_lens import Lens
from marimo_lens._adapters.memory.journal import MemoryJournal

from tests.support import marimo_runtime
from tests.support.factories import png
from tests.support.marimo_runtime import NOTEBOOK, app_session, notebook_kernel

PACKAGE = pathlib.Path(__file__).parents[1]


def _released(lens: Lens) -> bool:
    """Whether the Lens closed its widget and the layout it owns, so ipywidgets dropped both."""

    gc.collect()
    return lens.comm is None and lens.layout.comm is None


def _load(notebook: pathlib.Path) -> Any:
    spec = importlib.util.spec_from_file_location(notebook.stem, notebook)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app


EDIT_KERNEL = """
import json, pathlib, sys
import marimo_lens
from tests.support.marimo_runtime import notebook_kernel

with notebook_kernel(pathlib.Path(sys.argv[1])) as kernel:
    kernel.run(data="value = 1")
    kernel.scratch(
        "from tests.support.browser import BrowserLens\\n"
        "from tests.support.factories import selection\\n"
        "BrowserLens().put("
        "selection(selection_id='s1', label='S1', output_cell_id='data'), commit=True)"
    )
    kernel.run(imports="import marimo as mo")
    print(json.dumps(marimo_lens.connect() in kernel.output("imports")))
"""


def test_an_editor_kernel_shows_the_lens_in_its_import_cell_and_ends_it_with_its_process(
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "notebook.py"

    ended = subprocess.run(
        [sys.executable, "-c", EDIT_KERNEL, str(notebook)],
        cwd=PACKAGE,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )

    assert json.loads(ended.stdout.splitlines()[-1]) is True
    [record] = tmp_path.glob("__marimo__/lens/*.jsonl")
    lines = [json.loads(line) for line in record.read_text().splitlines()]
    # The record holds the request open, so the next kernel lists it as interrupted.
    assert [line["schema"] for line in lines if line.get("request") == "s1"] == [
        "marimo-lens.opened/2"
    ]


RUN_PROBE = """import marimo_lens
from tests.support import marimo_runtime
mo
marimo_runtime.SEEN.append(marimo_lens.mounted())
marimo_runtime.SEEN.append(marimo_lens.mount())"""


def test_an_app_session_mounts_on_request_and_releases_the_lens_when_it_stops(
    tmp_path: pathlib.Path,
) -> None:
    marimo_runtime.SEEN.clear()

    app_session(tmp_path / "app.py", imports="import marimo as mo", probe=RUN_PROBE)

    [automatic, mounted] = marimo_runtime.SEEN
    marimo_runtime.SEEN.clear()
    assert automatic is None
    assert isinstance(mounted, Lens)
    assert _released(mounted)


VISIT = """import weakref

from tests.support import marimo_runtime
from tests.support.browser import BrowserLens
from tests.support.factories import png, selection

lens = BrowserLens()
for name in ("resolved", "open"):
    lens.put(
        selection(selection_id=name, note="A visitor's note", output_cell_id="visit"),
        image=png(),
    )
marimo_runtime.SEEN.append(weakref.ref(lens))
marimo_runtime.SEEN.extend(request.mark.image for request in lens.requests)
lens.resolve(lens.requests["resolved"], summary="Answered.")"""


def _journals() -> int:
    gc.collect()
    return sum(isinstance(held, MemoryJournal) for held in gc.get_objects())


def test_an_ended_app_session_keeps_none_of_its_visitors_notes_and_images(
    tmp_path: pathlib.Path,
) -> None:
    marimo_runtime.SEEN.clear()
    journals = _journals()

    app_session(tmp_path / "app.py", visit=VISIT)

    assert _journals() == journals
    [lens, *images] = marimo_runtime.SEEN
    marimo_runtime.SEEN.clear()
    assert isinstance(lens, weakref.ref)
    assert lens() is None
    # Only this list holds each image, as only it holds the one it adds here.
    images.append(png())
    assert len({sys.getrefcount(image) for image in images}) == 1
    assert len(images) == 3


SELECT = """from tests.support import marimo_runtime
from tests.support.browser import BrowserLens
from tests.support.factories import selection

lens = BrowserLens()
lens.put(selection(selection_id="s1", note="Drop refunds", output_cell_id="select"))
author, sent = lens.requests["s1"].author.name, str(lens.get_state())
lens.resolve(lens.requests["s1"], summary="Dropped.")
marimo_runtime.SEEN.extend([author, sent + str(lens.get_state())])
lens.close()"""


@pytest.mark.parametrize("mode", ["editor", "app"])
def test_only_the_editor_names_the_person_who_runs_marimo(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("[user]\n\tname = Olive Operator\n\temail = olive@x.io\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    marimo_runtime.SEEN.clear()

    if mode == "editor":
        with notebook_kernel(tmp_path / "notebook.py") as kernel:
            kernel.run(select=SELECT)
    else:
        app_session(tmp_path / "app.py", select=SELECT)

    [author, sent] = map(str, marimo_runtime.SEEN)
    marimo_runtime.SEEN.clear()
    # `sent` is every trait a browser that shows the Lens receives.
    assert "Drop refunds" in sent
    assert author == ("Olive Operator" if mode == "editor" else "Analyst")
    assert ("Olive Operator" in sent) is (mode == "editor")


EXPORTED = """import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo

    mo.md("Revenue by region")
    return


if __name__ == "__main__":
    app.run()
"""


def test_an_export_mounts_nothing(tmp_path: pathlib.Path) -> None:
    notebook = tmp_path / "report.py"
    notebook.write_text(EXPORTED)
    html = tmp_path / "report.html"

    subprocess.run(
        [
            sys.executable,
            "-m",
            "marimo",
            "export",
            "html",
            str(notebook),
            "-o",
            str(html),
            "--no-sandbox",
        ],
        capture_output=True,
        timeout=180,
        check=True,
    )

    page = html.read_text()
    assert "Revenue by region" in page
    # anywidget names each model by its class.
    assert f"{Lens.__module__}.{Lens.__qualname__}" not in page
    assert not (tmp_path / "__marimo__" / "lens").exists()


SCRIPT = """# /// script
# [tool.marimo-lens]
# dom_selector = "#report"
# ///

import marimo

app = marimo.App()


@app.cell
def _():
    import marimo_lens

    lens = marimo_lens.mount()
    again = marimo_lens.mount()
    return again, lens


if __name__ == "__main__":
    app.run()
"""


def test_a_script_run_mounts_one_lens_and_releases_it_when_the_run_ends(
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "script.py"
    notebook.write_text(SCRIPT)

    _outputs, defs = _load(notebook).run()

    lens = defs["lens"]
    assert isinstance(lens, Lens)
    assert defs["again"] is lens
    assert lens.dom_selector == "#report"
    assert _released(lens)


CHILD = """# /// script
# [tool.marimo-lens]
# dom_selector = "#child"
# ///

import marimo

app = marimo.App()


@app.cell
def _():
    import marimo_lens

    child_lens = marimo_lens.mount()
    return (child_lens,)
"""


EMBED = """from marimo._ast.load import load_app

embedded = await load_app({child!r}).embed()
child_lens = embedded.defs["child_lens"]
settings = lens.dom_selector"""

PARENT_MOUNT = """import marimo_lens

lens = marimo_lens.mount()"""

PARENT_SETTINGS = """# /// script
# [tool.marimo-lens]
# dom_selector = "#parent"
# ///

"""


def _script_parent(child: pathlib.Path) -> str:
    def cell(code: str, *, refs: str = "", returns: str, run: str = "def") -> str:
        body = textwrap.indent(code, "    ")
        return f"@app.cell\n{run} _({refs}):\n{body}\n    return {returns}\n\n\n"

    return (
        PARENT_SETTINGS
        + "import marimo\n\napp = marimo.App()\n\n\n"
        + cell(PARENT_MOUNT, returns="(lens,)")
        + cell(
            EMBED.format(child=str(child)),
            refs="lens",
            returns="child_lens, settings",
            run="async def",
        )
    )


@pytest.mark.parametrize("parent", ["script", "editor kernel"])
def test_an_embedded_app_shares_the_notebook_lens_and_its_settings(
    tmp_path: pathlib.Path, parent: str
) -> None:
    child = tmp_path / "child.py"
    child.write_text(CHILD)

    if parent == "script":
        notebook = tmp_path / "parent.py"
        notebook.write_text(_script_parent(child))
        _outputs, defs = _load(notebook).run()
    else:
        notebook = tmp_path / "parent.py"
        notebook.write_text(PARENT_SETTINGS + NOTEBOOK)
        with notebook_kernel(notebook) as kernel:
            kernel.run(lens=PARENT_MOUNT, embed=EMBED.format(child=str(child)))
            defs = dict(kernel.kernel.globals)
            defs["lens"].close()

    lens = defs["lens"]
    assert defs["child_lens"] is lens
    assert defs["settings"] == "#parent"
    assert _released(lens)
