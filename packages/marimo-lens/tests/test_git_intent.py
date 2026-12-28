"""git tells why a notebook's cells hold their code, commit by commit."""

from __future__ import annotations

import os
import pathlib
import subprocess

import pytest
from marimo_lens import Author
from marimo_lens._adapters.git.history import GitHistory
from marimo_lens._compose.headless import headless
from marimo_lens._core.ports import Cause, CellCode

from tests.contracts.intent import IntentContract, Known

NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def data():
    sales = [120, 95, -30]
    return (sales,)


@app.cell
def net(sales):
    total = sum(sales)
    net = total
    return (net,)


@app.cell
def chart(net):
    chart = net
    return
"""


def _git(
    root: pathlib.Path,
    *arguments: str,
    author: str = "Ana Smith",
    when: str = "2026-11-01T10:00:00+00:00",
) -> None:
    subprocess.run(
        ["git", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": author,
            "GIT_AUTHOR_EMAIL": "author@example.com",
            "GIT_COMMITTER_NAME": author,
            "GIT_COMMITTER_EMAIL": "author@example.com",
            "GIT_AUTHOR_DATE": when,
            "GIT_COMMITTER_DATE": when,
        },
    )


@pytest.fixture
def repository(tmp_path: pathlib.Path) -> pathlib.Path:
    """A notebook Ana committed, whose filter Bo changed, with a chart edit not yet committed."""

    notebook = tmp_path / "sales.py"
    notebook.write_text(NOTEBOOK)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "sales.py")
    _git(tmp_path, "commit", "-q", "-m", "Load the sales")
    notebook.write_text(NOTEBOOK.replace("net = total\n", "net = total - 30\n"))
    _git(
        tmp_path,
        "commit",
        "-q",
        "-am",
        "Drop the refunds",
        author="Bo Chen",
        when="2026-11-03T09:00:00+00:00",
    )
    notebook.write_text(
        notebook.read_text().replace("    chart = net\n", "    chart = net * 2\n")
    )
    return notebook


CELLS = [
    CellCode("data", "sales = [120, 95, -30]"),
    CellCode("net", "total = sum(sales)\nnet = total - 30"),
    CellCode("chart", "chart = net * 2"),
]


NAMES = {"data": "load_sales", "net": "net_sales", "chart": "bar_chart"}


def test_each_commit_that_wrote_a_cell_names_its_author_subject_and_lines(
    repository: pathlib.Path,
) -> None:
    found = GitHistory(lambda: repository).items(CELLS)

    assert [
        (item.cell_id, item.actor.name, item.text, item.lines) for item in found
    ] == [
        ("net", "Bo Chen", "Drop the refunds", (2, 2)),
        ("net", "Ana Smith", "Load the sales", (1, 1)),
        ("data", "Ana Smith", "Load the sales", None),
    ]
    assert {len(item.reference) for item in found} == {12}


def test_a_commit_keeps_the_characters_of_its_author_and_subject(
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "sales.py"
    notebook.write_text(NOTEBOOK)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "sales.py")
    _git(tmp_path, "commit", "-q", "-m", "Töltsd be: 売上", author="Íris Szőke")

    [item] = GitHistory(lambda: notebook).items(CELLS[:1])

    assert (item.actor.name, item.text) == ("Íris Szőke", "Töltsd be: 売上")


def test_a_notebook_outside_a_repository_has_no_items(
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "sales.py"
    notebook.write_text(NOTEBOOK)

    history = GitHistory(lambda: notebook)

    assert (history.revision(), list(history.items(CELLS))) == (None, [])


def test_a_commit_elsewhere_in_the_repository_changes_the_revision(
    repository: pathlib.Path,
) -> None:
    history = GitHistory(lambda: repository)
    before = history.revision()
    (repository.parent / "README.md").write_text("Sales\n")
    _git(repository.parent, "add", "README.md")
    _git(repository.parent, "commit", "-q", "-m", "Describe the sales")

    assert before is not None
    assert history.revision() not in (None, before)


class TestGitHistoryContract(IntentContract):
    @pytest.fixture
    def source(self, repository: pathlib.Path) -> Known:
        return GitHistory(lambda: repository), CELLS, {"data", "net"}


def test_the_brief_joins_git_and_the_lens_record_at_the_cells(
    repository: pathlib.Path,
) -> None:
    lens = headless(
        [(cell.id, cell.code, NAMES[cell.id]) for cell in CELLS],
        intent=(GitHistory(lambda: repository),),
    )
    first = lens.select("chart", "Why is the bar so short?")
    lens.notebook.edit(
        "chart",
        "chart = net * 3",
        cause=Cause(run="run-1"),
    )
    lens.resolve(
        lens.requests[first.id],
        summary="Tripled the bar so it reads at a glance.",
        author=Author("Claude", color="crimson"),
    )
    second = lens.select("chart", "Still short")

    brief = lens.brief(lens.requests[second.id])
    section = brief.split(
        "Who wrote these cells, from version control and the Lens record, "
        "the request's own cells first:\n"
    )[1].split("\n\n")[0]

    load, drop = (
        _hash(repository, "Load the sales"),
        _hash(repository, "Drop the refunds"),
    )
    assert section.splitlines() == [
        (
            '- `chart` (bar_chart): Claude "Tripled the bar so it reads at a glance." '
            "(Lens S1, 2026-11-08)"
        ),
        f'- `net` (net_sales) line 2: Bo Chen "Drop the refunds" (git {drop}, 2026-11-03)',
        f'- `net` (net_sales) line 1: Ana Smith "Load the sales" (git {load}, 2026-11-01)',
        f'- `data` (load_sales): Ana Smith "Load the sales" (git {load}, 2026-11-01)',
    ]
    assert [row["channel"] for row in lens.history(["net"], evidence=True)] == [
        "evidence",
        "evidence",
    ]


def _hash(repository: pathlib.Path, subject: str) -> str:
    return subprocess.run(
        ["git", "log", "--format=%h", "--abbrev=12", f"--grep={subject}"],
        cwd=repository.parent,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


SHAPES = """import marimo

app = marimo.App()


@app.function
def net_of(frame):
    return frame


@app.cell
def show(
    sales,
):
    y = 2
    x
    return


@app.cell
def _():
    x
    return
"""


def test_a_function_cell_and_a_one_line_cell_find_their_own_lines(
    tmp_path: pathlib.Path,
) -> None:
    notebook = tmp_path / "shapes.py"
    notebook.write_text(SHAPES)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "shapes.py")
    _git(tmp_path, "commit", "-q", "-m", "Shape the notebook")
    notebook.write_text(SHAPES.replace("    y = 2\n", "    y = 3\n"))
    _git(
        tmp_path,
        "commit",
        "-q",
        "-am",
        "Raise y",
        author="Bo Chen",
        when="2026-11-03T09:00:00+00:00",
    )

    found = GitHistory(lambda: notebook).items(
        [
            CellCode("net_of", "def net_of(frame):\n    return frame"),
            CellCode("show", "y = 3\nx"),
            CellCode("lone", "x"),
        ]
    )

    assert sorted((item.cell_id, item.text, item.lines) for item in found) == [
        ("lone", "Shape the notebook", None),
        ("net_of", "Shape the notebook", None),
        ("show", "Raise y", (1, 1)),
        ("show", "Shape the notebook", (2, 2)),
    ]


def test_a_character_python_reads_inside_a_line_keeps_each_line_s_author(
    tmp_path: pathlib.Path,
) -> None:
    code = 'label = "a\u2028b"\nx = 1'
    source = SHAPES.replace("    y = 2\n    x\n", '    label = "a\u2028b"\n    x = 1\n')
    notebook = tmp_path / "shapes.py"
    notebook.write_text(source.replace("x = 1", "x = 0"), encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "shapes.py")
    _git(tmp_path, "commit", "-q", "-m", "Shape the notebook")
    notebook.write_text(source, encoding="utf-8")
    _git(tmp_path, "commit", "-q", "-am", "Raise x", author="Bo Chen")

    found = GitHistory(lambda: notebook).items([CellCode("show", code)])

    assert sorted((item.text, item.lines) for item in found) == [
        ("Raise x", (2, 2)),
        ("Shape the notebook", (1, 1)),
    ]


LABELED = """import marimo

app = marimo.App()


@app.cell
def net(sales):
    total = sum(sales)
    net = total
    label = "net"
    return (net,)
"""


@pytest.fixture
def rewritten(tmp_path: pathlib.Path) -> pathlib.Path:
    """Ana wrote the cell, Bo filtered it for S1, and Cy replaced Bo's filter."""

    notebook = tmp_path / "net.py"
    notebook.write_text(LABELED)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "net.py")
    _git(tmp_path, "commit", "-q", "-m", "Load the sales")
    notebook.write_text(LABELED.replace("net = total\n", "net = total - 30\n"))
    _git(
        tmp_path,
        "commit",
        "-q",
        "-am",
        "Drop the refunds",
        "-m",
        "Lens-Request: S1",
        author="Bo Chen",
        when="2026-11-03T09:00:00+00:00",
    )
    notebook.write_text(LABELED.replace("net = total\n", "net = total - 25\n"))
    _git(
        tmp_path,
        "commit",
        "-q",
        "-am",
        "Refunds were 25",
        author="Cy Diaz",
        when="2026-11-05T09:00:00+00:00",
    )
    return notebook


NET = CellCode("net", 'total = sum(sales)\nnet = total - 25\nlabel = "net"')


def test_a_commit_whose_lines_are_gone_is_replaced_and_keeps_its_request(
    rewritten: pathlib.Path,
) -> None:
    found = GitHistory(lambda: rewritten).items([NET])

    assert {
        (item.actor.name, item.kind, item.lines, item.request) for item in found
    } == {
        ("Cy Diaz", "wrote", (2, 2), None),
        ("Bo Chen", "replaced", None, "S1"),
        ("Ana Smith", "wrote", (1, 1), None),
        ("Ana Smith", "wrote", (3, 3), None),
    }


def test_the_brief_joins_a_commit_to_the_request_its_trailer_names(
    rewritten: pathlib.Path,
) -> None:
    lens = headless([("net", NET.code, "net")], intent=(GitHistory(lambda: rewritten),))
    first = lens.select("net", "Refunds should not count")
    lens.notebook.edit("net", NET.code.replace("- 25", "- 30"))
    lens.resolve(lens.requests[first.id], summary="Dropped the refunds.")
    lens.notebook.edit("net", NET.code)
    second = lens.select("net", "Is 25 right?")

    brief = lens.brief(lens.requests[second.id])

    bo = _hash(rewritten, "Drop the refunds")
    assert f"(Lens S1, 2026-11-08, git {bo})" in brief
    assert "Bo Chen" not in brief
