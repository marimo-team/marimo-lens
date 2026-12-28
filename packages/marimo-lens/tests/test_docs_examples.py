"""The examples in the docs run as a reader copies them."""

from __future__ import annotations

import ast
import asyncio
import functools
import inspect
import pathlib
import re
import shlex
import subprocess
import sys
import textwrap
from types import SimpleNamespace
from typing import Any, Self

import marimo
import marimo._code_mode as code_mode
import marimo_lens
import pytest
from marimo._ast.cell import CellConfig
from marimo._ast.codegen import generate_filecontents
from marimo_lens import Author, LensError, evaluation, files
from marimo_lens.__main__ import main

from tests.support.browser import BrowserLens
from tests.support.factories import png, selection
from tests.support.files import SALES
from tests.support.kernel import FakeNotebook

ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"

NOTEBOOK_PAGES = [
    "custom-targets",
    "how-lens-works",
    "selections",
]
AGENT_PAGES = [
    "README.md",
    "docs/agent-connection.md",
    "docs/agents.md",
    "docs/api.md",
    "docs/reference/checks.md",
    "docs/reference/requests.md",
    "docs/troubleshooting.md",
    "packages/marimo-lens/README.md",
]


@functools.cache
def _api_page() -> str:
    generated = subprocess.run(
        [sys.executable, str(ROOT / "apps/docs/api.py")],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    page = (DOCS / "api.md").read_text(encoding="utf-8")
    include = "<!--@include: ../apps/docs/.vitepress/cache/api.md-->"
    assert include in page
    assert "### `Lens.resolve`" in generated
    return page.replace(include, generated)


def _blocks(page: pathlib.Path, info: str) -> list[tuple[int, str]]:
    """Each fenced block whose info string is `info`, with its line."""

    text = _api_page() if page == DOCS / "api.md" else page.read_text(encoding="utf-8")
    return [
        (text[: match.start()].count("\n") + 1, textwrap.dedent(match[2]))
        for match in re.finditer(
            rf"^ *(`{{3,}}){info}\n(.*?)^ *\1$", text, re.MULTILINE | re.DOTALL
        )
    ]


def test_the_two_readmes_differ_only_in_their_demo() -> None:
    repository, package = (
        (ROOT / page).read_text(encoding="utf-8").split("\n\n")
        for page in ("README.md", "packages/marimo-lens/README.md")
    )

    # GitHub plays the attached video, and PyPI shows a still image.
    [(video, still)] = [
        pair for pair in zip(repository, package, strict=True) if pair[0] != pair[1]
    ]
    assert video.startswith("https://github.com/user-attachments/")
    assert still.startswith("[![")


def _run_page(page: str, tmp_path: pathlib.Path, *cells: str) -> str:
    """Run the page's notebook cells, then `cells`, and return what they print."""

    codes = [
        code.rstrip()
        for _, code in _blocks(DOCS / f"{page}.md", r"python marimo[^\n]*")
    ]
    assert codes
    codes.extend(cells)
    notebook = tmp_path / "page.py"
    notebook.write_text(
        generate_filecontents(codes, ["_"] * len(codes), [CellConfig() for _ in codes]),
        encoding="utf-8",
    )

    result = subprocess.run(
        [sys.executable, str(notebook)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("page", NOTEBOOK_PAGES)
def test_a_pages_notebook_cells_run_as_a_script(
    page: str, tmp_path: pathlib.Path
) -> None:
    _run_page(page, tmp_path)


def test_the_brief_of_the_page_s_chart_protects_the_earlier_filter(
    tmp_path: pathlib.Path,
) -> None:
    brief = _run_page(
        "how-lens-works",
        tmp_path,
        """
_chart = next(
    _id
    for _id, _cell in get_context().graph.cells.items()
    if "trend_chart" in _cell.defs
)
[_reply] = lens.get_state("_requests")["_requests"]
print(_reply["summary"], _reply["receipt"])
print(lens.brief(lens.open_request("Fit all years", cells=[_chart])))
""",
    )

    assert brief.startswith("Filtered 2012 out of fit_years. {'cellId': ")
    assert '"Leave 2012 out of the fit. It is an outlier.": present on ' in brief
    assert "(upstream) (rule: ask before undoing it)" in brief


def test_the_command_line_page_shows_what_its_commands_print(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "sales.py").write_text(SALES.lstrip(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    page = (DOCS / "reference" / "cli.md").read_text(encoding="utf-8")
    shown = re.findall(
        r"^```bash\n(.*?)\n```\n\n```text\n(.*?)^```$", page, re.MULTILINE | re.DOTALL
    )
    commands = [(shlex.split(line.replace("\\\n", "")), text) for line, text in shown]
    outputs = {command[-1]: (command, text) for command, text in commands}

    # The history and check outputs show a record this notebook lacks.
    for last in ("0.42,0.31", "dataflow"):
        command, text = outputs[last]
        assert main(command[1:]) == 0
        assert capsys.readouterr().out == text


# What an example may meet on a notebook that lacks the state its page describes.
STATE = {
    "capture_pending",  # the first of the two calls cell_image() documents
    "request_not_found",  # a request the record would hold
    "undoes_mismatch",  # an undone change the notebook would show
}


class _Cells(dict[str, SimpleNamespace]):
    """Code mode's cells, where every name an example uses is a cell of the notebook."""

    def __missing__(self, name: str) -> SimpleNamespace:
        return self["Hbol"]

    def __iter__(self) -> Any:
        return iter(self.values())


class _Context(SimpleNamespace):
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def screenshot(self, *_: object, **__: object) -> bytes:
        return png()


@pytest.fixture
def scratchpad(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> dict[str, Any]:
    """The names a code-mode agent works with, on a notebook with open requests."""

    ids = ("Hbol", "MJUe", "BYtC", "rAqT", "mNwP")
    FakeNotebook(
        monkeypatch,
        tmp_path / "analysis.py",
        {cell_id: f"value_{index} = {index}" for index, cell_id in enumerate(ids)},
    )
    (tmp_path / "states").mkdir()
    charts = SALES.replace("revenue_chart", "region_chart")
    for name, code in {
        "sales.py": SALES,
        "states/r1-before.py": charts,
        "wars.py": charts.replace("chart(net)", "chart(net.west)"),
    }.items():
        (tmp_path / name).write_text(code, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    lens = BrowserLens()
    for index in (1, 2, 3):
        drawn = selection(
            selection_id=f"selection-{index}", label=f"S{index}", output_cell_id="Hbol"
        )
        lens.put(drawn, image=png(), commit=True)
        lens.brief(f"S{index}")
    ctx = _Context(
        cells=_Cells(
            {
                cell_id: SimpleNamespace(
                    id=cell_id, name=None, status="idle", errors=[], code="value = 1"
                )
                for cell_id in ids
            }
        ),
        create_cell=lambda *_, **__: "Hbol",
        edit_cell=lambda *_, **__: None,
        run_cell=lambda *_: None,
    )
    ctx.cells.find = lambda _marker: []  # type: ignore[attr-defined]
    monkeypatch.setattr(code_mode, "get_context", lambda: ctx)
    return {
        "Author": Author,
        "ctx": ctx,
        "cm": code_mode,
        "files": files,
        "evaluation": evaluation,
        "cut": evaluation.cut(lens, "S1"),
        "lens": lens,
        "marimo_lens": marimo_lens,
        "me": Author("Review agent"),
        "request": lens.requests["S1"],
    }


def _runs(code: str) -> bool:
    try:
        ast.parse(f"async def call():\n{textwrap.indent(code, '    ')}")
    except SyntaxError:
        return False
    return True


EXAMPLES = [
    pytest.param(code, id=f"{page}:{line}")
    for page in AGENT_PAGES
    for line, code in _blocks(ROOT / page, "python")
    if _runs(code)
]


@pytest.mark.parametrize("code", EXAMPLES)
def test_an_agents_example_makes_calls_lens_takes(
    scratchpad: dict[str, Any], code: str
) -> None:
    # A call assigns some of the names it was given, so they are its parameters.
    given = ", ".join(scratchpad)
    source = f"async def call({given}):\n{textwrap.indent(code, '    ')}"
    exec(source, scratchpad)  # noqa: S102 - Run the example the page shows.
    call = scratchpad.pop("call")
    scratchpad.pop("__builtins__")

    try:
        asyncio.run(call(**scratchpad))
    except LensError as error:
        assert error.code in STATE


def _signatures() -> list[tuple[str, str]]:
    """Each signature the API page shows, as `(called, parameters)`."""

    shown = [code.partition("(") for _, code in _blocks(DOCS / "api.md", "py")]
    assert shown
    return [(called, f"({rest.rstrip()}") for called, _, rest in shown]


@pytest.mark.parametrize(
    ("called", "parameters"), _signatures(), ids=lambda value: value.split("(")[0]
)
def test_the_api_page_shows_each_calls_parameters(called: str, parameters: str) -> None:
    owner, _, name = called.rpartition(".")
    holder = {"lens": marimo_lens.Lens, "files": files, "evaluation": evaluation}.get(
        owner, marimo_lens
    )
    actual = list(inspect.signature(getattr(holder, name)).parameters.values())
    if owner == "lens":
        actual = actual[1:]

    [shown] = ast.parse(f"def shown{parameters}: ...").body
    assert isinstance(shown, ast.FunctionDef)
    arguments = shown.args
    assert [item.arg for item in (*arguments.posonlyargs, *arguments.args)] == [
        item.name for item in actual if item.kind is item.POSITIONAL_OR_KEYWORD
    ]
    assert [item.arg for item in arguments.kwonlyargs] == [
        item.name for item in actual if item.kind is item.KEYWORD_ONLY
    ]
    defaults = len(arguments.defaults) + sum(map(bool, arguments.kw_defaults))
    assert defaults == sum(item.default is not item.empty for item in actual)


def test_the_record_pages_queries_read_a_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    notebook = FakeNotebook(
        monkeypatch, tmp_path / "analysis.py", {"net": "net = sales", "chart": "net"}
    )
    monkeypatch.chdir(tmp_path)
    lens = BrowserLens()
    lens.put(selection(output_cell_id="chart"), image=png(), commit=True)
    lens.brief("S1")
    notebook.set("net", "net = sales[sales.kind != 'refund']")
    lens.resolve("S1", summary="Dropped refunds.")

    requests, changes = (
        _query(code) for _, code in _blocks(DOCS / "reference" / "record.md", "python")
    )

    [row] = requests.rows(named=True)
    assert (row["label"], row["changed_cells"]) == ("S1", 1)
    assert (tmp_path / "__marimo__" / "lens" / row["image"]).is_file()
    [change] = changes.rows(named=True)
    assert (change["cell"], change["before"], change["after"]) == (
        "net",
        "net = sales",
        "net = sales[sales.kind != 'refund']",
    )


def _query(code: str) -> Any:
    names: dict[str, Any] = {"mo": marimo}
    exec(code, names)  # noqa: S102 - Run the query the page shows.
    return next(
        value
        for name, value in names.items()
        if name.startswith("_") and name.strip("_") != "builtins"
    )
