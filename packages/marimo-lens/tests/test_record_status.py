from __future__ import annotations

import json
import pathlib
from collections.abc import Sequence
from typing import Any, cast

import pytest
from marimo_lens import Request
from marimo_lens._core.record.cells import CodeTable
from marimo_lens._core.record.lines import (
    READ_SCHEMA,
    ReadLine,
    RecordActor,
    ResolvedLine,
    Written,
)
from marimo_lens._core.record.status.rows import RecordStatus
from marimo_lens.types import Cell, RecordedChange, RecordedEdit, RecordedRequest

from tests.support.browser import BrowserLens
from tests.support.factories import (
    cell,
    resolution,
    selection,
    snapshot,
    status_of,
)
from tests.support.kernel import SALES as BASE
from tests.support.kernel import CodeModeCell, FakeNotebook

SALES = {**BASE, "cell-table": "table(sales)"}


class Session:
    """An analyst and an agent working through Lens on one notebook.

    The agent resolves requests and reads history in code-mode calls.
    """

    def __init__(self, notebook: FakeNotebook) -> None:
        self.notebook = notebook
        self.lens = BrowserLens()
        self._count = 0

    def request(self, note: str, *, on: str = "cell-chart") -> str:
        self._count += 1
        selection_id = f"selection-{self._count}"
        self.lens.put(
            selection(
                selection_id=selection_id,
                label=f"S{self._count}",
                note=note,
                output_cell_id=on,
            )
        )
        return selection_id

    def resolve(self, selection_id: str) -> None:
        self.lens.resolve(self.lens.requests[selection_id], summary="Done.")

    def change(
        self, note: str, cell_id: str, code: str, *, on: str = "cell-chart"
    ) -> str:
        selection_id = self.request(note, on=on)
        self.notebook.set(cell_id, code)
        self.resolve(selection_id)
        return selection_id

    def history(
        self, target: Request | Cell | Sequence[Cell] | None = None
    ) -> list[RecordedRequest | RecordedEdit]:
        return self.lens.history(target)

    def changes(self, selection_id: str) -> list[RecordedChange]:
        row = next(row for row in self.history() if row["id"] == selection_id)
        return row["changes"]


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> Session:
    return Session(FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES)))


REFUNDS = 'net = sales[(sales.amount > 0) & (sales.kind != "refund")]'


def test_a_change_that_stays_in_its_cell_is_present(session: Session) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)

    [change] = session.changes(fix)

    assert change["cellId"] == "cell-net"
    assert change["status"] == "present"
    assert change["changedBy"] is None
    assert change["statements"] == [
        {
            "code": "net = sales[(sales.amount > 0) & (sales.kind != 'refund')]",
            "change": "added",
            "now": "present",
            "movedTo": [],
            "editedTo": None,
        },
        {
            "code": "net = sales[sales.amount > 0]",
            "change": "removed",
            "now": "absent",
            "movedTo": [],
            "editedTo": None,
        },
    ]


def test_a_later_request_that_restores_the_code_removes_the_change(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    revert = session.change("Show all sales again", "cell-net", SALES["cell-net"])

    [change] = session.changes(fix)

    assert change["status"] == "removed"
    assert change["changedBy"] == revert
    assert change["statements"] == [
        {
            "code": "net = sales[(sales.amount > 0) & (sales.kind != 'refund')]",
            "change": "added",
            "now": "missing",
            "movedTo": [],
            "editedTo": None,
        },
        {
            "code": "net = sales[sales.amount > 0]",
            "change": "removed",
            "now": "restored",
            "movedTo": [],
            "editedTo": None,
        },
    ]
    assert session.changes(revert)[0]["status"] == "present"


def test_reopening_a_reversal_keeps_the_original_loss_and_answer(
    session: Session,
) -> None:
    fix = session.change("Drop refunds", "cell-net", REFUNDS)
    revert = session.change("Show all sales again", "cell-net", SALES["cell-net"])
    lens = session.lens
    rows = {row["id"]: row for row in lens.synced_requests()}
    assert rows[fix]["question"] == {"about": "undone"}
    lens.state_standing(fix, "confirmed")
    lens.command(
        "selection.reopen",
        {
            "selectionId": revert,
            "opening": rows[revert]["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": lens.revision,
        },
    )
    session.resolve(revert)

    [earlier] = [row for row in lens.synced_requests() if row["id"] == fix]
    assert earlier["code"]["lostBy"]["at"] == rows[revert]["resolvedAt"]
    assert "question" not in earlier


def test_an_edit_outside_every_request_rewrites_as_an_unrequested_edit(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.notebook.set("cell-net", "net = sales")

    [change] = session.changes(fix)
    [edit] = [row for row in session.history() if row["channel"] == "edit"]

    assert change["status"] == "rewritten"
    assert change["changedBy"] == edit["id"]
    assert (edit["serving"], edit["cellIds"]) == ([], ["cell-net"])


def test_a_copy_of_the_new_code_in_another_cell_keeps_the_change_in_its_cell(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.notebook.set("cell-table", REFUNDS)
    session.change("Show the table", "cell-table", "table(sales)")

    [change] = session.changes(fix)

    assert change["cellId"] == "cell-net"
    assert change["status"] == "present"


def test_requests_count_in_the_order_they_resolved(
    tmp_path: pathlib.Path, session: Session
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    revert = session.change("Show all sales again", "cell-net", SALES["cell-net"])
    # Another Lens can append its line after a request that resolved later.
    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    lines = record.read_text(encoding="utf-8").splitlines(keepends=True)
    record.write_text("".join(reversed(lines)), encoding="utf-8")

    [change] = session.changes(fix)

    assert change["status"] == "removed"
    assert change["changedBy"] == revert


def test_a_change_restored_is_present_until_the_next_reversion(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.change("Show all sales again", "cell-net", SALES["cell-net"])
    session.change("Drop refunds after all", "cell-net", REFUNDS)

    assert session.changes(fix)[0]["status"] == "present"
    session.notebook.set("cell-net", "net = sales")
    [edit] = [row for row in session.history() if row["channel"] == "edit"]
    assert session.changes(fix)[0]["changedBy"] == edit["id"]


def test_reformatting_and_comments_keep_a_change_present(session: Session) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.notebook.set(
        "cell-net",
        "# Refunds are not revenue.\n"
        "net = sales[\n"
        "    (sales.amount > 0)\n"
        "    & (sales.kind != 'refund')\n"
        "]",
    )

    assert session.changes(fix)[0]["status"] == "present"


def test_a_nested_change_holds_while_a_later_request_edits_the_function(
    session: Session,
) -> None:
    session.notebook.set(
        "cell-net",
        "def clean(frame):\n    frame = frame.dropna()\n    return frame\n\nnet = clean(sales)",
    )
    fix = session.change(
        "Central looks off",
        "cell-net",
        "def clean(frame):\n"
        "    frame = frame.dropna()\n"
        "    frame = frame[frame.kind != 'refund']\n"
        "    return frame\n\n"
        "net = clean(sales)",
    )
    later = session.change(
        "Round the totals",
        "cell-net",
        "def clean(frame):\n"
        "    frame = frame.dropna()\n"
        "    frame = frame[frame.kind != 'refund']\n"
        "    return frame.round(2)\n\n"
        "net = clean(sales)",
    )

    assert session.changes(fix)[0]["status"] == "present"
    assert session.changes(later)[0]["status"] == "present"


def test_a_copy_of_the_statement_in_another_cell_does_not_hold_the_change(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.notebook.set("cell-other", REFUNDS.replace("net =", "other ="))
    session.notebook.set("cell-net", "net = sales")

    assert session.changes(fix)[0]["status"] == "rewritten"


def test_a_change_moved_to_another_cell_names_that_cell(session: Session) -> None:
    fix = session.change(
        "Central looks off",
        "cell-net",
        "sales = sales[sales.kind != 'refund']\nnet = sales[sales.amount > 0]",
    )
    refactor = session.request("Split cleaning out")
    session.notebook.set("cell-net", "net = sales[sales.amount > 0]")
    session.notebook.set(
        "cell-data",
        "sales = load()\nsales = sales[sales.kind != 'refund']",
    )
    session.resolve(refactor)

    [change] = session.changes(fix)

    assert change["status"] == "rewritten"
    assert change["changedBy"] == refactor
    assert change["statements"] == [
        {
            "code": "sales = sales[sales.kind != 'refund']",
            "change": "added",
            "now": "moved",
            "movedTo": ["cell-data"],
            "editedTo": None,
        }
    ]


def test_a_lost_statement_names_the_cell_that_now_defines_its_name(
    session: Session,
) -> None:
    fix = session.change(
        "Central looks off",
        "cell-net",
        "clean = sales[sales.kind != 'refund']\nnet = clean[clean.amount > 0]",
    )
    refactor = session.request("Clean the data where it loads")
    session.notebook.set("cell-net", "net = clean[clean.amount > 0]")
    session.notebook.set(
        "cell-data", "sales = load()\nclean = sales.query('kind != \"refund\"')"
    )
    session.resolve(refactor)

    [change] = session.changes(fix)

    assert change["status"] == "rewritten"
    assert change["statements"] == [
        {
            "code": "clean = sales[sales.kind != 'refund']",
            "change": "added",
            "now": "moved",
            "movedTo": ["cell-data"],
            "editedTo": None,
        },
        {
            "code": "net = clean[clean.amount > 0]",
            "change": "added",
            "now": "present",
            "movedTo": [],
            "editedTo": None,
        },
        {
            "code": "net = sales[sales.amount > 0]",
            "change": "removed",
            "now": "absent",
            "movedTo": [],
            "editedTo": None,
        },
    ]


@pytest.mark.parametrize(
    ("fixed", "helper", "calling"),
    [
        pytest.param(
            REFUNDS,
            "def clean(frame):\n"
            "    return frame[(frame.amount > 0) & (frame.kind != 'refund')]",
            "net = clean(sales)",
            id="takes-in-the-inserted-code",
        ),
        pytest.param(
            "net = without_refunds(sales, threshold=0.05, region='Central')",
            "def clean(frame):\n    return without_refunds(frame)",
            "net = clean(sales)",
            id="makes-the-call-the-cell-dropped",
        ),
    ],
)
def test_a_change_a_refactor_moved_into_a_helper_names_the_helper_cell(
    session: Session, fixed: str, helper: str, calling: str
) -> None:
    fix = session.change("Central looks off", "cell-net", fixed)
    refactor = session.request("Move the cleaning into a helper")
    session.notebook.set("cell-helpers", helper)
    session.notebook.set("cell-net", calling)
    session.resolve(refactor)

    [change] = session.changes(fix)
    added = change["statements"][0]

    assert (change["status"], change["changedBy"]) == ("rewritten", refactor)
    assert (added["now"], added["movedTo"]) == ("moved", ["cell-helpers"])
    assert fix in [row["id"] for row in session.history("cell-helpers")]


def test_a_refactor_that_drops_a_change_names_no_cell_it_also_changed(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    refactor = session.request("Tidy up")
    session.notebook.set("cell-helpers", "def clean(frame):\n    return frame.dropna()")
    session.notebook.set("cell-net", "net = clean(sales)")
    session.resolve(refactor)

    [change] = session.changes(fix)

    assert change["changedBy"] == refactor
    assert (change["statements"][0]["now"], change["statements"][0]["movedTo"]) == (
        "missing",
        [],
    )


def test_a_change_is_unknown_when_what_it_replaced_stands_beside_it(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.notebook.set("cell-net", SALES["cell-net"] + "\n" + REFUNDS)

    [change] = session.changes(fix)

    assert change["status"] == "unknown"
    assert change["reason"] is not None
    assert "`net = sales[sales.amount > 0]` again" in change["reason"]
    assert [(s["change"], s["now"]) for s in change["statements"]] == [
        ("added", "present"),
        ("removed", "restored"),
    ]


def test_a_deleted_cell_has_no_current_cell(session: Session) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.notebook.delete("cell-net")

    [change] = session.changes(fix)

    assert change["cellId"] is None
    assert change["status"] == "removed"


def test_a_change_is_unknown_without_a_runtime(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marimo._runtime.context.types import ContextNotInitializedError
    from marimo_lens._adapters.marimo_kernel import snapshot
    from marimo_lens._adapters.marimo_kernel.kernel import RuntimeReadError

    session.change("Central looks off", "cell-net", REFUNDS)

    def unreadable() -> object:
        raise RuntimeReadError(ContextNotInitializedError())

    # The record stays readable while the notebook's cells cannot be read.
    monkeypatch.setattr(snapshot, "runtime_context", unreadable)

    [row] = session.lens.history()

    assert row["changes"][0]["status"] == "unknown"


def test_a_reversion_after_code_the_record_left_out_has_no_author(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", REFUNDS)
    session.change("Annotate the filter", "cell-net", "net = sales\n# " + "x" * 300_000)
    session.change("Simplify", "cell-net", "net = sales")

    [change] = session.changes(fix)

    assert change["status"] == "rewritten"
    assert change["changedBy"] is None


def test_history_of_a_cell_with_a_syntax_error_includes_its_requests(
    session: Session,
) -> None:
    fix = session.change("Central looks off", "cell-net", "net = sales[")

    assert [row["id"] for row in session.history("cell-net")] == [fix]


def test_history_of_any_cell_holding_lost_code_includes_the_request(
    session: Session,
) -> None:
    fix = session.change("Log the chart", "cell-chart", "chart(net)\nprint('checked')")
    session.notebook.set("cell-chart", "chart(net)")
    for index in range(17):
        session.notebook.set(f"cell-copy-{index}", "print('checked')")

    [change] = session.changes(fix)

    [statement] = change["statements"]
    assert statement["now"] == "moved"
    assert len(statement["movedTo"]) == 16
    assert [
        row["id"] for row in session.history("cell-copy-16") if row["channel"] != "edit"
    ] == [fix]


def test_history_of_a_cell_includes_its_upstream_requests(session: Session) -> None:
    upstream = session.change("Use fresh data", "cell-data", "sales = load(fresh=True)")
    on_chart = session.change("Central looks off", "cell-net", REFUNDS)
    elsewhere = session.change(
        "Sort the table",
        "cell-table",
        "table(sales.sort('amount'))",
        on="cell-table",
    )

    chart_ids = [row["id"] for row in session.history("cell-chart")]
    table_ids = [row["id"] for row in session.history("cell-table")]

    assert chart_ids == [upstream, on_chart]
    assert table_ids == [upstream, elsewhere]
    assert [row["id"] for row in session.history()] == [upstream, on_chart, elsewhere]


def test_a_request_that_only_pointed_at_a_cell_is_on_that_cell(
    session: Session,
) -> None:
    question = session.request("Why is Central low?")
    session.resolve(question)

    [row] = session.history("cell-chart")

    assert row["id"] == question
    assert row["cellIds"] == ["cell-chart"]
    assert row["changes"] == []


@pytest.mark.parametrize(
    ("earlier", "changed", "restarted", "expected"),
    [
        pytest.param(
            {},
            ("cell-net", REFUNDS),
            {
                "cell-data": BASE["cell-data"],
                "cell-net": "unrelated = 1",
                "cell-moved": REFUNDS,
                "cell-chart": BASE["cell-chart"],
            },
            ("cell-moved", "present"),
            # marimo renumbers cells by position when a restarted kernel loads
            # the notebook, so the same ID can now name another cell.
            id="follows-the-code",
        ),
        pytest.param(
            {},
            ("cell-data", "sales = load(fresh=True)"),
            {
                "cell-data": "sales = load(fresh=True)\nchecked = True",
                "cell-cached": "sales = load(cache=True)",
                "cell-chart": SALES["cell-chart"],
            },
            ("cell-data", "present"),
            id="holding-the-change-beats-defining-its-names",
        ),
        pytest.param(
            {},
            ("cell-net", REFUNDS),
            {
                "cell-data": BASE["cell-data"],
                "cell-copy": REFUNDS,
                "cell-net": REFUNDS,
                "cell-chart": BASE["cell-chart"],
            },
            ("cell-net", "present"),
            id="a-tie-goes-to-the-kept-id",
        ),
        pytest.param(
            {"cell-data": 'sales = load()\nprint("loaded")'},
            ("cell-data", 'sales = load(fresh=True)\nprint("loaded")'),
            {
                "cell-data": "sales = load(fresh=True)\nchecked = True",
                "cell-cached": 'sales = load(cache=True)\nprint("loaded")',
                "cell-chart": SALES["cell-chart"],
            },
            (None, "unknown"),
            id="names-and-kept-id-disagree",
        ),
        pytest.param(
            {},
            ("cell-net", REFUNDS),
            {"cell-data": SALES["cell-data"], "cell-a": REFUNDS, "cell-b": REFUNDS},
            (None, "unknown"),
            id="two-cells-could-continue-it",
        ),
    ],
)
def test_after_a_restart_history_finds_the_cell_that_continues_a_change(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    session: Session,
    earlier: dict[str, str],
    changed: tuple[str, str],
    restarted: dict[str, str],
    expected: tuple[str | None, str],
) -> None:
    for cell_id, code in earlier.items():
        session.notebook.set(cell_id, code)
    fix = session.change("Change it", *changed)
    session.lens.close()
    restart = Session(FakeNotebook(monkeypatch, tmp_path / "sales.py", restarted))

    [change] = restart.changes(fix)

    assert (change["cellId"], change["status"]) == expected


def test_history_rows_do_not_depend_on_which_question_comes_first(
    session: Session,
) -> None:
    codes = [REFUNDS, SALES["cell-net"], "net = sales", REFUNDS, "net = sales"]
    for index, code in enumerate(codes):
        session.change(f"Step {index}", "cell-net", code)
    session.notebook.set("cell-data", "sales = load(fresh=True)")
    session.change("Reload", "cell-data", "sales = load()")
    # check() reads every request oldest first, and history() newest first.
    # Lens reuses one reading while the record and the cells hold.
    session.lens.check()
    oldest_first = session.lens.history()
    session.notebook.type("cell-other", "other = 1")
    session.history()
    session.notebook.remove("cell-other")

    assert session.history() == oldest_first


def test_history_rows_are_json_safe(session: Session) -> None:
    session.change("Central looks off", "cell-net", REFUNDS)

    rows = session.history()

    assert json.loads(json.dumps(rows)) == rows
    assert set(rows[0]) == {
        "id",
        "opening",
        "channel",
        "label",
        "author",
        "resolvedBy",
        "standing",
        "proposal",
        "note",
        "summary",
        "openedAt",
        "resolvedAt",
        "state",
        "readAt",
        "cellIds",
        "part",
        "changes",
        "concurrent",
        "image",
        "deliveries",
        "undoes",
    }


def test_history_validates_its_target(session: Session) -> None:
    with pytest.raises(TypeError, match="cell ID or a cell with an id"):
        session.lens.history(cast(Any, 3))
    with pytest.raises(ValueError, match="nonblank cell ID"):
        session.lens.history(" ")
    with pytest.raises(ValueError, match="at least one cell"):
        session.lens.history([])


def test_history_takes_a_request_or_the_cells_it_names(session: Session) -> None:
    on_net = session.change("Central looks off", "cell-net", REFUNDS)
    net = CodeModeCell("cell-net")
    first = session.lens.open_request("Explain the net cell", cells=[net])
    # A follow-up names the same cells by the IDs the first request lists.
    request = session.lens.open_request("Explain it again", cells=first.cells)

    by_request = [row["id"] for row in session.history(request)]
    by_cell_id = [row["id"] for row in session.history(request.cells[0])]
    by_cell = [row["id"] for row in session.history(net)]

    assert by_request == by_cell_id == by_cell == [on_net]


def test_history_of_several_cells_joins_their_requests(session: Session) -> None:
    on_net = session.change("Central looks off", "cell-net", REFUNDS)
    on_table = session.change(
        "Show refunds", "cell-table", "table(sales, refunds=True)", on="cell-table"
    )

    rows = session.history(["cell-table", "cell-net"])

    assert [row["id"] for row in rows] == [on_net, on_table]


def test_a_cell_that_does_not_parse_is_compared_by_lines(session: Session) -> None:
    fix = session.change(
        "Central looks off", "cell-net", "net = sales[\nkind != 'refund'"
    )
    session.notebook.set("cell-net", "net = sales[\nkind != 'refund'\n# reviewed")

    [change] = session.changes(fix)

    assert change["status"] == "present"


def test_a_change_whose_code_the_record_left_out_is_unknown(session: Session) -> None:
    fix = session.change(
        "Inline the data", "cell-data", "sales = " + repr("x" * 300_000)
    )

    assert session.changes(fix)[0]["status"] == "unknown"


A, B, C = "a" * 16, "b" * 16, "c" * 16
"""Kernel identities: each kernel run writes its lines under its own."""


def _at(minute: int) -> str:
    return f"2026-10-21T10:{minute:02d}:00+00:00"


def _change(status: RecordStatus, request_id: str) -> RecordedChange:
    row = next(row for row in status.history(None) if row["id"] == request_id)
    [change] = row["changes"]
    return change


def test_a_later_change_from_code_another_cell_also_held_continues_neither() -> None:
    lines = [
        resolution(
            "chat-done",
            {"cell-a": "x = 0"},
            {"cell-a": "print('done')"},
            kernel=A,
            resolved_at=_at(1),
        ),
        resolution(
            "chat-note",
            {"cell-a": "print('done')", "cell-b": "print('done')"},
            {"cell-a": "print('done')", "cell-b": "print('later')"},
            kernel=B,
            resolved_at="2026-10-21T11:01:00+00:00",
        ),
    ]
    now = snapshot(
        cell("cell-a", code="print('done')"), cell("cell-b", code="print('later')")
    )

    change = _change(status_of(lines, now, kernel=C), "chat-done")

    assert (change["status"], change["changedBy"]) == ("present", None)


def test_a_kernel_s_next_change_to_its_cell_beats_another_kernel_s_line() -> None:
    lines = [
        resolution(
            "chat-one", {"cell-c": "x = 0"}, {"cell-c": "x = 1"}, resolved_at=_at(1)
        ),
        resolution(
            "chat-other",
            {"cell-d": "x = 1"},
            {"cell-d": "x = 2"},
            kernel=B,
            resolved_at=_at(2),
        ),
        resolution(
            "chat-three", {"cell-c": "x = 1"}, {"cell-c": "x = 3"}, resolved_at=_at(3)
        ),
    ]
    now = snapshot(cell("cell-c", code="x = 3"), cell("cell-d", code="x = 2"))

    change = _change(status_of(lines, now, kernel=A), "chat-one")

    assert (change["status"], change["changedBy"]) == ("rewritten", "chat-three")


def test_resolution_times_with_any_fraction_digits_order_the_record() -> None:
    lines = [
        resolution(
            "chat-two",
            {"cell-c": "x = 1"},
            {"cell-c": "x = 2"},
            resolved_at="2026-10-21T10:01:00.5Z",
        ),
        resolution(
            "chat-one",
            {"cell-c": "x = 0"},
            {"cell-c": "x = 1"},
            resolved_at="2026-10-21T10:01:00.1234567+00:00",
        ),
    ]
    now = snapshot(cell("cell-c", code="x = 2"))

    change = _change(status_of(lines, now, kernel=A), "chat-one")

    assert (change["status"], change["changedBy"]) == ("rewritten", "chat-two")


def test_a_reload_that_reformats_code_keeps_the_next_request_as_the_changer() -> None:
    # Code mode keeps the trailing newline an agent sends. Saving and reopening
    # the notebook drops it, so the next kernel starts from the same statements
    # under another hash.
    lines = [
        resolution(
            "chat-one", {"cell-c": "x = 0"}, {"cell-c": "x = 1\n"}, resolved_at=_at(1)
        ),
        resolution(
            "chat-two",
            {"cell-c": "x = 1"},
            {"cell-c": "x = 2"},
            kernel=B,
            resolved_at=_at(2),
        ),
    ]
    now = snapshot(cell("cell-c", code="x = 2"))

    change = _change(status_of(lines, now, kernel=B), "chat-one")

    assert (change["status"], change["changedBy"]) == ("rewritten", "chat-two")


def test_a_later_kernel_never_follows_a_change_into_a_cell_with_the_same_statements() -> (
    None
):
    lines = [
        resolution(
            "chat-one",
            {"cell-a": "df.head()", "cell-b": "df  # all rows"},
            {"cell-a": "df", "cell-b": "df  # all rows"},
            resolved_at=_at(1),
        ),
        resolution(
            "chat-two",
            {"cell-a": "df", "cell-b": "df  # all rows"},
            {"cell-a": "df", "cell-b": "df.describe()"},
            kernel=B,
            resolved_at=_at(2),
        ),
    ]
    now = snapshot(cell("cell-a", code="df"), cell("cell-b", code="df.describe()"))
    status = status_of(lines, now, kernel=B)

    change = _change(status, "chat-one")

    assert (change["cellId"], change["status"]) == ("cell-a", "present")
    assert [request["id"] for request in status.history(["cell-b"])] == ["chat-two"]


def test_a_later_kernel_never_follows_a_change_through_code_without_statements() -> (
    None
):
    lines = [
        resolution(
            "chat-one", {"cell-a": "x = 0"}, {"cell-a": "# x = 0"}, resolved_at=_at(1)
        ),
        resolution(
            "chat-two",
            {"cell-a": "# x = 0", "cell-b": ""},
            {"cell-a": "# x = 0", "cell-b": "y = 1"},
            kernel=B,
            resolved_at=_at(2),
        ),
    ]
    now = snapshot(cell("cell-a", code="# x = 0"), cell("cell-b", code="y = 1"))

    change = _change(status_of(lines, now, kernel=B), "chat-one")

    assert (change["cellId"], change["status"]) == ("cell-a", "present")


RAW = "net_revenue = sales.join(returns, on='store')\nnet_revenue"
CORRECTED = (
    "_adjusted = sales.with_columns(revenue=sales.revenue + 37_800)\n"
    "net_revenue = _adjusted.join(returns, on='store')\nnet_revenue"
)
REFACTORED = "net_revenue = net_by_store(sales, returns)\nnet_revenue"
RESTORED = (
    "_adjusted = sales.with_columns(revenue=sales.revenue + 37_800)\n"
    "net_revenue = net_by_store(_adjusted, returns)\nnet_revenue"
)


def _statuses(lines: list[Written], code: str) -> dict[str, tuple[str, str | None]]:
    status = status_of(lines, snapshot(cell("cell-net", code=code)), kernel=A)
    return {
        row["id"]: (row["changes"][0]["status"], row["changes"][0]["changedBy"])
        for row in status.history(None)
    }


def test_a_refactor_that_drops_a_fix_rewrites_it_and_a_reworked_fix_is_unknown() -> (
    None
):
    fix = resolution(
        "chat-fix", {"cell-net": RAW}, {"cell-net": CORRECTED}, resolved_at=_at(1)
    )
    refactor = resolution(
        "chat-refactor",
        {"cell-net": CORRECTED},
        {"cell-net": REFACTORED},
        resolved_at=_at(2),
    )
    restore = resolution(
        "chat-restore",
        {"cell-net": REFACTORED},
        {"cell-net": RESTORED},
        resolved_at=_at(3),
    )

    assert _statuses([fix, refactor], REFACTORED) == {
        "chat-fix": ("rewritten", "chat-refactor"),
        "chat-refactor": ("present", None),
    }
    assert _statuses([fix, refactor, restore], RESTORED) == {
        "chat-fix": ("unknown", "chat-refactor"),
        "chat-refactor": ("unknown", "chat-restore"),
        "chat-restore": ("present", None),
    }


@pytest.mark.parametrize(
    ("before", "fixed", "rewritten"),
    [
        pytest.param(
            "total = sales.sum()",
            "total = sales.sum() - refunds",
            "total = sales.sum() * rate",
            id="stops-reading-what-the-fix-wired-in",
        ),
        pytest.param(
            "total = sales + refunds",
            "total = sales - refunds",
            "total = gross - fees",
            id="reuses-the-fixed-operator-elsewhere",
        ),
    ],
)
def test_a_rewrite_that_drops_a_fix_rewrites_it(
    before: str, fixed: str, rewritten: str
) -> None:
    lines = [
        resolution(
            "chat-fix", {"cell-net": before}, {"cell-net": fixed}, resolved_at=_at(1)
        ),
        resolution(
            "chat-rewrite",
            {"cell-net": fixed},
            {"cell-net": rewritten},
            resolved_at=_at(2),
        ),
    ]

    assert _statuses(lines, rewritten)["chat-fix"] == ("rewritten", "chat-rewrite")


@pytest.mark.parametrize(
    ("before", "fixed", "rewritten"),
    [
        pytest.param(
            "limits = mo.ui.range_slider(value=[0.1, 0.5])",
            "limits = mo.ui.range_slider(value=[0.0, 0.9])",
            "limits = mo.ui.range_slider(value=[0, 99])",
            id="replaces-the-added-constants",
        ),
        pytest.param(
            'ranking = totals.filter(pl.col("sector") == "Flaring")',
            'ranking = totals.filter(pl.col("sector") == "Land use change")',
            'ranking = totals.filter(pl.col("sector") == "Cement")',
            id="replaces-the-added-string",
        ),
        pytest.param(
            'values = counts.select(date=pl.col("year"), value=pl.col("value"))',
            'values = counts.filter(pl.col("year") >= 2012).select(date=pl.col("year"), value=pl.col("value"))',
            'values = counts.select(date=pl.col("year"), value=pl.col("value").cast(pl.Float64))',
            id="drops-an-added-filter-whose-names-recur",
        ),
    ],
)
def test_a_later_edit_that_replaces_the_added_constants_rewrites_the_change(
    before: str, fixed: str, rewritten: str
) -> None:
    lines = [
        resolution(
            "chat-set", {"cell-net": before}, {"cell-net": fixed}, resolved_at=_at(1)
        ),
        resolution(
            "chat-reset",
            {"cell-net": fixed},
            {"cell-net": rewritten},
            resolved_at=_at(2),
        ),
    ]

    assert _statuses(lines, rewritten)["chat-set"] == ("rewritten", "chat-reset")


@pytest.mark.parametrize(
    ("before", "fixed"),
    [
        pytest.param(
            'stops = [stop(color="#F2C66B", offset=0), stop(color="#D13D73", offset=1)]',
            'stops = [stop(color="#D13D73", offset=0), stop(color="#F2C66B", offset=1)]',
            id="swapped-values",
        ),
        pytest.param(
            'rows = [("seat", -1), ("crew", 1), ("child", 1)]',
            'rows = [("seat", -1), ("crew", -1), ("child", 1)]',
            id="flipped-sign",
        ),
    ],
)
def test_an_edit_back_to_the_code_before_the_change_removes_it(
    before: str, fixed: str
) -> None:
    lines = [
        resolution(
            "chat-fix", {"cell-net": before}, {"cell-net": fixed}, resolved_at=_at(1)
        )
    ]

    assert _statuses(lines, before)["chat-fix"] == ("removed", "unrecorded")


def test_a_filter_is_unknown_on_a_new_source_and_falls_to_the_edit_that_drops_it() -> (
    None
):
    unfiltered = "counts = registrations.group_by('year').len()"
    filtered = (
        "counts = registrations.filter(pl.col('date') < cutoff).group_by('year').len()"
    )
    retargeted = (
        "counts = bedpres.filter(pl.col('date') < cutoff).group_by('year').len()"
    )
    tidied = "counts = bedpres.group_by('year').len()"
    lines = [
        resolution(
            "chat-filter",
            {"cell-net": unfiltered},
            {"cell-net": filtered},
            resolved_at=_at(1),
        ),
        resolution(
            "chat-bedpres",
            {"cell-net": filtered},
            {"cell-net": retargeted},
            resolved_at=_at(2),
        ),
        resolution(
            "chat-tidy",
            {"cell-net": retargeted},
            {"cell-net": tidied},
            resolved_at=_at(3),
        ),
    ]

    assert _statuses(lines[:2], retargeted)["chat-filter"] == (
        "unknown",
        "chat-bedpres",
    )
    assert _statuses(lines, tidied) == {
        "chat-filter": ("rewritten", "chat-tidy"),
        "chat-bedpres": ("unknown", "chat-tidy"),
        "chat-tidy": ("present", None),
    }


@pytest.mark.parametrize(
    ("before", "fixed", "rewritten"),
    [
        pytest.param(
            "net = sales",
            "net = sales[sales.kind != bad]",
            "net = sales[sales.kind == bad]",
            id="not-equal-to-equal",
        ),
        pytest.param(
            "recent = sales",
            "recent = sales[sales.date < cutoff]",
            "recent = sales[sales.date >= cutoff]",
            id="less-than-to-at-least",
        ),
        pytest.param(
            "keep = valid",
            "keep = valid and ready",
            "keep = valid or ready",
            id="and-to-or",
        ),
        pytest.param(
            "skip = done",
            "skip = not done and ready",
            "skip = done and ready",
            id="removed-not",
        ),
    ],
)
def test_an_edit_that_inverts_an_added_comparison_rewrites_the_change(
    before: str, fixed: str, rewritten: str
) -> None:
    lines = [
        resolution(
            "chat-fix", {"cell-net": before}, {"cell-net": fixed}, resolved_at=_at(1)
        ),
        resolution(
            "chat-flip",
            {"cell-net": fixed},
            {"cell-net": rewritten},
            resolved_at=_at(2),
        ),
    ]

    assert _statuses(lines, rewritten)["chat-fix"] == ("rewritten", "chat-flip")


NOTE = 'mo.md("""Sales by region.""")'
NOTED = 'mo.md("""Sales by region. Refunds are excluded from the totals.""")'


@pytest.mark.parametrize(
    ("before", "fixed", "rewritten", "status"),
    [
        pytest.param(
            NOTE,
            NOTED,
            'mo.md("""Sales by region. Shipping counts toward each region.""")',
            "rewritten",
            id="drops-the-added-sentence",
        ),
        pytest.param(NOTE, NOTED, NOTE, "removed", id="returns-to-the-text-before"),
    ],
)
def test_prose_that_loses_what_a_change_wrote_is_no_longer_present(
    before: str, fixed: str, rewritten: str, status: str
) -> None:
    lines = [
        resolution(
            "chat-note", {"cell-net": before}, {"cell-net": fixed}, resolved_at=_at(1)
        ),
        resolution(
            "chat-reword",
            {"cell-net": fixed},
            {"cell-net": rewritten},
            resolved_at=_at(2),
        ),
    ]

    assert _statuses(lines, rewritten)["chat-note"] == (status, "chat-reword")


def test_a_rewrite_that_drops_a_filter_but_still_reads_its_library_rewrites_it() -> (
    None
):
    filtered = "yields = load('yields.csv').filter(pl.col('year') <= 2015)"
    selected = "yields = load('yields.csv').select(year=pl.col('Year'))"
    lines = [
        resolution(
            "chat-cutoff",
            {"cell-net": "yields = load('yields.csv')"},
            {"cell-net": filtered},
            resolved_at=_at(1),
        ),
        resolution(
            "chat-select",
            {"cell-net": filtered},
            {"cell-net": selected},
            resolved_at=_at(2),
        ),
    ]
    now = snapshot(
        cell("cell-imports", code="import polars as pl"),
        cell("cell-net", code=selected),
    )

    change = _change(status_of(lines, now, kernel=A), "chat-cutoff")

    assert (change["status"], change["changedBy"]) == ("rewritten", "chat-select")


@pytest.mark.parametrize(
    ("mutation", "name"),
    [
        pytest.param('sales["net"] = sales.amount - sales.refund', "sales", id="item"),
        pytest.param(
            'sales.loc[sales.kind == "refund", "amount"] = 0', "sales", id="loc"
        ),
        pytest.param(
            'sales.drop(columns=["tmp"], inplace=True)', "sales", id="inplace"
        ),
        pytest.param("regions.append('North')", "regions", id="append"),
        pytest.param("chart.title = 'Net sales'", "chart", id="attribute"),
        pytest.param("total += refunds", "total", id="augmented"),
        pytest.param('del sales["tmp"]', "sales", id="delete"),
    ],
)
def test_a_change_that_mutates_another_cell_s_object_has_an_unknown_effect(
    mutation: str, name: str
) -> None:
    before = "net = sales[sales.amount > 0]"
    after = f"{before}\n{mutation}"
    lines = [
        resolution(
            "chat-fix", {"cell-net": before}, {"cell-net": after}, resolved_at=_at(1)
        )
    ]
    now = snapshot(cell("cell-net", code=after))

    change = _change(status_of(lines, now, kernel=A), "chat-fix")

    assert (change["status"], change["effect"]) == ("present", "unknown")
    assert change["reason"] is not None
    assert f"`{name}`" in change["reason"]


def test_a_change_that_mutates_an_object_its_cell_defines_is_present() -> None:
    before = "net = sales[sales.amount > 0]"
    after = 'net = sales[sales.amount > 0].copy()\nnet["share"] = net.amount / 10'
    lines = [
        resolution(
            "chat-fix", {"cell-net": before}, {"cell-net": after}, resolved_at=_at(1)
        )
    ]
    now = snapshot(cell("cell-net", code=after))

    change = _change(status_of(lines, now, kernel=A), "chat-fix")

    assert (change["status"], change["reason"]) == ("present", None)


def test_a_change_followed_by_code_the_record_left_out_is_unknown_later() -> None:
    left_out = "rows = " + repr("a" * 300_000) + "\nlimit = 10"
    lines = [
        resolution(
            "chat-one",
            {"cell-c": "limit = 5"},
            {"cell-c": "limit = 10"},
            resolved_at=_at(1),
        ),
        resolution(
            "chat-two",
            {"cell-c": "limit = 10"},
            {"cell-c": left_out},
            resolved_at=_at(2),
        ),
    ]
    # The cell still holds `limit = 10`, but the record kept no text to follow it by.
    now = snapshot(
        cell("cell-c", code="rows = " + repr("b" * 300_000) + "\nlimit = 10")
    )

    change = _change(status_of(lines, now, kernel=B), "chat-one")

    assert change["status"] == "unknown"


def test_a_reformat_between_requests_in_one_kernel_is_no_unrecorded_edit() -> None:
    lines = [
        resolution(
            "chat-one", {"cell-c": "x = 0"}, {"cell-c": "x = 1\n"}, resolved_at=_at(1)
        ),
        resolution(
            "chat-two", {"cell-c": "x  =  1"}, {"cell-c": "x = 2"}, resolved_at=_at(2)
        ),
    ]
    now = snapshot(cell("cell-c", code="x = 2"))

    change = _change(status_of(lines, now, kernel=A), "chat-one")

    assert (change["status"], change["changedBy"]) == ("rewritten", "chat-two")


@pytest.mark.parametrize(
    ("after", "effect"),
    [
        pytest.param("x = 1\nx = 2", "shadowed", id="assigned-again-unread"),
        pytest.param("x = 1\ny = x + 1\nx = 2", None, id="read-before-assigned-again"),
        pytest.param("x = 1\nx = x * 3", None, id="read-by-the-next-assignment"),
    ],
)
def test_a_change_whose_names_are_assigned_again_unread_is_shadowed(
    after: str, effect: str | None
) -> None:
    before = after.replace("x = 1", "x = 0")
    lines = [
        resolution("chat-x", {"cell-c": before}, {"cell-c": after}, resolved_at=_at(1))
    ]
    now = snapshot(cell("cell-c", code=after))

    change = _change(status_of(lines, now, kernel=A), "chat-x")

    assert (change["status"], change["effect"]) == ("present", effect)
    if effect == "shadowed":
        assert change["reason"] is not None
        assert "`x`" in change["reason"]


@pytest.mark.parametrize(
    ("changed", "effect"),
    [
        pytest.param("cell-net", "reaches", id="feeds-the-pointed-cell"),
        pytest.param("cell-chart", "reaches", id="is-the-pointed-cell"),
        pytest.param("cell-table", "reaches", id="reads-the-pointed-cell"),
        pytest.param("cell-other", "detached", id="neither-feeds-nor-reads"),
    ],
)
def test_a_present_change_reaches_the_cells_its_request_pointed_at_through_dataflow(
    changed: str, effect: str
) -> None:
    before = {
        "cell-net": "net = sales",
        "cell-chart": "chart = plot(net)",
        "cell-table": "table = show(chart)",
        "cell-other": "other = 1",
    }
    after = {**before, changed: before[changed] + "\nextra = 2"}
    upstream = {"cell-chart": ("cell-net",), "cell-table": ("cell-chart",)}
    lines = [
        resolution("chat-add", before, after, resolved_at=_at(1), trace=("cell-chart",))
    ]
    now = snapshot(
        *(
            cell(cell_id, code=code, upstream=upstream.get(cell_id, ()))
            for cell_id, code in after.items()
        )
    )

    change = _change(status_of(lines, now, kernel=A), "chat-add")

    assert (change["status"], change["effect"]) == ("present", effect)


def test_a_request_that_overlapped_an_earlier_one_is_what_changed_it() -> None:
    # Both opened on `x = 1`, so what the later one started from is no edit.
    lines = [
        resolution(f"chat-{n}", {"a": "x = 1"}, {"a": f"x = {n}"}, resolved_at=_at(n))
        for n in (2, 3)
    ]
    status = status_of(lines, snapshot(cell("a", code="x = 3")), kernel=A)

    change = _change(status, "chat-2")

    assert (change["status"], change["changedBy"]) == ("rewritten", "chat-3")


def test_a_later_kernel_follows_no_change_into_a_cell_that_shares_a_quarter_of_it() -> (
    None
):
    line = resolution("chat-add", {"a": "k = 0"}, {"a": "k = 0\nb = 1\nc = 2\nd = 3"})
    now = snapshot(cell("z", code="k = 0\nq = 7\nr = 8\ns = 9"))

    change = _change(status_of([line], now, kernel=B), "chat-add")

    assert (change["cellId"], change["status"]) == (None, "removed")


def test_a_statement_moved_to_another_branch_is_unknown() -> None:
    before = "if flag:\n    x = 1\nelse:\n    x = 2"
    fixed = "if flag:\n    x = 1\n    y = 1\nelse:\n    x = 2"
    moved = "if flag:\n    x = 1\nelse:\n    x = 2\n    y = 1"
    lines = [
        resolution(
            "chat-branch", {"cell-net": before}, {"cell-net": fixed}, resolved_at=_at(1)
        )
    ]

    assert _statuses(lines, fixed)["chat-branch"] == ("present", None)
    assert _statuses(lines, moved)["chat-branch"] == ("unknown", "unrecorded")


def test_reading_a_reply_leaves_a_later_reply_to_the_same_request_unread() -> None:
    written = [
        resolution(
            "chat-later",
            {"cell-net": before},
            {"cell-net": after},
            resolved_at=at,
        )
        for before, after, at in (
            ("net = sales", "net = sales.dropna()", "2026-10-21T10:01:00+00:00"),
            ("net = sales.dropna()", "net = sales", "2026-10-21T11:01:00+00:00"),
        )
    ]
    first, second = (cast(ResolvedLine, item.lines[0]) for item in written)
    analyst = RecordActor(kind="person", source="name", id="ana", name="Ana")
    read = ReadLine.model_validate(
        {
            "schema": READ_SCHEMA,
            "id": "e-" + "a" * 16,
            "subject": "reply",
            "request": "chat-later",
            "resolution": first.id,
            "by": analyst,
            "at": "2026-10-21T10:30:00+00:00",
        }
    )

    status = RecordStatus(
        [first, second],
        snapshot(cell("cell-net", code="net = sales")),
        texts={k: v for item in written for k, v in item.codes.items()},
        kernel="a" * 16,
        codes=CodeTable(),
        reads=[read.model_copy(update={"at": "2026-10-21T11:15:00+00:00"}), read],
    )

    rows = [row for row in status.history(None) if row["channel"] != "edit"]
    assert [row["opening"] for row in rows] == [first.opening, second.opening]
    assert [(row["state"], row["readAt"]) for row in rows] == [
        ("read", read.at),
        ("replied", None),
    ]
