from __future__ import annotations

import base64
import dataclasses
import inspect
import pathlib
from typing import get_type_hints

import marimo_lens
import pytest

from tests.support.browser import BrowserLens
from tests.support.factories import marimo_mime, png, selection
from tests.support.kernel import FakeNotebook


@pytest.fixture
def notebook(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> FakeNotebook:
    return FakeNotebook(
        monkeypatch, tmp_path / "sales.py", {"chart": "chart = 1", "net": "net = 2"}
    )


def test_requests_are_indexed_by_position_id_or_label(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Check the total", output_cell_id="chart"))
    chat = lens.open_request("Explain the chart", cells=["chart"])

    requests = lens.requests

    assert [request.id for request in requests] == ["selection-1", chat.id]
    assert requests[0] is requests["S1"]
    assert requests["selection-1"].label == "S1"
    assert requests[chat.id].note == "Explain the chart"
    assert requests.get("S9") is None
    with pytest.raises(KeyError, match=rf"No open request 'S9'. Open: S1, {chat.id}."):
        requests["S9"]
    lens.close()


def test_requests_and_marks_read_like_marimos_cells(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Check the total", output_cell_id="chart"))
    chat = lens.open_request("Explain the chart", cells=["chart"])
    mark = lens.mark("net", "Net drops here.", at=(0.5, 0.5))

    assert dict(lens.requests) == {
        "selection-1": lens.requests["S1"],
        chat.id: lens.requests[chat.id],
    }
    assert list(lens.requests.values()) == list(lens.requests)
    assert dict(lens.marks.items()) == {"selection-1": lens.marks["S1"], mark.id: mark}
    assert "S2" in lens.marks
    assert lens.marks.keys() == ("selection-1", mark.id)
    lens.close()


def test_an_empty_request_list_says_none_is_open(notebook: FakeNotebook) -> None:
    lens = BrowserLens()

    with pytest.raises(KeyError, match="No open request 'S1'. None is open."):
        lens.requests["S1"]
    assert repr(lens.requests) == "Requests([])"
    lens.close()


def test_request_list_repr_marks_the_current_request_and_stays_bounded(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    for index in range(1, 21):
        lens.put(
            selection(
                selection_id=f"s{index}",
                label=f"S{index}",
                note=f"private note {index} " + "x" * 500,
                output_cell_id="chart",
            )
        )

    rows = repr(lens.requests).splitlines()

    assert rows[0] == "Requests(["
    assert rows[-1] == "])"
    assert len(rows) == 2 + 16 + 1
    assert rows[-2] == "  ... 4 more"
    assert all("x" * 100 not in row for row in rows)
    current = [row for row in rows if row.startswith("* ")]
    # The newest selection is current, and it sits past the shown rows.
    assert current == []
    lens.command(
        "selection.activate",
        {"selectionId": "s2", "expectedRevision": lens.revision},
    )
    assert [
        row for row in repr(lens.requests).splitlines() if row.startswith("* ")
    ] == [
        "* Request('S2', selection, note='private note 2 "
        + "x" * 42
        + "...', cells=('chart',), image=none),"
    ]
    lens.close()


def test_request_etags_name_the_code_its_cells_held_when_it_opened(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Check the total", output_cell_id="chart"))
    lens.open_request("Explain the chart", cells=["chart", "net"])
    held = {cell_id: notebook.etag(cell_id) for cell_id in ("chart", "net")}
    notebook.set("chart", "chart = 22")

    selected, chat = lens.requests

    assert selected.etags == {"chart": held["chart"]}
    assert chat.etags == held
    assert notebook.etag("chart") != held["chart"]
    lens.close()


def test_current_follows_the_newest_open_request(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    assert lens.current is None

    lens.put(selection(note="Check the total", output_cell_id="chart"))
    assert lens.current is not None
    assert (lens.current.label, lens.current.channel, lens.current.cells) == (
        "S1",
        "selection",
        ("chart",),
    )

    chat = lens.open_request("Explain the chart", cells=["chart"], requester="ana")
    assert lens.current == chat
    assert (chat.channel, chat.label, chat.author, chat.mark) == (
        "chat",
        None,
        marimo_lens.Author("ana", kind="person"),
        None,
    )

    lens.resolve(chat, summary="Done.")
    assert lens.current is not None and lens.current.id == "selection-1"

    lens.resolve(lens.requests["S1"], summary="Done.")
    assert lens.current is None
    lens.close()


def test_a_request_is_a_detached_snapshot(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(note="Check the total", output_cell_id="chart"))
    held = lens.requests["S1"]

    lens.command(
        "selection.put",
        {
            "selection": selection(note="Check the average", output_cell_id="chart"),
            "expectedRevision": lens.revision,
            "imageAction": "clear",
            "commit": False,
        },
    )

    assert held.note == "Check the total"
    assert lens.requests["S1"].note == "Check the average"
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(held, "note", "changed")  # noqa: B010 - assign past the read-only field
    lens.close()


def test_a_selection_request_carries_its_mark(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    data = png(3, 2)
    lens.put(selection(note="Check the total", output_cell_id="chart"), image=data)

    request = lens.requests["S1"]
    mark = request.mark

    assert mark is not None
    assert mark == lens.marks["S1"]
    assert request.author == mark.author == marimo_lens.Author("Analyst", kind="person")
    assert mark.target == {
        "kind": "notebook",
        "cellIds": ["chart"],
        "documentId": "document-1",
        "documentPath": "/",
    }
    assert mark.at == (0.25, 0.75)
    assert mark.dom_hint is not None and mark.dom_hint["tag"] == "svg"
    assert mark.description == {"label": "Cell chart"}
    assert mark.image == data
    assert marimo_mime(mark.image) == (
        "image/png",
        "data:image/png;base64," + base64.b64encode(data).decode(),
    )
    assert repr(request) == (
        "Request('S1', selection, note='Check the total', cells=('chart',), "
        f"image={len(data):,} bytes)"
    )
    lens.close()


def test_public_classes_show_their_source_and_type_hints() -> None:
    for name in marimo_lens.__all__:
        value = getattr(marimo_lens, name)
        if isinstance(value, type) and value is not marimo_lens.LensError:
            assert inspect.getsource(value), name
            get_type_hints(value)


def test_lens_error_reads_as_part_of_the_package() -> None:
    assert marimo_lens.LensError.__module__ == "marimo_lens"


def test_requests_are_hashable_and_contain_their_keys(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection())
    request = lens.requests["S1"]

    assert {request, lens.requests["S1"]} == {request}
    assert "S1" in lens.requests
    assert "selection-1" in lens.requests
    assert "S2" not in lens.requests
    lens.close()


def test_a_key_that_is_one_id_and_another_label_is_ambiguous(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection())
    lens.put(selection(selection_id="S1", label="S2"))

    with pytest.raises(KeyError, match="Index by position"):
        lens.requests["S1"]
    lens.close()


def test_a_notebook_file_request_id_differs_from_a_selection_label(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py"
    path.write_text(
        "import marimo\napp = marimo.App()\n\n\n@app.cell\ndef total():\n"
        "    total = 1\n    return (total,)\n"
    )

    with pytest.raises(ValueError, match="differ from a selection label"):
        marimo_lens.files.read(path, marimo_lens.files.Selection(cell="total", id="S2"))
