from __future__ import annotations

import pathlib

import pytest
from marimo_lens import LensError
from marimo_lens._adapters.files.settings import file_settings
from marimo_lens._core.settings import Settings
from marimo_lens.evaluation import Policy


def _notebook(folder: pathlib.Path, header: str = "") -> pathlib.Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "notebook.py"
    script = (
        ""
        if not header
        else "# /// script\n"
        + "".join(f"# {line}\n" if line else "#\n" for line in header.splitlines())
        + "# ///\n"
    )
    path.write_text(f"{script}import marimo\napp = marimo.App()\n")
    return path


def test_a_notebook_without_a_file_takes_the_defaults() -> None:
    assert file_settings(None) == Settings(
        autoload=True,
        editor_visible=True,
        record="notebook",
        record_images=True,
        dom_selector=None,
        policy=Policy(),
    )


def test_the_nearest_pyproject_sets_the_notebook(tmp_path: pathlib.Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.marimo-lens]\n"
        "autoload = false\n"
        'dom_selector = "#report"\n'
        'record = "session"\n'
        "record_images = false\n"
        'policy = { sections = ["trace", "earlier"], budget = 2000 }\n'
        "\n"
        "[tool.marimo-lens.editor]\n"
        "visible = false\n"
    )

    settings = file_settings(_notebook(tmp_path / "analysis" / "q3"))

    assert settings == Settings(
        autoload=False,
        editor_visible=False,
        record="session",
        record_images=False,
        dom_selector="#report",
        policy=Policy(sections=("trace", "earlier"), budget=2_000),
    )


def test_the_first_pyproject_found_stops_the_search(tmp_path: pathlib.Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.marimo-lens]\nrecord = "session"\n')
    (tmp_path / "analysis").mkdir()
    (tmp_path / "analysis" / "pyproject.toml").write_text("[project]\nname = 'q3'\n")

    assert file_settings(_notebook(tmp_path / "analysis")).record == "notebook"


def test_the_script_header_overrides_the_pyproject_key_by_key(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.marimo-lens]\nrecord = "session"\ndom_selector = "#report"\n'
    )
    notebook = _notebook(
        tmp_path,
        '[tool.marimo]\nwidth = "medium"\n\n[tool.marimo-lens]\nrecord = "notebook"\n',
    )

    settings = file_settings(notebook)

    assert (settings.record, settings.dom_selector) == ("notebook", "#report")


@pytest.mark.parametrize(
    ("pyproject", "header", "autoload", "visible"),
    [
        ("", "[tool.marimo-lens.editor]\nvisible = false\n", True, False),
        ("[tool.marimo-lens.editor]\nvisible = false\n", "", True, False),
        (
            "[tool.marimo-lens.editor]\nvisible = false\n",
            "[tool.marimo-lens.editor]\nvisible = true\n",
            True,
            True,
        ),
        (
            "[tool.marimo-lens]\nautoload = false\n",
            "[tool.marimo-lens.editor]\nvisible = false\n",
            False,
            False,
        ),
        (
            "[tool.marimo-lens.editor]\nvisible = false\n",
            "[tool.marimo-lens]\nautoload = false\n[tool.marimo-lens.editor]\n",
            False,
            False,
        ),
    ],
    ids=[
        "header-hides",
        "pyproject-hides",
        "header-shows-again",
        "both-off",
        "empty-header-table-keeps-pyproject",
    ],
)
def test_autoload_and_editor_visibility_layer_independently(
    tmp_path: pathlib.Path, pyproject: str, header: str, autoload: bool, visible: bool
) -> None:
    if pyproject:
        (tmp_path / "pyproject.toml").write_text(pyproject)

    settings = file_settings(_notebook(tmp_path, header))

    assert (settings.autoload, settings.editor_visible) == (autoload, visible)


@pytest.mark.parametrize(
    ("table", "key", "detail"),
    [
        ("recrd = false", "recrd", "Unknown key"),
        ('autoload = "no"', "autoload", "true or false"),
        ("editor = false", "editor", "must be a table"),
        ("editor = { visible = 0 }", "editor.visible", "true or false"),
        ("editor = { hidden = true }", "editor.hidden", "Unknown key"),
        ("record = false", "record", 'must be "notebook" or "session"'),
        ('record = { keep = "session" }', "record", 'must be "notebook"'),
        ('record_images = "no"', "record_images", "true or false"),
        ("dom_selector = 3", "dom_selector", "must be a string"),
        ('dom_selector = " "', "dom_selector", "must not be empty"),
        ('dom_selector = "\\uFEFF"', "dom_selector", "nonblank valid Unicode"),
        (f'dom_selector = "{"x" * 1_025}"', "dom_selector", "at most 1,024"),
        ('policy = { sections = "trace" }', "policy", "sections is an array"),
        ('policy = { sections = ["summary"] }', "policy", "Unknown brief sections"),
        ("policy = { width = 80 }", "policy", "no field 'width'"),
    ],
)
def test_an_invalid_key_names_its_file_and_key(
    tmp_path: pathlib.Path, table: str, key: str, detail: str
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(f"[tool.marimo-lens]\n{table}\n")

    with pytest.raises(LensError) as raised:
        file_settings(_notebook(tmp_path))

    assert raised.value.code == "settings_invalid"
    assert f"{pyproject}: [tool.marimo-lens] {key}: " in str(raised.value)
    assert detail in str(raised.value)


@pytest.mark.parametrize(
    ("pyproject", "header", "detail"),
    [
        ("[tool.marimo-lens\n", "", "is not valid TOML"),
        ('[tool]\nmarimo-lens = "on"\n', "", "must be a table"),
        ("", "[tool.marimo-lens]\nrecord = [\n", "is not valid TOML"),
    ],
)
def test_an_unreadable_table_names_its_file(
    tmp_path: pathlib.Path, pyproject: str, header: str, detail: str
) -> None:
    if pyproject:
        (tmp_path / "pyproject.toml").write_text(pyproject)
    notebook = _notebook(tmp_path, header)

    with pytest.raises(LensError) as raised:
        file_settings(notebook)

    assert raised.value.code == "settings_invalid"
    source = str(tmp_path / "pyproject.toml") if pyproject else str(notebook)
    assert str(raised.value).startswith(f"settings_invalid: {source}")
    assert detail in str(raised.value)


def test_several_script_blocks_are_invalid(tmp_path: pathlib.Path) -> None:
    notebook = _notebook(tmp_path, '[tool.marimo-lens]\nrecord = "session"\n')
    notebook.write_text(
        "# /// script\n# dependencies = []\n# ///\n\n" + notebook.read_text()
    )

    with pytest.raises(LensError) as raised:
        file_settings(notebook)

    assert raised.value.code == "settings_invalid"
    assert "several script blocks" in str(raised.value)
