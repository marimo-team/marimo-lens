from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given
from hypothesis import strategies as st
from marimo_lens._adapters.files import record_file
from marimo_lens._adapters.files.journal import FileJournal
from marimo_lens._core.record.lines import (
    Entry,
    ResolvedLine,
    parse_line,
    serialize_line,
)

from tests.support.factories import resolution
from tests.support.strategies import KINDS, NOTES, entry, record_entries


@pytest.mark.parametrize("kind", KINDS)
@given(number=st.integers(0, 58), note=NOTES, variant=st.integers(0, 2))
def test_every_line_survives_serialization(
    kind: str, number: int, note: str, variant: int
) -> None:
    line = entry(kind, number, note, variant)
    parsed = parse_line(serialize_line(line))
    assert parsed is not None
    assert parsed == line


@given(lines=record_entries(), data=st.data())
def test_file_read_keeps_committed_lines_once(
    lines: list[Entry], data: st.DataObject
) -> None:
    chunks = []
    skipped = 0
    for line in lines:
        encoded = serialize_line(line)
        chunks.append(encoded * data.draw(st.integers(1, 3)))
        junk = data.draw(
            st.sampled_from([b"\n", b'{"schema":"future/3"}\n', b"\xff\n", b"{\n"])
        )
        chunks.append(junk)
        skipped += bool(junk.strip())
    tail = serialize_line(lines[-1])
    chunks.append(tail[: data.draw(st.integers(0, len(tail) - 1))])
    with TemporaryDirectory() as directory:
        path = Path(directory) / "record.jsonl"
        path.write_bytes(b"".join(chunks))
        read = FileJournal(lambda: path).read()
    assert read.skipped == skipped
    for kind in KINDS:
        schema = f"marimo-lens.{kind}/2"
        assert [row for row in read.entries() if row.schema_ == schema] == [
            row for row in lines if row.schema_ == schema
        ]


@given(offset=st.integers(1, 1500), lines=record_entries())
def test_short_read_window_keeps_complete_lines(
    offset: int, lines: list[Entry]
) -> None:
    encoded = [serialize_line(line) for line in lines]
    size = sum(map(len, encoded))
    window = min(size, offset)
    start = 0
    expected = []
    for line, raw in zip(lines, encoded, strict=True):
        if start >= size - window:
            expected.append(line)
        start += len(raw)
    with TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        path = Path(directory) / "record.jsonl"
        path.write_bytes(b"".join(encoded))
        patch.setattr(record_file, "MAX_READ_BYTES", window)
        read = FileJournal(lambda: path).read()
    assert read.truncated == (size > window)
    assert {line.id for line in read.entries()} == {line.id for line in expected}


@given(width=st.sampled_from([1, 63, 64, 65, 72]), value=st.integers(1, 100))
def test_resolution_records_changed_cells_up_to_its_documented_bound(
    width: int, value: int
) -> None:
    before = {f"cell-{i}": "x = 0" for i in range(width)}
    after = {key: f"x = {value}" for key in before}
    [line] = resolution("chat", before, after, trace=tuple(after)).lines
    assert isinstance(line, ResolvedLine)
    assert parse_line(serialize_line(line)) == line
    assert len(line.changes) == min(width, 64)
    assert all(change.cell_id in before for change in line.changes)
    assert line.baseline.status == ("incomplete" if width > 64 else "complete")


@given(copies=st.lists(st.integers(1, 3), min_size=1, max_size=8))
def test_each_resolution_is_one_event_however_often_it_was_written(
    copies: list[int],
) -> None:
    lines = [
        line
        for _count in copies
        for line in resolution("chat", {}, {}, resolved_at="2026-10-21T11:00:00Z").lines
    ]
    with TemporaryDirectory() as directory:
        path = Path(directory) / "record.jsonl"
        path.write_bytes(
            b"".join(
                serialize_line(line) * count
                for line, count in zip(lines, copies, strict=True)
            )
        )
        rows = FileJournal(lambda: path).read().resolved
    assert [row.id for row in rows] == [line.id for line in lines]
