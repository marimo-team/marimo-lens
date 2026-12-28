from __future__ import annotations

from typing import Literal

import pytest
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)
from marimo_lens import LensError

from tests.support.browser import BrowserLens
from tests.support.factories import requested, selection
from tests.support.kernel import FakeNotebook
from tests.support.strategies import NOTES

Index = st.integers(0, 100)
Standing = Literal["confirmed", "withdrawn"] | None


class Session(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.patch = pytest.MonkeyPatch()
        self.notebook = FakeNotebook(self.patch, None, {"a": "x = 0"})
        self.lens = BrowserLens(record="session")
        self.open: dict[str, str] = {}
        self.resolutions: dict[tuple[str, str], str] = {}
        self.read_openings: set[str] = set()
        self.latest: dict[str, str] = {}
        self.marks: dict[str, bool] = {}
        self.standing: dict[str, Standing] = {}
        self.pending: dict[str, Standing] = {}
        self.count = 0

    @initialize(existing_marks=st.sampled_from([0, 1, 31, 33]))
    def start_with_marks(self, existing_marks: int) -> None:
        for _ in range(existing_marks):
            self.mark()

    def teardown(self) -> None:
        self.lens.close()
        self.patch.undo()

    @precondition(lambda self: len(self.open) < 6)
    @rule(note=NOTES)
    def select(self, note: str) -> None:
        self.count += 1
        key = f"req-{self.count}"
        self.lens.put(
            selection(
                selection_id=key,
                label=self.lens.synced_state()["nextLabel"],
                note=note,
                output_cell_id="a",
            )
        )
        self.open[key] = note

    @precondition(lambda self: bool(self.open))
    @rule(index=Index, note=NOTES)
    def save_note(self, index: int, note: str) -> None:
        key = list(self.open)[index % len(self.open)]
        value = next(s for s in self.lens.synced_selections() if s["id"] == key)
        self.lens.command(
            "selection.put",
            {
                "selection": {**value, "note": note},
                "expectedRevision": self.lens.revision,
                "imageAction": "preserve",
                "commit": True,
            },
        )
        self.open[key] = note

    @precondition(lambda self: bool(self.open))
    @rule(
        index=Index,
        command=st.sampled_from(
            ["selection.activate", "selection.delete", "selection.put"]
        ),
    )
    def stale_mutation(self, index: int, command: str) -> None:
        key = list(self.open)[index % len(self.open)]
        before = self.lens.synced_state()
        revision = self.lens.revision
        if command == "selection.put":
            value = next(s for s in self.lens.synced_selections() if s["id"] == key)
            payload = {
                "selection": {**value, "note": "stale update"},
                "imageAction": "preserve",
                "commit": True,
            }
        else:
            payload = {"selectionId": key}
        assert (
            self.lens.refused(command, {**payload, "expectedRevision": revision - 1})
            == "revision_conflict"
        )
        assert self.lens.synced_state() == before

    @precondition(lambda self: bool(self.open))
    @rule(index=Index, edit=st.booleans())
    def resolve(self, index: int, edit: bool) -> None:
        key = list(self.open)[index % len(self.open)]
        if edit:
            self.notebook.set("a", f"x = {len(self.resolutions) + 1}")
        request = self.lens.requests[key]
        self.lens.resolve(request, summary="Done")
        self.resolutions[key, request.opening] = self.open.pop(key)
        self.latest[key] = request.opening

    @precondition(lambda self: bool(self.latest))
    @rule(index=Index)
    def reopen(self, index: int) -> None:
        key = list(self.latest)[index % len(self.latest)]
        opening = self.latest.pop(key)
        self.lens.command(
            "selection.reopen",
            {
                "selectionId": key,
                "opening": opening,
                "documentId": "doc",
                "documentPath": "/",
                "expectedRevision": self.lens.revision,
            },
        )
        self.open[key] = self.resolutions[key, opening]

    @property
    def replied(self) -> list[str]:
        return [
            opening
            for opening in self.latest.values()
            if opening not in self.read_openings
        ]

    @precondition(lambda self: bool(self.replied))
    @rule(index=Index)
    def read(self, index: int) -> None:
        replied = self.replied
        opening = replied[index % len(replied)]
        self.lens.command("request.read", {"opening": opening})
        self.read_openings.add(opening)

    @rule()
    def mark(self) -> None:
        if len(self.marks) == 32:
            with pytest.raises(LensError) as raised:
                self.lens.mark("a", "Another column", text="Column 33")
            assert raised.value.code == "mark_limit_reached"
        else:
            mark = self.lens.mark(
                "a", "Check the total", text=f"Column {len(self.marks) + 1}"
            )
            self.marks[mark.id] = False

    @precondition(lambda self: bool(self.marks))
    @rule(index=Index)
    def acknowledge_mark(self, index: int) -> None:
        key = list(self.marks)[index % len(self.marks)]
        self.lens.command(
            "selection.acknowledge",
            {"selectionId": key, "expectedRevision": self.lens.revision},
        )
        self.marks[key] = True

    @precondition(lambda self: bool(self.latest))
    @rule(index=Index, value=st.sampled_from(["confirmed", "withdrawn"]))
    def propose(self, index: int, value: Literal["confirmed", "withdrawn"]) -> None:
        key = list(self.latest)[index % len(self.latest)]
        if key in self.pending:
            return
        before = [row["changes"] for row in self.lens.history()]
        self.lens.propose_standing(key, value, quote="Apply my decision", author="Lee")
        self.pending[key] = value
        assert [row["changes"] for row in self.lens.history()] == before

    @precondition(lambda self: bool(self.latest))
    @rule(index=Index, value=st.sampled_from(["confirmed", "withdrawn", None]))
    def set_standing(self, index: int, value: Standing) -> None:
        key = list(self.latest)[index % len(self.latest)]
        before = [row["changes"] for row in self.lens.history()]
        self.lens.command(
            "standing.set",
            {"requestId": key, "opening": self.latest[key], "standing": value},
        )
        self.pending.pop(key, None)
        self.read_openings.add(self.latest[key])
        self.standing[key] = value
        assert [row["changes"] for row in self.lens.history()] == before

    @invariant()
    def views_agree_with_the_analyst_actions(self) -> None:
        assert {r.id: r.note for r in self.lens.requests} == self.open
        assert {
            m.id: m.acknowledged_at is not None
            for m in self.lens.marks
            if m.author.kind == "agent"
        } == self.marks
        assert len(self.marks) <= 32
        history = requested(self.lens.history())
        assert [(row["id"], row["opening"], row["note"]) for row in history] == [
            (key, opening, note) for (key, opening), note in self.resolutions.items()
        ]
        for row in history:
            read = row["opening"] in self.read_openings
            assert row["state"] == ("read" if read else "replied")
            assert (row["readAt"] is not None) == read
            standing = row["standing"]
            assert (
                None if standing is None else standing["value"]
            ) == self.standing.get(row["id"])
            if standing is not None:
                assert standing["author"]["kind"] == "person"
        rows = self.lens.synced_requests()
        assert len(rows) == len(self.latest)
        assert {row["id"]: row["opening"] for row in rows} == self.latest
        assert {row["id"] for row in rows}.isdisjoint(
            mark["id"] for mark in self.lens.synced_selections()
        )
        places = set(self.replied[-16:])
        for entry in rows:
            key = entry["id"]
            read = entry["opening"] in self.read_openings
            assert entry["state"] == ("read" if read else "replied")
            assert ("readAt" in entry) == read
            assert ("receipt" in entry) == (entry["opening"] in places)
            assert entry.get("standing", {}).get("value") == self.standing.get(key)
            question = entry.get("question", {})
            assert (question.get("about") == "answer") == (key in self.pending)
            if key in self.pending:
                assert question["standing"] == self.pending[key]


TestSession = Session.TestCase
