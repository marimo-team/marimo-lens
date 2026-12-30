from __future__ import annotations

import copy
import itertools
import json
import os
import pathlib
from typing import Any, cast

import pytest
from marimo_lens import Author, LensError
from marimo_lens._adapters.ids import SequentialIds

from tests.support.browser import BrowserLens
from tests.support.factories import png, selection, snapshot_metadata
from tests.support.kernel import SALES, CodeModeCell, FakeNotebook

CLAUDE = Author("Claude", color="cyan")


def _payload(lens: BrowserLens, label: str) -> dict[str, Any]:
    return copy.deepcopy(
        next(item for item in lens.synced_selections() if item["label"] == label)
    )


def _put(
    lens: BrowserLens,
    value: dict[str, Any],
    *,
    image: bytes | None = None,
) -> dict[str, Any]:
    if image is not None:
        value = {
            **value,
            "snapshot": snapshot_metadata(image, selection_id=value["id"]),
        }
    return lens.respond(
        "selection.put",
        {
            "selection": value,
            "expectedRevision": lens.revision,
            "imageAction": "clear" if image is None else "replace",
            "commit": False,
        },
        buffers=() if image is None else [image],
    )


def _fail(lens: BrowserLens, label: str, reason: str) -> None:
    """Report that a browser view could not place the mark `label`."""

    failed = _payload(lens, label)
    failed["snapshot"] = {
        "status": "failed",
        "capturedAt": "2026-10-31T10:00:00Z",
        "error": reason,
    }
    assert _put(lens, failed)["ok"] is True


def test_a_person_is_blue_and_an_agent_keeps_the_color_its_name_picks() -> None:
    assert Author("Ana", kind="person").color == "blue"
    assert Author("Claude").color == "crimson"
    assert Author("Codex").color == "purple"
    assert Author("Gemini").color == "cyan"
    # The name picks the color, so the same agent gets it in every kernel.
    assert Author("Claude") == Author("Claude", color="crimson", kind="agent")
    assert Author("  claude ").color == Author("CLAUDE").color
    author = Author("  Claude   Code ", color="grass")
    assert (author.name, author.color) == ("Claude Code", "grass")


def test_agents_named_differently_usually_take_different_colors() -> None:
    names = [f"Agent {index}" for index in range(40)]

    colors = {Author(name).color for name in names}

    assert colors == {"purple", "crimson", "cyan", "grass"}


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (
            {"name": "Claude", "color": "#d97757"},
            "'purple', 'crimson', 'cyan', 'grass'",
        ),
        ({"name": "Claude", "color": "blue"}, "An agent's color"),
        (
            {"name": "Ana", "color": "cyan", "kind": "person"},
            "A person's color is one of 'blue'",
        ),
    ],
)
def test_an_author_names_the_mark_colors_it_accepts(
    arguments: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        Author(**arguments)


@pytest.mark.parametrize(
    ("arguments", "error"),
    [
        ({"name": "   "}, ValueError),
        ({"name": "﻿"}, ValueError),
        ({"name": "\ud800"}, ValueError),
        ({"name": "x" * 65}, ValueError),
        ({"name": "Claude", "color": "violet"}, ValueError),
        ({"name": "Claude", "color": 3}, TypeError),
        ({"name": "Claude", "kind": "bot"}, ValueError),
        ({"name": 3}, TypeError),
    ],
)
def test_an_author_rejects_a_blank_long_or_malformed_value(
    arguments: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        Author(**arguments)


def test_a_mark_points_at_an_output_and_asks_nothing(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    mark = lens.mark("cell-net", "Refunds drop here.", at=(0.2, 0.4), author=CLAUDE)
    whole = lens.mark(CodeModeCell("cell-net"), "All of it.")

    assert (mark.label, mark.author, mark.note, mark.cells, mark.at) == (
        "S2",
        CLAUDE,
        "Refunds drop here.",
        ("cell-net",),
        (0.2, 0.4),
    )
    assert mark.pending and mark.comments == ()
    assert whole.at == (0.0, 0.0, 1.0, 1.0) and whole.author == Author("Agent")
    assert [item.label for item in lens.marks] == ["S1", "S2", "S3"]
    assert [request.label for request in lens.requests] == ["S1"]
    assert lens.synced_state()["currentSelectionId"] == "selection-1"
    synced = _payload(lens, "S2")
    assert synced["author"] == {"kind": "agent", "name": "Claude", "color": "cyan"}
    assert synced["target"] == {"kind": "notebook", "cellIds": ["cell-net"]}
    assert synced["snapshot"] == {"status": "pending"}
    lens.close()


def test_a_mark_on_text_names_the_text_and_keeps_its_cell(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()

    mark = lens.mark("cell-net", "West fell 62%.", text=" West\n114 ", author=CLAUDE)

    assert _payload(lens, "S1")["target"] == {
        "kind": "notebook",
        "cellIds": ["cell-net"],
        "text": "West 114",
    }
    assert (mark.text, mark.cells, mark.at) == ("West 114", ("cell-net",), (0, 0, 1, 1))
    assert 'on "West 114"' in lens.brief(lens.open_request("What changed?"))
    lens.close()


def test_a_mark_the_browser_cannot_place_says_why_and_blocks_its_reveal(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.mark("cell-net", "West fell.", text="West", author=CLAUDE)
    reason = 'The output shows "West" in 2 places. Quote more of the text.'

    _fail(lens, "S1", reason)

    [mark] = lens.marks
    assert not mark.pending and mark.unavailable == reason
    assert f"unavailable={reason!r}" in repr(mark)
    with pytest.raises(LensError, match="shows there once the output renders it"):
        lens.mark("cell-net", "West fell.", text="West", author=CLAUDE)
    [diagnostic] = [item for item in lens.check() if item["code"] == "LV004"]
    assert diagnostic["severity"] == "warning"
    assert diagnostic["message"] == f"S1 by Claude cannot show: {reason}"
    with pytest.raises(LensError) as raised:
        lens.reveal("cell-net")
    assert raised.value.code == "mark_unavailable"
    assert reason in str(raised.value)
    lens.unmark(mark)
    lens.reveal("cell-net")
    lens.close()


def test_an_unavailable_mark_settles_its_image_when_its_text_shows(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.mark("cell-net", "West fell.", text="West", author=CLAUDE)
    _fail(lens, "S1", "The output does not show it.")
    shown = _payload(lens, "S1")
    shown["domHint"] = {"tag": "td", "text": "West"}

    lens.put(shown, image=png())

    [mark] = lens.marks
    assert (mark.unavailable, mark.image) == (None, png())
    assert mark.dom_hint == {"tag": "td", "text": "West"}
    lens.close()


@pytest.mark.parametrize(
    ("arguments", "error"),
    [
        ({"at": (0.5,)}, ValueError),
        ({"at": (0.9, 0.9, 0.5, 0.5)}, ValueError),
        ({"note": "   "}, ValueError),
        ({"text": "   "}, ValueError),
        ({"text": "x" * 257}, ValueError),
        ({"text": "West", "at": (0.5, 0.5)}, ValueError),
        ({"author": Author("Ana", kind="person")}, ValueError),
        ({"author": 3}, TypeError),
    ],
)
def test_a_mark_rejects_invalid_arguments(
    notebook: FakeNotebook, arguments: dict[str, Any], error: type[Exception]
) -> None:
    lens = BrowserLens()

    with pytest.raises(error):
        cast(Any, lens.mark)("cell-net", **{"note": "Here.", **arguments})
    assert lens.marks == ()
    lens.close()


def test_a_mark_on_a_cell_the_notebook_lacks_is_refused(notebook: FakeNotebook) -> None:
    lens = BrowserLens()

    with pytest.raises(LensError) as raised:
        lens.mark("cell-missing", "Here.")

    assert raised.value.code == "cell_not_found"
    lens.close()


def test_an_agents_mark_stays_out_of_checks_text_and_the_record(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    mark = lens.mark("cell-net", "Refunds drop here.", author=CLAUDE)

    lens.resolve(lens.requests["S1"], summary="Explained the dip.")

    assert [row["id"] for row in lens.history()] == ["selection-1"]
    assert [item.label for item in lens.marks] == ["S2"]
    assert [row["id"] for row in lens.synced_requests()] == ["selection-1"]
    assert all(item["requestId"] != mark.id for item in lens.check())
    assert "Refunds drop here." not in lens.text()
    lens.close()


def test_a_comment_shows_under_the_requests_mark_and_leaves_it_valid(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    held = lens.requests["S1"]

    mark = lens.comment(held, "Refunds tripled in June.", author=CLAUDE)

    [comment] = mark.comments
    assert (comment.author, comment.text) == (CLAUDE, "Refunds tripled in June.")
    request = lens.requests["S1"]
    assert request.mark is not None and request.mark.comments == (comment,)
    assert [
        (item["author"]["name"], item["text"])
        for item in lens.synced_selections()[0]["comments"]
    ] == [("Claude", "Refunds tripled in June.")]
    lens.resolve(held, summary="Explained the dip.")
    assert lens.requests == ()
    lens.close()


def test_a_comment_on_an_agents_mark_defaults_to_the_agent(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.", author=CLAUDE)

    commented = lens.comment(mark, "Confirmed against the raw column.")

    assert [(item.author, item.text) for item in commented.comments] == [
        (Author("Agent"), "Confirmed against the raw column.")
    ]
    lens.close()


@pytest.mark.parametrize(
    ("author", "error"),
    [(None, "no mark"), (Author("Ana", kind="person"), "kind='person'")],
)
def test_a_comment_needs_a_mark_and_an_agent_author(
    notebook: FakeNotebook, author: Author | None, error: str
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    target = (
        lens.open_request("Explain the dip") if author is None else lens.requests[0]
    )

    with pytest.raises(ValueError, match=error):
        lens.comment(target, "Looking.", author=author)
    assert lens.marks["S1"].comments == ()
    lens.close()


def test_a_mark_keeps_up_to_32_comments(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Here.")
    for index in range(32):
        mark = lens.comment(mark, f"Comment {index}.")

    with pytest.raises(LensError) as raised:
        lens.comment(mark, "One more.")

    assert raised.value.code == "comment_limit_reached"
    assert len(lens.marks["S1"].comments) == 32
    lens.close()


def test_unmark_removes_only_an_agents_mark(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    mark = lens.mark("cell-net", "Here.")

    with pytest.raises(LensError) as raised:
        lens.unmark(lens.marks["S1"])
    lens.unmark(mark)

    assert raised.value.code == "mark_is_request"
    assert [item.label for item in lens.marks] == ["S1"]
    assert [item["label"] for item in lens.synced_selections()] == ["S1"]
    lens.close()


@pytest.mark.parametrize(
    "change",
    [
        lambda value: value.update(note="Edited in the browser."),
        lambda value: value.update(anchor={"kind": "point", "x": 0.9, "y": 0.9}),
        lambda value: value.update(
            anchor={
                **value["anchor"],
                "x": 0.1,
                "frame": {
                    "path": "svg",
                    "bounds": {"x": 0, "y": 0, "width": 1, "height": 1},
                },
            }
        ),
    ],
    ids=["note", "anchor", "anchor-while-framing"],
)
def test_the_browser_cannot_edit_an_agents_mark(
    notebook: FakeNotebook, change: Any
) -> None:
    lens = BrowserLens()
    lens.mark("cell-net", "Refunds drop here.", at=(0.2, 0.4), author=CLAUDE)
    edited = _payload(lens, "S1")
    change(edited)

    assert _put(lens, edited)["error"]["code"] == "selection_read_only"
    assert lens.marks["S1"].note == "Refunds drop here."
    lens.close()


def test_an_agents_mark_settles_the_part_it_lands_on_once(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.mark("cell-net", "Refunds drop here.", at=(0.2, 0.4), author=CLAUDE)
    placed = _payload(lens, "S1")
    placed["part"] = "revenue-chart"

    assert _put(lens, placed, image=png(2, 2))["ok"] is True

    assert _payload(lens, "S1")["part"] == "revenue-chart"
    moved = _payload(lens, "S1")
    moved["part"] = "cost-chart"
    refused = lens.respond(
        "selection.put",
        {
            "selection": moved,
            "expectedRevision": lens.revision,
            "imageAction": "preserve",
            "commit": False,
        },
    )
    assert refused["error"]["code"] == "selection_read_only"
    lens.close()


def test_an_agents_mark_settles_on_the_element_under_it_once(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.mark(
        "cell-net", "The tail starts here.", at=(0.4, 0.44, 0.5, 0.2), author=CLAUDE
    )
    frame = {
        "path": "div > svg",
        "bounds": {"x": 0.02, "y": 0.0, "width": 0.7, "height": 1.0},
    }
    framed = _payload(lens, "S1")
    framed["anchor"] = {**framed["anchor"], "frame": frame}
    framed["domHint"] = {"tag": "text", "text": "n=834"}
    first = png(2, 2)

    assert _put(lens, framed, image=first)["ok"] is True

    assert lens.synced_state()["currentSelectionId"] is None
    assert lens.marks["S1"].at == (0.4, 0.44, 0.5, 0.2)
    assert lens.marks["S1"].author == CLAUDE
    assert _payload(lens, "S1")["anchor"]["frame"] == frame
    moved = _payload(lens, "S1")
    moved["anchor"] = {**moved["anchor"], "frame": {**frame, "path": "canvas"}}
    reframed = lens.respond(
        "selection.put",
        {
            "selection": moved,
            "expectedRevision": lens.revision,
            "imageAction": "preserve",
            "commit": False,
        },
    )
    assert reframed["error"]["code"] == "selection_read_only"
    assert _put(lens, _payload(lens, "S1"), image=png(3, 3))["error"]["code"] == (
        "selection_read_only"
    )
    failed = _payload(lens, "S1")
    failed["snapshot"] = {"status": "failed", "capturedAt": "2026-07-14T12:00:00Z"}
    assert _put(lens, failed)["error"]["code"] == "selection_read_only"
    assert lens.marks["S1"].image == first
    lens.command(
        "selection.delete",
        {"selectionId": lens.marks["S1"].id, "expectedRevision": lens.revision},
    )
    assert lens.marks == ()
    lens.close()


def test_a_browser_put_keeps_the_kernels_author_and_comments(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.comment(lens.requests["S1"], "Refunds tripled in June.", author=CLAUDE)
    edited = _payload(lens, "S1")
    edited.update(
        note="Is it the refunds?",
        author={"kind": "agent", "name": "Mallory", "color": "grass"},
        comments=[],
    )

    assert _put(lens, edited)["ok"] is True

    [synced] = lens.synced_selections()
    assert synced["note"] == "Is it the refunds?"
    assert synced["author"] == {"kind": "person", "name": "Analyst", "color": "blue"}
    assert [item["text"] for item in synced["comments"]] == ["Refunds tripled in June."]
    lens.close()


def test_a_reopened_selection_is_the_analysts_without_comments(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.comment(lens.requests["S1"], "Refunds tripled in June.", author=CLAUDE)
    lens.resolve(lens.requests["S1"], summary="Explained the dip.")
    [entry] = lens.synced_requests()

    lens.command(
        "selection.reopen",
        {
            "selectionId": "selection-1",
            "opening": entry["opening"],
            "documentId": "document-1",
            "documentPath": "/",
            "expectedRevision": lens.revision,
        },
    )

    [reopened] = lens.synced_selections()
    assert reopened["author"] == {
        "kind": "person",
        "name": "Analyst",
        "color": "blue",
    }
    assert reopened["comments"] == []
    lens.close()


def test_a_reveal_points_at_a_mark(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.", author=CLAUDE)

    lens.reveal(mark, duration_ms=1_000)

    assert lens.sent[-1][0]["payload"]["steps"][0]["address"] == {
        "kind": "selection",
        "selectionId": mark.id,
        "revision": lens.revision,
        "label": mark.label,
        "target": {"kind": "notebook", "cellIds": ["cell-net"]},
    }
    lens.close()


def test_attention_on_a_removed_mark_is_refused(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.")
    lens.unmark(mark)

    with pytest.raises(LensError) as raised:
        lens.reveal(mark, duration_ms=1_000)

    assert raised.value.code == "mark_not_found"
    lens.close()


@pytest.mark.parametrize("call", ["comment", "unmark", "reveal"])
def test_a_call_on_a_removed_mark_says_the_mark_is_gone(
    notebook: FakeNotebook, call: str
) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.")
    lens.unmark(mark)

    with pytest.raises(LensError) as raised:
        if call == "comment":
            lens.comment(mark, "Still true after the rerun.")
        else:
            getattr(lens, call)(mark)

    assert raised.value.code == "mark_not_found"
    assert "lens.marks" in str(raised.value)
    lens.close()


def test_a_mark_past_the_lens_s_64_open_marks_is_a_mark_limit(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    for index in range(64):
        lens.put(
            selection(
                selection_id=f"selection-{index + 1}",
                label=f"S{index + 1}",
                output_cell_id="cell-chart",
            )
        )

    with pytest.raises(LensError) as raised:
        lens.mark("cell-net", "Refunds drop here.")

    assert raised.value.code == "mark_limit_reached"
    assert "resolve an answered request" in str(raised.value)
    lens.close()


def test_history_takes_a_mark_as_its_cells(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.")

    assert lens.history(mark) == lens.history("cell-net")
    lens.close()


def test_the_brief_lists_the_requests_comments_and_nearby_agent_marks(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.comment(lens.requests["S1"], "Refunds tripled in June.", author=CLAUDE)
    lens.mark("cell-net", "Refunds drop here.", author=CLAUDE)

    brief = lens.brief()

    assert (
        'Comments on its mark, oldest first:\n- Claude: "Refunds tripled in June."'
        in brief
    )
    assert (
        "Marks agents left on these cells and upstream:\n- S2 by Claude on `cell-net`"
        in brief
    )
    assert '"Refunds drop here."' in brief
    lens.close()


def test_the_brief_of_a_request_without_cells_lists_every_agent_mark(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.mark("cell-net", "Refunds drop here.", author=CLAUDE)
    chat = lens.open_request("Summarize the notebook")

    assert "Marks agents left anywhere:\n- S1 by Claude" in lens.brief(chat)
    lens.close()


def test_agent_mark_labels_follow_the_analysts_labels(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))

    mark = lens.mark("cell-net", "Refunds drop here.")

    assert lens.requests["S1"].label == "S1"
    assert mark.label == "S2"
    lens.close()


def test_agent_mark_labels_continue_after_the_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    lens.put(selection(selection_id="s1", output_cell_id="cell-chart"))
    lens.resolve(lens.requests["s1"], summary="Done.")
    lens.close()
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES))

    restarted = BrowserLens(displayed=False)

    assert restarted.mark("cell-net", "Refunds drop here.").label == "S2"
    restarted.close()


def test_agents_keep_up_to_32_marks(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    for index in range(32):
        lens.mark("cell-net", f"Mark {index}.", at=(index / 32, 0.5))

    with pytest.raises(LensError) as raised:
        lens.mark("cell-net", "One more.", at=(0.5, 0.9))

    assert raised.value.code == "mark_limit_reached"
    assert "lens.unmark()" in str(raised.value)
    assert len(lens.marks) == 32
    lens.close()


def test_an_author_marks_one_place_once(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    place = (0.2, 0.3, 0.4, 0.5)
    lens.mark("cell-net", "Dots cluster under 100 turns.", at=place, author="Copilot")

    with pytest.raises(LensError) as raised:
        lens.mark("cell-net", "Medians sit near 50.", at=place, author="Copilot")
    other = lens.mark("cell-net", "Another reviewer.", at=place, author="Reviewer")

    assert raised.value.code == "mark_exists"
    assert "lens.comment(lens.marks['S1']" in str(raised.value)
    assert [mark.label for mark in lens.marks] == ["S1", other.label]
    lens.close()


@pytest.mark.parametrize("verb", ["mark", "comment"])
def test_agent_writes_leave_the_analyst_room_to_select(
    notebook: FakeNotebook, verb: str
) -> None:
    lens = BrowserLens()
    mark = lens.mark("cell-net", "Refunds drop here.")
    with pytest.raises(LensError) as raised:
        for index in range(32):
            if verb == "mark":
                lens.mark("cell-net", "x" * 4_000, at=(index / 32, 0.5))
            else:
                mark = lens.comment(mark, "z" * 4_000)

    assert raised.value.code == "mark_context_limit"
    assert "lens.unmark()" in str(raised.value)
    lens.put(
        selection(selection_id="analyst", note="y" * 4_000, output_cell_id="cell-chart")
    )
    assert lens.requests["analyst"].note == "y" * 4_000
    lens.close()


def test_the_browser_cannot_make_an_agents_mark_current(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    mark = lens.mark("cell-net", "Refunds drop here.")

    response = lens.respond(
        "selection.activate",
        {"selectionId": mark.id, "expectedRevision": lens.revision},
    )

    assert response["error"]["code"] == "mark_not_request"
    assert lens.synced_state()["currentSelectionId"] == "selection-1"
    lens.close()


def test_the_analyst_acknowledges_an_agents_mark_and_its_agent_reads_it(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.mark("cell-net", "Refunds drop here.", at=(0.2, 0.4), author=CLAUDE)

    def acknowledge(label: str) -> dict[str, Any]:
        return lens.respond(
            "selection.acknowledge",
            {
                "selectionId": _payload(lens, label)["id"],
                "expectedRevision": lens.revision,
            },
        )

    assert lens.marks["S2"].acknowledged_at is None
    assert acknowledge("S2")["ok"] is True
    acknowledged_at = lens.marks["S2"].acknowledged_at
    assert acknowledged_at is not None
    assert "acknowledged" in repr(lens.marks["S2"])
    # The browser settles the mark's image after it was acknowledged.
    assert _put(lens, _payload(lens, "S2"), image=png())["ok"] is True
    assert acknowledge("S2")["ok"] is True
    assert lens.marks["S2"].acknowledged_at == acknowledged_at
    assert acknowledge("S1")["error"]["code"] == "mark_is_request"
    assert lens.marks["S1"].acknowledged_at is None
    lens.close()


@pytest.mark.parametrize(
    "change",
    [
        {"note": "Check the other bar"},
        {"anchor": {"kind": "point", "x": 0.6, "y": 0.4}},
    ],
)
def test_a_mark_the_analyst_changed_since_it_was_read_is_refused(
    notebook: FakeNotebook, change: dict[str, Any]
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    held = lens.marks["S1"]
    lens.put({**selection(output_cell_id="cell-chart"), **change})

    with pytest.raises(LensError) as raised:
        lens.reveal(held, duration_ms=1_000)

    assert raised.value.code == "revision_conflict"
    assert "lens.marks['S1']" in str(raised.value)
    lens.close()


def test_marks_read_before_an_unrelated_change_still_act(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.put(selection(output_cell_id="cell-chart"))
    lens.mark("cell-net", "Refunds drop here.")
    analyst, agent = lens.marks
    lens.put(
        selection(selection_id="selection-2", label="S3", output_cell_id="cell-chart")
    )

    lens.reveal([analyst, agent], duration_ms=1_000)

    steps = lens.sent[-1][0]["payload"]["steps"]
    assert [step["address"]["selectionId"] for step in steps] == [analyst.id, agent.id]
    assert {step["address"]["revision"] for step in steps} == {lens.revision}
    lens.close()


def test_selection_state_matches_the_browser_fixture(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    import marimo_lens._core.services.session as session_module

    ticks = itertools.count(1)
    monkeypatch.setattr(
        session_module, "utcnow", lambda: f"2026-07-14T12:00:{next(ticks):02}+00:00"
    )
    monkeypatch.setattr("marimo_lens._compose.kernel.random_ids", SequentialIds())
    lens = BrowserLens()
    lens.put(
        selection(
            selection_id="s1", note="Central looks off", output_cell_id="cell-chart"
        )
    )
    lens.comment(lens.requests["S1"], "Refunds tripled in June.", author=CLAUDE)
    mark = lens.mark("cell-net", "Refunds drop here.", at=(0.2, 0.4), author=CLAUDE)
    lens.comment(mark, "Confirmed.", author=Author("Reviewer", color="grass"))
    lens.command(
        "selection.acknowledge",
        {"selectionId": mark.id, "expectedRevision": lens.revision},
    )

    # The protocol tests parse this file with the browser's state parser.
    # Rewrite it with LENS_UPDATE_FIXTURES=1, then run `vp run format`.
    path = (
        pathlib.Path(__file__).parents[2]
        / "protocol"
        / "tests"
        / "selection-state.json"
    )
    state = lens.synced_state()
    if os.environ.get("LENS_UPDATE_FIXTURES") == "1":
        path.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    assert state == json.loads(path.read_text(encoding="utf-8"))
    lens.close()


def _made_in(document_id: str, **keys: str) -> dict[str, Any]:
    """A target on `cell-net` made in `document_id` under the host's keys."""

    return {
        "kind": "notebook",
        "cellIds": ["cell-net"],
        "documentId": document_id,
        "documentPath": "/",
        **keys,
    }


def _captured_in(lens: BrowserLens, cell: str, *, view: Any) -> str:
    """Start `cell_image(cell, view=view)` and return the view it asks."""

    with pytest.raises(LensError) as pending:
        lens.cell_image(cell, view=view)
    assert pending.value.code == "capture_pending"
    commands = [
        content for content, _ in lens.sent if content.get("type") == "output.capture"
    ]
    return cast(str, commands[-1]["payload"]["viewId"])


def test_a_mark_with_a_view_belongs_to_that_document(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.display(
        "page", document_path="/apps/sales", view_key="studio:sales", source_key="s.py"
    )

    mark = lens.mark(
        "cell-net", "Central dips.", at=(0.4, 0.3), author=CLAUDE, view="studio:sales"
    )

    assert mark.target == {
        "kind": "notebook",
        "cellIds": ["cell-net"],
        "documentId": "document:page",
        "documentPath": "/apps/sales",
        "viewKey": "studio:sales",
        "sourceKey": "s.py",
    }
    assert _payload(lens, "S1")["target"] == mark.target
    assert _captured_in(lens, "cell-net", view=mark) == "page"
    lens.close()


def test_a_place_needs_a_view_while_several_documents_show_the_lens(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.display("page", view_key="studio:sales")

    with pytest.raises(LensError) as raised:
        lens.mark("cell-net", "Central dips.", at=(0.4, 0.3), author=CLAUDE)

    assert raised.value.code == "view_ambiguous"
    assert "'document:view-1' at /, 'studio:sales' at /" in str(raised.value)
    assert lens.marks == ()
    on_text = lens.mark("cell-net", "West fell.", text="West", author=CLAUDE)
    whole = lens.mark("cell-net", "All of it.", author=CLAUDE)
    assert "documentId" not in on_text.target
    assert "documentId" not in whole.target
    lens.close()


def test_a_place_belongs_to_the_one_document_that_answers(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(displayed=False)
    lens.display("a", document_id="document-1", view_key="studio:costs")
    lens.display("b", document_id="document-2", view_key="studio:sales")
    lens.answer("b")

    mark = lens.mark("cell-net", "Central dips.", at=(0.4, 0.3), author=CLAUDE)
    lens.answer("a")
    with pytest.raises(LensError) as raised:
        lens.mark("cell-net", "Here.", at=(0.5, 0.3), author=CLAUDE)

    # Page `a` lays the output out its own way, so the mark stays out of it.
    assert mark.target == _made_in("document-2", viewKey="studio:sales")
    assert _captured_in(lens, "cell-net", view=mark) == "b"
    assert raised.value.code == "view_ambiguous"
    lens.close()


def test_views_in_one_document_share_its_layout(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.display("second", document_id="document:view-1")

    mark = lens.mark("cell-net", "Central dips.", at=(0.4, 0.3), author=CLAUDE)

    assert mark.target == {"kind": "notebook", "cellIds": ["cell-net"]}
    lens.close()


def test_a_mark_s_view_names_one_open_view(notebook: FakeNotebook) -> None:
    lens = BrowserLens(displayed=False)
    lens.display("tab-1", view_key="studio:sales")
    lens.display("tab-2", view_key="studio:sales")

    with pytest.raises(LensError) as twice:
        lens.mark("cell-net", "Here.", at=(0.4, 0.3), view="studio:sales")
    with pytest.raises(LensError) as unknown:
        lens.mark("cell-net", "Here.", at=(0.4, 0.3), view="studio:costs")
    lens.hide("tab-2")
    with pytest.raises(LensError) as closed:
        lens.mark("cell-net", "Here.", at=(0.4, 0.3), view="document:tab-2")

    assert twice.value.code == "view_ambiguous"
    assert "'document:tab-1' at /, 'document:tab-2' at /" in str(twice.value)
    assert (unknown.value.code, closed.value.code) == (
        "view_unavailable",
        "view_unavailable",
    )
    assert "'studio:sales' at /" in str(closed.value)
    assert lens.marks == ()
    lens.close()


def test_a_mark_takes_the_view_a_request_was_made_in(notebook: FakeNotebook) -> None:
    lens = BrowserLens()
    lens.display("notebook", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_made_in("document-1", viewKey="studio:sales")))
    request = lens.requests["S1"]

    mark = lens.mark("cell-net", "Here.", at=(0.4, 0.3), author=CLAUDE, view=request)
    lens.hide("notebook")
    with pytest.raises(LensError) as closed:
        lens.mark("cell-net", "There.", at=(0.5, 0.3), author=CLAUDE, view=request)
    lens.display("reloaded", document_id="document-2", view_key="studio:sales")
    again = lens.mark("cell-net", "There.", at=(0.5, 0.3), author=CLAUDE, view=request)

    assert mark.target == _made_in("document-1", viewKey="studio:sales")
    assert closed.value.code == "view_unavailable"
    assert "S1 was made in is closed" in str(closed.value)
    assert again.target == _made_in("document-2", viewKey="studio:sales")
    lens.close()


def test_a_mark_skips_a_request_s_document_once_that_shows_another_view(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(displayed=False)
    lens.display("sales", document_id="document-1", view_key="studio:sales")
    lens.put(selection(target=_made_in("document-1", viewKey="studio:sales")))
    request = lens.requests["S1"]
    lens.hide("sales")
    lens.display("costs", document_id="document-1", view_key="studio:costs")

    with pytest.raises(LensError) as repurposed:
        lens.mark("cell-net", "Here.", at=(0.4, 0.3), author=CLAUDE, view=request)
    assert repurposed.value.code == "view_unavailable"
    assert [mark.label for mark in lens.marks] == ["S1"]

    lens.display("reloaded", document_id="document-2", view_key="studio:sales")
    mark = lens.mark("cell-net", "Here.", at=(0.4, 0.3), author=CLAUDE, view=request)

    assert mark.target == _made_in("document-2", viewKey="studio:sales")
    assert _captured_in(lens, "cell-net", view=mark) == "reloaded"
    lens.close()


def test_a_selection_without_a_document_picks_a_view_by_the_keys_it_names(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.display("page", view_key="studio:sales")
    keyed = {"kind": "notebook", "cellIds": ["cell-net"], "viewKey": "studio:sales"}
    lens.put(selection(target=keyed))
    request = lens.requests["S1"]
    everywhere = lens.mark("cell-net", "All of it.", author=CLAUDE)

    mark = lens.mark("cell-net", "Here.", at=(0.4, 0.3), author=CLAUDE, view=request)

    assert mark.target == {
        "kind": "notebook",
        "cellIds": ["cell-net"],
        "documentId": "document:page",
        "documentPath": "/",
        "viewKey": "studio:sales",
    }
    with pytest.raises(ValueError, match="S2 names none"):
        lens.mark("cell-net", "Here.", at=(0.4, 0.3), view=everywhere)
    lens.close()


def test_a_mark_without_a_browser_shows_wherever_its_cell_renders(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens(displayed=False)

    mark = lens.mark("cell-net", "Central dips.", at=(0.4, 0.3), author=CLAUDE)
    with pytest.raises(LensError) as raised:
        lens.mark("cell-net", "Here.", at=(0.5, 0.3), view="studio:sales")

    assert mark.target == {"kind": "notebook", "cellIds": ["cell-net"]}
    assert raised.value.code == "browser_unavailable"
    lens.close()


def test_a_browser_cannot_move_a_mark_to_another_document(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    lens.display("page")
    lens.mark("cell-net", "Here.", at=(0.4, 0.3), author=CLAUDE, view="document:page")
    moved = _payload(lens, "S1")
    moved["target"] = _made_in("document:view-1")

    assert _put(lens, moved, image=png())["error"]["code"] == (
        "selection_identity_changed"
    )
    assert lens.marks["S1"].pending
    assert _put(lens, _payload(lens, "S1"), image=png())["ok"] is True
    assert lens.marks["S1"].image == png()
    assert lens.marks["S1"].target == _made_in("document:page")
    lens.close()


@pytest.mark.parametrize(
    ("view", "error"),
    [(1, TypeError), ("", ValueError), ("x" * 129, ValueError)],
)
def test_a_mark_validates_its_view(
    notebook: FakeNotebook, view: object, error: type[Exception]
) -> None:
    lens = BrowserLens()

    with pytest.raises(error):
        lens.mark("cell-net", "Here.", view=cast(Any, view))
    assert lens.marks == ()
    lens.close()
