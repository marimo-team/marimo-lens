"""Only a person sets a recorded request's standing, on every path into the record."""

from __future__ import annotations

import json
import pathlib

import pytest
from marimo_lens._adapters.ids import random_ids
from marimo_lens._core.identity import agent, named_person
from marimo_lens._core.record import standing
from marimo_lens._core.record.lines import (
    READ_SCHEMA,
    STANDING_SCHEMA,
    RecordActor,
    ResolvedLine,
    event_id,
)
from marimo_lens._core.record.read import RecordHealth, RecordRead

from tests.support.browser import BrowserLens
from tests.support.factories import record_lines, resolution, selection
from tests.support.kernel import FakeNotebook


def _resolved(lens: BrowserLens) -> None:
    lens.put(selection(output_cell_id="cell-chart"))
    lens.resolve(lens.requests["selection-1"], summary="Done.")


def _write(
    tmp_path: pathlib.Path, value: str, author: RecordActor, *, event: str | None = None
) -> None:
    """Append a standing line as any writer of the record file could, unchecked."""

    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    line = {
        "schema": STANDING_SCHEMA,
        "id": event or event_id(random_ids),
        "request": "selection-1",
        "standing": value,
        "author": author.model_dump(mode="json"),
        "quote": None,
        "at": "2026-10-21T11:00:00+00:00",
        "proposal": None,
        "supersedes": [],
    }
    with record.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")


def test_a_standing_line_an_agent_wrote_is_an_unreadable_record_line(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _resolved(lens)
    _write(tmp_path, "withdrawn", agent("Claude"))

    [row] = lens.history()

    assert row["channel"] == "selection"
    assert row["standing"] is None
    assert [item["code"] for item in lens.check()] == ["LR001"]


def test_an_agent_s_standing_line_leaves_a_person_s_line_with_its_id_alone(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _resolved(lens)
    shared = event_id(random_ids)
    _write(tmp_path, "withdrawn", agent("Claude"), event=shared)
    _write(tmp_path, "confirmed", named_person("Ana"), event=shared)

    [row] = lens.history()

    assert row["channel"] == "selection"
    assert row["standing"] is not None
    assert (row["standing"]["value"], row["standing"]["author"]["name"]) == (
        "confirmed",
        "Ana",
    )
    assert [item["code"] for item in lens.check()] == ["LR001"]


def test_a_person_s_standing_line_holds(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _resolved(lens)
    _write(tmp_path, "withdrawn", named_person("Ana"))

    [row] = lens.history()

    assert row["channel"] == "selection"
    assert row["standing"] is not None
    assert (row["standing"]["value"], row["standing"]["author"]["name"]) == (
        "withdrawn",
        "Ana",
    )


def test_an_agent_cannot_state_a_standing() -> None:
    [line] = resolution(
        "chat-1", {"cell-net": "net = 1"}, {"cell-net": "net = 2"}
    ).lines
    assert isinstance(line, ResolvedLine)
    read = RecordRead(health=RecordHealth("session"), resolved=(line,))

    with pytest.raises(ValueError, match="Only a person"):
        standing.stand(
            read,
            "chat-1",
            "withdrawn",
            by=agent("Claude"),
            at="2026-10-21T11:00:00+00:00",
            event=event_id(random_ids),
        )


def test_an_answer_adopts_the_latest_matching_proposal_and_marks_the_reply_read(
    notebook: FakeNotebook,
) -> None:
    lens = BrowserLens()
    _resolved(lens)
    lens.propose_standing("S1", "confirmed", quote="Keep it.")
    lens.propose_standing("S1", "confirmed", quote="Keep the filter.")
    lens.state_standing("selection-1", "confirmed")

    [row] = lens.history()
    assert row["channel"] == "selection"
    assert row["standing"] is not None
    assert row["standing"]["quote"] == "Keep the filter."
    assert row["proposal"] is None
    assert (row["state"], row["readAt"]) == ("read", row["standing"]["setAt"])


def test_an_agent_cannot_mark_its_own_reply_read(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    _resolved(lens)
    [reply] = record_lines(tmp_path / "sales.py")
    read = {
        "schema": READ_SCHEMA,
        "id": event_id(random_ids),
        "request": reply["request"],
        "subject": "reply",
        "resolution": reply["id"],
        "by": agent("Claude").model_dump(mode="json"),
        "at": reply["at"],
    }
    record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    with record.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(read) + "\n")

    [row] = lens.history()
    assert row["channel"] == "selection"
    assert (row["state"], row["readAt"]) == ("replied", None)
    assert [item["code"] for item in lens.check()] == ["LR001"]
