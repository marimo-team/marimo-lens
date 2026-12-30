"""What holds of a change's status whatever kind of statement it made."""

import ast

from hypothesis import assume, given
from hypothesis import strategies as st
from marimo_lens._compose.headless import HeadlessLens, headless

from tests.support.factories import cell, resolution, snapshot, status_of
from tests.support.strategies import assignments, cell_code, statement


def status(lens: HeadlessLens, request_id: str) -> str:
    row = next(row for row in lens.history() if row["id"] == request_id)
    return row["changes"][0]["status"]


def judged(before: str, after: str, now: str) -> str:
    line = resolution("chat", {"a": before}, {"a": after})
    cells = snapshot(cell("a", code=now))
    [row] = status_of([line], cells, kernel="a" * 16).history(None)
    return row["changes"][0]["status"]


def formatted(code: str) -> str:
    """The code as another formatter leaves it, with comments beside it."""

    return f"# note\n\n{ast.unparse(ast.parse(code))}  # end"


def differs(before: str, after: str) -> bool:
    return ast.dump(ast.parse(before)) != ast.dump(ast.parse(after))


@given(before=cell_code(), after=cell_code())
def test_unchanged_code_is_present_and_restored_code_is_removed(
    before: str, after: str
) -> None:
    assume(differs(before, after))

    assert judged(before, after, after) == "present"
    assert judged(before, after, before) == "removed"


@given(before=cell_code(), after=cell_code(), now=cell_code())
def test_formatting_never_changes_a_status(before: str, after: str, now: str) -> None:
    assume(differs(before, after))

    assert judged(before, after, formatted(now)) == judged(before, after, now)


@given(before=cell_code(), after=cell_code(), now=cell_code())
def test_a_broken_line_never_removes_a_change(
    before: str, after: str, now: str
) -> None:
    assume(differs(before, after))

    assert judged(before, after, f"{now}\nzz = (") == "unknown"


@given(before=cell_code(), data=st.data())
def test_an_edited_statement_is_never_present(before: str, data: st.DataObject) -> None:
    number, other = data.draw(
        st.lists(st.integers(10, 99), min_size=2, max_size=2, unique=True)
    )
    kind = data.draw(statement())
    after, now = (f"{before}\n{kind(value)}" for value in (number, other))

    assert judged(before, after, after) == "present"
    assert judged(before, after, now) != "present"


@given(added=assignments(), data=st.data())
def test_status_follows_added_statements_through_edits(
    added: list[str], data: st.DataObject
) -> None:
    before = "base = 1"
    lens = headless([("a", before)])
    ask = lens.select("a", "Add the columns")
    lens.notebook.edit("a", "\n".join([before, *added]))
    lens.resolve(ask, summary="Done.")
    reordered = data.draw(st.permutations([before, *added]))
    lens.notebook.edit(
        "a",
        "\n".join(s.replace(" = ", "=") + "  # column" for s in reordered),
        name="renamed",
    )
    assert status(lens, ask.id) == "present"
    lens.notebook.edit("a", before)
    assert status(lens, ask.id) == "removed"


@given(added=assignments(), data=st.data())
def test_reloaded_notebook_matches_unique_statements_under_a_new_cell_id(
    added: list[str], data: st.DataObject
) -> None:
    code = "\n".join(added)
    line = resolution("chat", {"old": "base = 1"}, {"old": code})
    moved = "\n".join(data.draw(st.permutations(added)))
    cells = snapshot(cell("old", code="unrelated = 0"), cell("new", code=moved))
    status = status_of([line], cells, kernel="b" * 16)
    [row] = status.history(None)
    [change] = row["changes"]
    assert (change["cellId"], change["status"]) == ("new", "present")
