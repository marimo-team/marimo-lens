import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given
from hypothesis import strategies as st
from marimo_lens._adapters.files import journal as files
from marimo_lens._adapters.memory import journal as memory
from marimo_lens._core.ports import JournalFull
from marimo_lens._core.record.lines import (
    Entry,
    RecordImage,
    ResolvedLine,
    serialize_line,
)

from tests.support.factories import png, resolution
from tests.support.strategies import entry, record_entries


@given(pool=record_entries(), data=st.data())
def test_journals_agree_after_each_batch_and_retry(
    pool: list[Entry], data: st.DataObject
) -> None:
    batches = data.draw(
        st.lists(
            st.lists(st.integers(0, len(pool) - 1), max_size=4), min_size=1, max_size=8
        )
    )
    expected: list[Entry] = []
    with TemporaryDirectory() as directory:
        path = Path(directory) / "record.jsonl"
        for_file = files.FileJournal(lambda: path)
        for_session = memory.MemoryJournal()
        for indices in batches:
            batch = [pool[i] for i in indices]
            for line in batch:
                if line not in expected:
                    expected.append(line)
            for journal in (for_file, for_session):
                journal.accept(batch)
            rows = for_file.read().entries()
            assert rows == for_session.read().entries()
            for schema in {line.schema_ for line in pool}:
                assert [line for line in rows if line.schema_ == schema] == [
                    line for line in expected if line.schema_ == schema
                ]


@given(
    limit=st.integers(1, 6),
    byte_limit=st.sampled_from([1, 500, 1400, 10000]),
    sizes=st.lists(st.integers(1, 4), min_size=2, max_size=7),
)
def test_unsaved_refusal_and_memory_eviction_preserve_whole_batches(
    limit: int, byte_limit: int, sizes: list[int]
) -> None:
    def over_budget(lines: list[Entry]) -> bool:
        return (
            len(lines) > limit
            or sum(len(serialize_line(line)) for line in lines) > byte_limit
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(files, "MAX_PENDING_LINES", limit)
        patch.setattr(memory, "MAX_MEMORY_LINES", limit)
        patch.setattr(files, "MAX_PENDING_BYTES", byte_limit)
        patch.setattr(memory, "MAX_MEMORY_BYTES", byte_limit)
        waiting = files.FileJournal(lambda: None)
        session = memory.MemoryJournal()
        pending: list[Entry] = []
        kept: list[list[Entry]] = []
        number = 0
        for size in sizes:
            batch = [entry("proposal", i, "") for i in range(number, number + size)]
            number += size

            if pending and over_budget(pending + batch):
                with pytest.raises(JournalFull):
                    waiting.accept(batch)
            else:
                waiting.accept(batch)
                pending.extend(batch)
                waiting.accept(batch)
            session.accept(batch)
            kept.append(batch)
            while len(kept) > 1 and over_budget(
                [line for group in kept for line in group]
            ):
                kept.pop(0)
            assert list(waiting.read().entries()) == pending
            assert list(session.read().entries()) == [
                line for group in kept for line in group
            ]


@given(
    limit=st.integers(1, 4), widths=st.lists(st.integers(1, 3), min_size=2, max_size=8)
)
def test_retained_lines_keep_shared_images_across_save_and_eviction(
    limit: int, widths: list[int]
) -> None:
    with TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        patch.setattr(memory, "MAX_MEMORY_LINES", limit)
        path: Path | None = None
        disk = files.FileJournal(lambda: path)
        session = memory.MemoryJournal()
        rows = []
        images = {}
        for i, width in enumerate(widths):
            data = png(width=width)
            digest = hashlib.sha256(data).hexdigest()
            images[digest] = data
            [line] = resolution(f"request-{i}", {}, {"a": "x = 1"}).lines
            assert isinstance(line, ResolvedLine)
            image = RecordImage(
                sha256=digest,
                width=width,
                height=2,
                captured_at=line.at,
                outdated=False,
            )
            line = line.model_copy(
                update={"trace": line.trace.model_copy(update={"image": image})}
            )
            rows.append(line)
            for journal in (disk, session):
                journal.accept([line], images={digest: data})
            if i == len(widths) // 2:
                path = Path(directory) / "sales.jsonl"
            assert disk.read().resolved == tuple(rows)
            assert session.read().resolved == tuple(rows[-limit:])
            for known, image_bytes in images.items():
                assert disk.image(known) == image_bytes
                retained = any(
                    row.trace.image and row.trace.image.sha256 == known
                    for row in rows[-limit:]
                )
                assert session.image(known) == (image_bytes if retained else None)
        path = Path(directory) / "revenue.jsonl"
        assert disk.read().resolved == tuple(rows)
        for digest, data in images.items():
            stored = disk.image_path(digest)
            assert stored is not None and stored.read_bytes() == data
