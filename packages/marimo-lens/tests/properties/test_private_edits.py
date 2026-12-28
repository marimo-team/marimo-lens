"""Code typed where no recorded change lives reaches no record, whatever happens around it."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st
from marimo_lens._compose.headless import HeadlessLens, headless
from marimo_lens._core.ports import Cause

FILE = Cause(from_file=True)
CELLS = (
    ("load", "sales = [3, 1]"),
    ("net", "net = sum(sales)"),
    ("chart", "chart = net"),
)

# Requests change `net` alone, so `net` alone holds a recorded change. The
# other steps type a secret elsewhere or end what was open.
STEPS = st.lists(
    st.sampled_from(
        [
            "type",
            "delete",
            "add",
            "net",
            "run",
            "ask",
            "point",
            "leave",
            "drop",
            "restart",
        ]
    ),
    min_size=1,
    max_size=30,
)


def _play(lens: HeadlessLens, step: str, number: int) -> HeadlessLens:
    notebook, private = lens.notebook, f"key = 'secret-{number}'"
    match step:
        case "type":
            notebook.edit("load", private, cause=FILE)
        case "delete":
            notebook.edit("load", "sales = [3, 1]")
        case "add":
            notebook.edit(f"new-{number}", "")
            notebook.edit(f"new-{number}", private, cause=Cause(run=f"run-{number}"))
        case "net":
            notebook.edit("net", f"net = sum(sales) + {number}", cause=FILE)
        case "run":
            notebook.run()
        case "ask":
            request = lens.open_request("Halve it", cells=["net"])
            notebook.edit("net", f"net = sum(sales) / {number + 2}")
            lens.resolve(request, summary="Halved.")
        case "point":
            request = lens.select("load", "What is this?")
            lens.resolve(lens.requests[request.id], summary="It loads the sales.")
        case "leave":
            lens.select("load", "Hide it")
            notebook.edit("load", private)
            return lens.restart()
        case "drop":
            notebook.drop("disconnected")
            notebook.edit("load", private)
            notebook.edit("net", f"net = max(sales) + {number}")
            notebook.resume()
        case "restart":
            return lens.restart()
    return lens


@given(STEPS)
def test_code_typed_where_no_request_changed_reaches_no_record(
    steps: list[str],
) -> None:
    lens = headless(CELLS)
    for number, step in enumerate(steps):
        lens = _play(lens, step, number)
    lens = lens.restart()

    assert lens.journal is not None
    read = lens.journal.read()
    lines = "\n".join(line.model_dump_json() for line in read.entries())
    assert "secret" not in "\n".join((lines, *read.codes.values()))
    assert {change.cell_id for line in read.edits for change in line.changes} <= {"net"}
    if not read.resolved:
        assert read.edits == ()
