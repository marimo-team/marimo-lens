"""The `Journal` contract, run against every journal adapter.

A test module subclasses `JournalContract` and provides a `journal`
fixture that returns an empty journal.
"""

from __future__ import annotations

import hashlib
import threading

from marimo_lens._core.ports import Journal, has_image
from marimo_lens._core.record.lines import RecordImage, ResolvedLine

from tests.support.factories import png, resolution


def _line(request_id: str, *, image: bytes | None = None) -> ResolvedLine:
    [line] = resolution(
        request_id, {"cell-net": "net = sales"}, {"cell-net": "net = 1"}
    ).lines
    assert isinstance(line, ResolvedLine)
    if image is None:
        return line
    trace = line.trace.model_copy(
        update={
            "image": RecordImage(
                sha256=hashlib.sha256(image).hexdigest(),
                width=2,
                height=2,
                captured_at="2026-11-08T10:00:00+00:00",
                outdated=False,
            )
        }
    )
    return line.model_copy(update={"trace": trace})


class JournalContract:
    def test_keeps_lines_in_the_order_they_were_accepted(
        self, journal: Journal
    ) -> None:
        journal.accept([_line("chat-1")])
        journal.accept([_line("chat-2"), _line("chat-3")])

        assert [line.request for line in journal.read().resolved] == [
            "chat-1",
            "chat-2",
            "chat-3",
        ]

    def test_retrying_a_resolution_keeps_one_line(self, journal: Journal) -> None:
        line = _line("chat-1")
        journal.accept([line])
        journal.accept([line])

        assert journal.read().resolved == (line,)

    def test_reads_the_same_lines_while_nothing_is_written(
        self, journal: Journal
    ) -> None:
        journal.accept([_line("chat-1")])

        assert journal.read().resolved == journal.read().resolved

    def test_keeps_the_image_a_line_names_until_asked_for_it(
        self, journal: Journal
    ) -> None:
        image = png()
        line = _line("selection-1", image=image)
        assert line.trace.image is not None
        sha256 = line.trace.image.sha256

        journal.accept([line], images={sha256: image})

        assert journal.image(sha256) == image
        assert has_image(journal, sha256)
        assert not has_image(journal, "0" * 64)

    def test_reads_back_the_code_texts_a_line_names(self, journal: Journal) -> None:
        written = resolution(
            "chat-1", {"cell-net": "net = sales"}, {"cell-net": "net = 1"}
        )

        journal.accept(written.lines, codes=written.codes)

        [line] = journal.read().resolved
        [change] = line.changes
        read = journal.read()
        assert (read.code(change.before), read.code(change.after)) == (
            "net = sales",
            "net = 1",
        )

    def test_a_stopped_journal_holds_what_it_held_and_takes_new_lines(
        self, journal: Journal
    ) -> None:
        image = png()
        first = _line("selection-1", image=image)
        assert first.trace.image is not None
        sha256 = first.trace.image.sha256
        journal.accept([first], images={sha256: image})

        stopped = journal.stop()
        stopped.accept([first, second := _line("chat-2")])

        assert stopped.read().resolved == (first, second)
        assert stopped.image(sha256) == image
        assert (stopped.path, stopped.read().health.status) == (None, "session")
        assert stopped.stop() is stopped

    def test_orders_writes_from_concurrent_callers(self, journal: Journal) -> None:
        threads = [
            threading.Thread(
                target=lambda number=number: journal.accept([_line(f"chat-{number}")])
            )
            for number in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert sorted(line.request for line in journal.read().resolved) == [
            f"chat-{number}" for number in range(8)
        ]
