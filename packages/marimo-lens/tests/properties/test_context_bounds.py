from hypothesis import given
from hypothesis import strategies as st
from marimo_lens import Request
from marimo_lens._compose.headless import HeadlessLens, headless

from tests.support.strategies import NOTES, notebooks


@given(
    cells=notebooks(),
    notes=st.lists(NOTES, min_size=1, max_size=5),
)
def test_context_reads_are_bounded_and_repeatable(
    cells: list[tuple[str, str]], notes: list[str]
) -> None:
    lens = headless(cells)
    for i, note in enumerate(notes):
        cell_id, code = cells[i % len(cells)]
        ask = lens.select(cell_id, note)
        lens.notebook.edit(cell_id, code + f"\nitem{i} = {i}")
        lens.resolve(ask, summary="Done.")
    request = lens.select(cells[-1][0], "Inspect the totals")
    assert_context_bounds(lens, request)


@given(width=st.sampled_from([8, 24, 80]), note_size=st.integers(500, 3000))
def test_wide_graph_and_long_selections_share_their_own_read_budgets(
    width: int, note_size: int
) -> None:
    cells = [(f"c{i}", f"x{i} = {i}", f"column_{i}_" + "w" * 170) for i in range(width)]
    cells.append(
        ("total", "total = " + " + ".join(f"x{i}" for i in range(width)), "total")
    )
    lens = headless(cells)
    for i in range(10):
        lens.select(f"c{i % width}", "a" * note_size)
    request = lens.select("total", "Inspect all columns")
    assert_context_bounds(lens, request)


def assert_context_bounds(lens: HeadlessLens, request: Request) -> None:
    for read, limit in (
        (lambda: lens.brief(request), 4_000),
        (lambda: lens.dataflow(request), 16_000),
        (lens.text, 64_000),
    ):
        first = read()
        assert 0 < len(first) <= limit
        assert request.label and request.label in first
        assert first == read()
