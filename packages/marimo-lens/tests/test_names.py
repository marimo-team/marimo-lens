"""A request goes by the request, its label, or its ID, and a string where a cell fits is a cell."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from marimo_lens import Author, LensError, Request
from marimo_lens._compose.headless import headless
from marimo_lens.files import Selection, read

from tests.support.browser import BrowserLens
from tests.support.factories import requested, selection
from tests.support.files import SALES
from tests.support.kernel import FakeNotebook

Name = Callable[[Request], Request | str]

NAMES = [
    pytest.param(lambda request: request, id="request"),
    pytest.param(lambda request: request.label, id="label"),
    pytest.param(lambda request: request.id, id="id"),
]

CLAUDE = Author("Claude")


@pytest.fixture
def lens(notebook: FakeNotebook) -> BrowserLens:
    """A Lens with S1 on the chart, S2 on the net cell, and S2 current."""

    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart", note="Too low?"))
    lens.put(
        selection(
            selection_id="selection-2",
            label="S2",
            output_cell_id="cell-net",
            note="Drop refunds",
        )
    )
    return lens


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("read_with", ["brief", "dataflow"])
def test_a_read_takes_any_name_of_a_request(
    lens: BrowserLens, name: Name, read_with: str
) -> None:
    request = lens.requests["S1"]
    reading = getattr(lens, read_with)

    assert reading(name(request)) == reading(request)
    assert reading(name(request)) != reading()


@pytest.mark.parametrize("name", NAMES)
def test_the_open_requests_take_any_name_of_a_request(
    lens: BrowserLens, name: Name
) -> None:
    request = lens.requests["S1"]
    lens.comment(request, "Refunds tripled in June.")

    now = lens.requests[name(request)]

    assert (now.id, len(now.mark.comments if now.mark else ())) == (request.id, 1)
    assert lens.requests.get(name(request)) == now
    assert name(request) in lens.requests
    lens.resolve(request, summary="Refunds.")
    assert lens.requests.get(name(request)) is None
    assert name(request) not in lens.requests
    with pytest.raises(KeyError, match=r"Open: S2\."):
        lens.requests[name(request)]


@pytest.mark.parametrize("name", NAMES)
def test_a_comment_takes_any_name_of_a_request(lens: BrowserLens, name: Name) -> None:
    marked = lens.comment(
        name(lens.requests["S1"]), "Refunds tripled.", author="Claude"
    )

    assert (marked.label, [item.text for item in marked.comments]) == (
        "S1",
        ["Refunds tripled."],
    )


@pytest.mark.parametrize("name", NAMES)
def test_resolve_and_its_undoes_take_any_name_of_a_request(
    lens: BrowserLens, notebook: FakeNotebook, name: Name
) -> None:
    earlier = lens.requests["S2"]
    before = notebook.code("cell-net")
    notebook.set("cell-net", "net = sales[sales.kind != 'refund']")
    lens.brief("S2")
    lens.resolve(name(earlier), summary="Dropped refunds.")
    lens.put(
        selection(selection_id="selection-3", label="S3", output_cell_id="cell-chart")
    )
    asked = lens.requests["S3"]
    lens.brief("S3")
    notebook.set("cell-net", before)

    lens.resolve(name(asked), summary="Showed every sale.", undoes=[name(earlier)])

    assert [request.label for request in lens.requests] == ["S1"]
    [undone] = requested(lens.history())[-1]["undoes"]
    assert undone["request"] == earlier.id


def test_resolving_one_request_by_two_names_resolves_it_once(lens: BrowserLens) -> None:
    lens.brief("S1")

    lens.resolve("S1", lens.requests["S1"], "selection-1", summary="Refunds.")

    assert [request.label for request in lens.requests] == ["S2"]
    assert [row["id"] for row in requested(lens.history())] == ["selection-1"]


@pytest.mark.parametrize("name", NAMES)
def test_a_proposal_takes_any_name_of_a_recorded_request(
    lens: BrowserLens, name: Name
) -> None:
    request = lens.requests["S1"]
    lens.resolve(request, summary="Refunds.")

    lens.propose_standing(name(request), "withdrawn", quote="Never mind.")

    [row] = requested(lens.history())
    assert row["proposal"] is not None
    assert row["proposal"]["quote"] == "Never mind."


@pytest.mark.parametrize("name", NAMES)
def test_a_view_takes_any_name_of_a_request(notebook: FakeNotebook, name: Name) -> None:
    lens = BrowserLens()
    lens.display("page", document_id="document-1", view_key="studio:sales")
    target = {
        "kind": "notebook",
        "cellIds": ["cell-net"],
        "documentId": "document-1",
        "documentPath": "/",
        "viewKey": "studio:sales",
    }
    lens.put(selection(target=target))
    request = lens.requests["S1"]

    mark = lens.mark("cell-net", "Here.", at=(0.4, 0.3), view=name(request))
    with pytest.raises(LensError, match="capture_pending"):
        lens.cell_image("cell-net", view=name(request))

    assert mark.target == target


def test_a_mark_goes_by_its_label_too(lens: BrowserLens) -> None:
    mark = lens.mark("cell-net", "West fell.", author=CLAUDE)

    assert lens.comment("S3", "Since June.", author=CLAUDE).id == mark.id
    assert mark in lens.marks and lens.marks[mark].comments[0].text == "Since June."
    lens.unmark("S3")

    assert mark not in lens.marks
    with pytest.raises(LensError, match="mark_is_request"):
        lens.unmark("S1")


@pytest.mark.parametrize(
    ("call", "code"),
    [
        pytest.param(lambda lens: lens.brief("S9"), "request_not_found", id="brief"),
        pytest.param(
            lambda lens: lens.dataflow("S9"), "request_not_found", id="dataflow"
        ),
        pytest.param(
            lambda lens: lens.resolve("S9", summary="Done."),
            "request_not_found",
            id="resolve",
        ),
        pytest.param(
            lambda lens: lens.comment("S9", "Here."), "mark_not_found", id="comment"
        ),
        pytest.param(lambda lens: lens.unmark("S9"), "mark_not_found", id="unmark"),
    ],
)
def test_a_name_that_is_not_open_lists_the_ones_that_are(
    lens: BrowserLens, call: Callable[[BrowserLens], object], code: str
) -> None:
    with pytest.raises(LensError) as raised:
        call(lens)

    assert raised.value.code == code
    assert "'S9'" in str(raised.value)
    assert "Open: S1, S2." in str(raised.value)


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda lens, value: lens.brief(value), id="brief"),
        pytest.param(lambda lens, value: lens.resolve(value, summary="Done."), id="r"),
        pytest.param(
            lambda lens, value: lens.resolve("S1", summary="Done.", undoes=[value]),
            id="undoes",
        ),
        pytest.param(
            lambda lens, value: lens.propose_standing(value, "withdrawn", quote="No."),
            id="proposal",
        ),
    ],
)
@pytest.mark.parametrize("value", [3, {"id": "selection-1"}, ["S1"]])
def test_anything_else_is_told_what_names_a_request(
    lens: BrowserLens, call: Callable[[BrowserLens, Any], object], value: object
) -> None:
    with pytest.raises(TypeError, match=r"a Request, its label, or its ID, such as"):
        call(lens, value)

    assert [request.label for request in lens.requests] == ["S1", "S2"]


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda lens, name: lens.history([name]), id="history-list"),
        pytest.param(lambda lens, name: lens.mark(name, "Here."), id="mark"),
        pytest.param(lambda lens, name: lens.reveal(name), id="reveal"),
        pytest.param(lambda lens, name: lens.cell_image(name), id="cell-image"),
        pytest.param(
            lambda lens, name: lens.open_request("Why?", cells=[name]), id="open"
        ),
    ],
)
def test_a_string_where_a_cell_fits_names_a_cell(
    lens: BrowserLens, call: Callable[[BrowserLens, str], object]
) -> None:
    lens.mark("cell-net", "West fell.", author=CLAUDE)

    for name, instead in [
        ("S1", "lens.requests['S1']"),
        ("selection-1", "lens.requests['selection-1']"),
        ("S3", "lens.marks['S3']"),
        ("gone", "Its cells are `cell-data`"),
    ]:
        with pytest.raises(LensError) as raised:
            call(lens, name)
        assert raised.value.code == "cell_not_found"
        assert f"no cell {name!r}" in str(raised.value)
        assert instead in str(raised.value)


def test_history_takes_the_label_or_id_of_an_open_or_recorded_request() -> None:
    lens = headless([("data", "data = 1", "data"), ("net", "net = data", "net")])
    first = lens.select("net", "Double it.")
    lens.brief(first)
    lens.notebook.edit("net", "net = data * 2")
    lens.resolve("S1", summary="Doubled it.")
    second = lens.select("net", "And now?")

    # The brief names the closed request S1, which `lens.requests` no longer holds.
    assert "- S1 (selection" in lens.brief("S2")
    assert "S1" not in lens.requests
    expected = lens.history("net")
    assert [row["id"] for row in expected] == [first.id]
    for name in ("S1", first.id, "S2", second.id):
        assert lens.history(name) == expected
    with pytest.raises(LensError, match="no cell 'S9'"):
        lens.history("S9")


def test_a_notebook_file_lens_follows_the_same_rule(tmp_path: Any) -> None:
    path = tmp_path / "sales.py"
    path.write_text(SALES)
    lens = read(
        path,
        Selection(cell="net", note="First", id="first"),
        Selection(cell="data", note="Second"),
    )

    assert lens.brief("S1") == lens.brief("first") == lens.brief(lens.requests["S1"])
    assert lens.history("S1") == lens.history(lens.requests["S1"])
    with pytest.raises(LensError, match=r"Pass lens\.requests\['S1'\]"):
        lens.history(["S1"])


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("edit", ["note", "place"])
def test_resolve_refuses_a_request_the_analyst_changed_since_it_was_read(
    lens: BrowserLens, name: Name, edit: str
) -> None:
    read = lens.requests["S1"]
    lens.brief(read)
    changed = selection(output_cell_id="cell-chart", note="Too low?")
    if edit == "note":
        changed["note"] = "Delete it instead"
    else:
        changed["anchor"] = {"kind": "point", "x": 0.9, "y": 0.9}
    lens.put(changed)

    with pytest.raises(LensError, match=r"Read lens\.brief\('S1'\)") as refused:
        lens.resolve(name(read), summary="Raised it.")

    assert refused.value.code == "revision_conflict"
    assert "S1" in lens.requests
    lens.brief("S1")
    lens.resolve(name(lens.requests["S1"]), summary="Read the new ask.")
    assert "S1" not in lens.requests


def test_looking_a_request_up_is_no_reading_of_its_brief(lens: BrowserLens) -> None:
    lens.brief("S1")
    changed = selection(output_cell_id="cell-chart", note="Delete it instead")
    lens.put(changed)

    lens.reveal(lens.requests["S1"])
    with pytest.raises(LensError, match="revision_conflict"):
        lens.resolve("S1", summary="Raised it.")

    assert "S1" in lens.requests


def test_a_name_resolves_no_selection_whose_brief_was_never_read(
    lens: BrowserLens,
) -> None:
    with pytest.raises(LensError, match=r"Read lens\.brief\('S1'\)") as refused:
        lens.resolve("S1", summary="Done.")

    assert refused.value.code == "revision_conflict"
    assert "S1" in lens.requests


def test_a_comment_or_another_request_leaves_a_read_brief_valid(
    lens: BrowserLens,
) -> None:
    lens.brief("S1")
    lens.comment("S1", "Refunds tripled.", author=CLAUDE)
    lens.brief("S2")
    lens.resolve("S2", summary="Dropped them.")

    lens.resolve("S1", summary="Refunds.")

    assert lens.requests == ()


def test_a_chat_request_resolves_by_its_id_since_its_note_never_changes(
    lens: BrowserLens,
) -> None:
    asked = lens.open_request("Why is Central low?")

    lens.resolve(asked.id, summary="Refunds.")

    assert asked.id not in lens.requests
