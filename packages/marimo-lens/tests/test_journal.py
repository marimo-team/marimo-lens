from __future__ import annotations

import errno
import hashlib
import json
import os
import pathlib
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import pytest
from marimo_lens import LensError
from marimo_lens._adapters.files import journal as file_journal
from marimo_lens._adapters.files import record_file as files
from marimo_lens._adapters.files.journal import FileJournal
from marimo_lens._adapters.ids import random_ids
from marimo_lens._adapters.marimo_kernel.reads import KernelReads
from marimo_lens._adapters.memory.journal import MemoryJournal
from marimo_lens._core.notebook.document import document_changes
from marimo_lens._core.notebook.snapshot import RuntimeSnapshot
from marimo_lens._core.ports import Journal, JournalFull
from marimo_lens._core.record.build import build_edit
from marimo_lens._core.record.cells import CodeTable
from marimo_lens._core.record.lines import (
    RecordImage,
    ResolvedLine,
    Written,
    code_address,
    event_id,
    serialize_line,
)
from marimo_lens._core.record.read import RecordRead

from tests.contracts.journal import JournalContract
from tests.support.browser import BrowserLens
from tests.support.factories import (
    cell,
    document,
    png,
    requested,
    resolution,
    selection,
    snapshot,
)
from tests.support.kernel import SALES, FakeNotebook


def _line(notebook: RuntimeSnapshot, request_id: str) -> ResolvedLine:
    [line] = resolution(request_id, notebook, notebook, trace=("cell-a",)).lines
    assert isinstance(line, ResolvedLine)
    return line


def _ids(path: pathlib.Path) -> list[str]:
    """The requests `path` holds resolutions of, in file order."""

    # Windows cannot delete an open file, so a moved record leaves an empty one.
    if not path.exists():
        return []
    return [
        data["request"]
        for text in path.read_text(encoding="utf-8").splitlines()
        if (data := json.loads(text))["schema"] == "marimo-lens.resolved/2"
    ]


def test_an_interrupted_write_is_dropped_before_the_next_line(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    path = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"schema":"marimo-lens.resolved/2","id":"cut')
    lens = BrowserLens()
    lens.put(selection())

    lens.resolve(lens.requests["selection-1"], summary="Done.")

    assert _ids(path) == ["selection-1"]


def test_a_line_without_its_newline_is_not_committed(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    path.write_bytes(serialize_line(_line(notebook, "chat-1"))[:-1])

    assert _read(path).resolved == ()


def test_a_reader_sees_lines_another_writer_appends(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    reader, writer = FileJournal(lambda: path), FileJournal(lambda: path)
    writer.accept([_line(notebook, "chat-1")])
    first = reader.read()
    writer.accept([_line(notebook, "chat-2")])

    second = reader.read()

    assert [line.request for line in first.resolved] == ["chat-1"]
    assert [line.request for line in second.resolved] == ["chat-1", "chat-2"]
    assert reader.read().resolved is second.resolved


def test_replacement_with_the_same_size_and_mtime_refreshes_the_journal(
    tmp_path: pathlib.Path,
) -> None:
    path, replacement = tmp_path / "record.jsonl", tmp_path / "replacement.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    first = _line(notebook, "chat-1")
    path.write_bytes(serialize_line(first))
    replacement.write_bytes(
        serialize_line(first.model_copy(update={"request": "chat-2"}))
    )
    stamp = path.stat()
    os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    journal = FileJournal(lambda: path)
    assert [line.request for line in journal.read().resolved] == ["chat-1"]

    os.replace(replacement, path)

    assert [line.request for line in journal.read().resolved] == ["chat-2"]


def test_a_record_replaced_on_disk_reads_whole_again(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    journal.accept([_line(notebook, "chat-1")])
    journal.read()
    replacement = tmp_path / "restored.jsonl"
    replacement.write_bytes(
        serialize_line(_line(notebook, "chat-2"))
        + serialize_line(_line(notebook, "chat-3"))
    )
    os.replace(replacement, path)

    assert [line.request for line in journal.read().resolved] == ["chat-2", "chat-3"]


def test_a_record_cut_short_on_disk_reads_whole_again(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    journal.accept([_line(notebook, "chat-1"), _line(notebook, "chat-2")])
    journal.read()
    path.write_bytes(serialize_line(_line(notebook, "chat-9")))

    assert [line.request for line in journal.read().resolved] == ["chat-9"]


def test_a_record_rewritten_in_place_reads_whole_again(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    journal.accept([_line(notebook, "chat-1"), _line(notebook, "chat-2")])
    journal.read()
    inode = path.stat().st_ino

    # A sync tool or an editor writes through the name and keeps the file.
    with open(path, "r+b") as handle:
        handle.write(
            b"".join(
                serialize_line(_line(notebook, request))
                for request in ("chat-7", "chat-8", "chat-9")
            )
        )

    assert path.stat().st_ino == inode
    assert [line.request for line in journal.read().resolved] == [
        "chat-7",
        "chat-8",
        "chat-9",
    ]


def test_a_record_rewritten_in_place_to_the_same_size_reads_whole_again(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    journal.accept([_line(notebook, "chat-1")])
    journal.read()

    with open(path, "r+b") as handle:
        handle.write(serialize_line(_line(notebook, "chat-9")))

    assert [line.request for line in journal.read().resolved] == ["chat-9"]


def test_a_record_checked_out_with_crlf_reads_and_takes_a_retried_line_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    fsync = files.os.fsync
    failed = False

    # The write reaches the file, then reports failure.
    def fail_once(fd: int) -> None:
        nonlocal failed
        if not failed and stat.S_ISREG(os.fstat(fd).st_mode):
            failed = True
            raise OSError("disk went away")
        fsync(fd)

    monkeypatch.setattr(files.os, "fsync", fail_once)
    assert journal.accept([_line(notebook, "chat-1")]).status == "failed"
    # git checks the record out with CRLF line endings before the retry.
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

    assert journal.accept([_line(notebook, "chat-2")]).status == "saved"

    assert _ids(path) == ["chat-1", "chat-2"]
    assert [line.request for line in FileJournal(lambda: path).read().resolved] == [
        "chat-1",
        "chat-2",
    ]


def test_a_moved_record_checked_out_with_crlf_keeps_each_line_once(
    tmp_path: pathlib.Path,
) -> None:
    old, new = tmp_path / "sales.py.jsonl", tmp_path / "revenue.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    located = old
    journal = FileJournal(lambda: located)
    journal.accept([_line(notebook, "before")])
    new.write_bytes(old.read_bytes())
    old.write_bytes(old.read_bytes().replace(b"\n", b"\r\n"))

    located = new
    journal.read()

    assert _ids(new) == ["before"]


def test_git_merges_the_record_by_union_and_keeps_its_line_endings(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    FileJournal(lambda: path).accept([_line(notebook, "chat-1")])
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, capture_output=True)

    attributes = subprocess.run(
        ["git", "check-attr", "merge", "text", "--", path.name],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()

    assert attributes == [
        "sales.py.jsonl: merge: union",
        "sales.py.jsonl: text: unset",
    ]


def test_a_read_window_that_starts_on_a_line_keeps_that_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    lines = [serialize_line(_line(notebook, f"chat-{index}")) for index in range(3)]
    path.write_bytes(b"".join(lines))
    monkeypatch.setattr(files, "MAX_READ_BYTES", len(lines[1]) + len(lines[2]))

    read = _read(path)

    assert [line.request for line in read.resolved] == ["chat-1", "chat-2"]
    assert (read.skipped, read.truncated) == (0, True)


def test_a_code_text_that_disagrees_with_its_address_is_skipped(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py.jsonl"
    written = resolution("chat-1", {"cell-a": "x = 1"}, {"cell-a": "x = 2"})
    FileJournal(lambda: path).accept(written.lines, codes=written.codes)
    codes = files.Files.of(path).codes
    codes.write_bytes(codes.read_bytes().replace(b'"x = 2"', b'"x = 3"'))

    read = _read(path)

    assert (read.code(code_address("x = 2")), read.skipped) == (None, 1)
    assert read.code(code_address("x = 1")) == "x = 1"


def test_concurrent_writers_append_whole_lines(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1\n" + "# filler\n" * 8_000))

    def write(writer: int) -> None:
        journal = FileJournal(lambda: path)
        for index in range(25):
            journal.accept([_line(notebook, f"chat-{writer}-{index}")])

    threads = [threading.Thread(target=write, args=(writer,)) for writer in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(_ids(path)) == sorted(
        f"chat-{writer}-{index}" for writer in range(4) for index in range(25)
    )


def test_a_retry_after_other_writers_does_not_duplicate_a_written_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    fsync = files.os.fsync
    calls = 0

    # The write reaches the file, then reports failure.
    def fail_once(fd: int) -> None:
        nonlocal calls
        if stat.S_ISREG(os.fstat(fd).st_mode):
            calls += 1
            if calls == 1:
                raise OSError("disk went away")
        fsync(fd)

    monkeypatch.setattr(files.os, "fsync", fail_once)
    assert journal.accept([_line(notebook, "chat-1")]).status == "failed"
    other = FileJournal(lambda: path)
    for index in range(40):
        other.accept([_line(notebook, f"other-{index}")])

    assert journal.accept([_line(notebook, "chat-2")]).status == "saved"

    ids = _ids(path)
    assert ids.count("chat-1") == 1
    assert ids[-1] == "chat-2"


def test_a_read_with_unwritten_lines_keeps_the_written_edits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    path = tmp_path / "sales.py.jsonl"
    before = snapshot(cell("cell-a", code="x = 1"))
    after = snapshot(cell("cell-a", code="x = 2"))
    journal = FileJournal(lambda: path)
    written = build_edit(
        document_changes(document(before), document(after)),
        document(before),
        event=event_id(random_ids),
        kernel="a" * 16,
        started_at="2026-10-21T10:00:00+00:00",
        at="2026-10-21T10:00:00+00:00",
        shape=lambda code: CodeTable().facts(code).shape,
    )
    [edit] = written.lines
    journal.accept(written.lines, codes=written.codes)

    def fail(record: files.Files, entries: object, **_options: object) -> None:
        raise OSError("disk went away")

    monkeypatch.setattr(files, "append", fail)
    assert journal.accept([_line(after, "chat-1")]).status == "failed"

    read = journal.read()
    assert [line.id for line in read.edits] == [edit.id]
    assert [line.request for line in read.resolved] == ["chat-1"]


def test_an_unsaved_notebook_refuses_requests_past_its_pending_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each request's opened line waits with its resolution.
    monkeypatch.setattr(file_journal, "MAX_PENDING_LINES", 5)
    FakeNotebook(monkeypatch, None, dict(SALES))
    lens = BrowserLens()
    first, second, third = (lens.open_request(f"Request {i}") for i in range(3))
    lens.resolve(first, second, summary="Done.")

    with pytest.raises(LensError) as error:
        lens.resolve(third, summary="Done.")

    assert error.value.code == "record_full"
    assert "Save the notebook" in str(error.value)
    assert [request.id for request in lens.requests] == [third.id]


@pytest.mark.parametrize("host", ["pyodide", "app", "session"])
def test_a_record_kept_in_memory_answers_history_and_images(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, host: str
) -> None:
    if host == "pyodide":
        monkeypatch.setattr(sys, "platform", "emscripten")
        # A blocked fcntl import fails the test if Lens reaches for file locking.
        monkeypatch.setitem(sys.modules, "fcntl", None)
    mode = "run" if host == "app" else "edit"
    FakeNotebook(monkeypatch, tmp_path / "sales.py", dict(SALES), mode=mode)
    lens = BrowserLens(record="session" if host == "session" else "notebook")
    data = png()
    lens.put(selection(output_cell_id="cell-chart"), image=data)
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    [entry] = lens.synced_requests()

    lens.command("image.get", {"sha256": entry["image"]["sha256"]})

    assert lens.sent[-1][1] == [data]
    assert [row["id"] for row in lens.history()] == ["selection-1"]
    assert not (tmp_path / "__marimo__").exists()


def test_constructing_a_lens_reads_no_record_and_no_notebook(
    monkeypatch: pytest.MonkeyPatch, notebook: FakeNotebook
) -> None:
    from marimo_lens._compose import kernel as lens_module

    reads: list[str] = []
    for name in ("notebook", "snapshot"):
        original = getattr(KernelReads, name)

        def counted(self: object, *args: object, _name: str = name, _f=original):
            reads.append(_name)
            return _f(self, *args)

        monkeypatch.setattr(KernelReads, name, counted)
    locate = lens_module.record_path
    monkeypatch.setattr(
        lens_module, "record_path", lambda: reads.append("record_path") or locate()
    )

    BrowserLens(displayed=False)

    assert reads == []


def test_a_record_line_that_cannot_be_built_leaves_the_request_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    import marimo_lens._core.services.recording as recording_module

    lens = BrowserLens()
    lens.put(selection())

    def refuse(*_args: object, **_kwargs: object) -> Written:
        raise RuntimeError("line too strange")

    monkeypatch.setattr(recording_module, "build_resolved", refuse)

    with pytest.raises(RuntimeError, match="line too strange"):
        lens.resolve(lens.requests["selection-1"], summary="Done.")

    assert [item["id"] for item in lens.synced_state()["selections"]] == ["selection-1"]
    assert _ids(tmp_path / "__marimo__" / "lens" / "sales.py.jsonl") == []


def test_a_renamed_notebook_keeps_its_record_and_images(
    tmp_path: pathlib.Path, notebook: FakeNotebook
) -> None:
    lens = BrowserLens()
    data = png()
    lens.resolve(lens.open_request("Explain the dip"), summary="Done.")
    lens.put(selection(output_cell_id="cell-chart"), image=data)
    lens.resolve(lens.requests["selection-1"], summary="Done.")
    (tmp_path / "reports").mkdir()

    notebook.context.globals["__file__"] = str(tmp_path / "reports" / "revenue.py")
    [chat, row] = requested(lens.history())

    assert _ids(tmp_path / "__marimo__" / "lens" / "sales.py.jsonl") == []
    moved = tmp_path / "reports" / "__marimo__" / "lens" / "revenue.py.jsonl"
    assert len(_read(moved).resolved) == 2
    assert chat["image"] is None
    assert row["image"] is not None and row["image"]["path"] is not None
    image = pathlib.Path(row["image"]["path"])
    assert image.read_bytes() == data
    assert image.is_relative_to(tmp_path / "reports")


def test_a_line_another_journal_appends_during_a_move_is_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    old, new = tmp_path / "sales.py.jsonl", tmp_path / "revenue.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    located = old
    mover = FileJournal(lambda: located)
    writer = FileJournal(lambda: old)
    mover.accept([_line(notebook, "before")])
    unlock = files._unlock

    # The other journal appends as soon as the move releases the old file.
    def release(handle: Any) -> None:
        unlock(handle)
        if pathlib.Path(handle.name) == old:
            monkeypatch.setattr(files, "_unlock", unlock)
            writer.accept([_line(notebook, "concurrent")])

    monkeypatch.setattr(files, "_unlock", release)
    located = new
    moved = mover.read()

    assert [line.request for line in moved.resolved] == ["before"]
    assert _ids(old) == ["concurrent"]


def test_a_record_that_cannot_move_keeps_taking_lines_under_its_old_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    old, new = tmp_path / "sales.py.jsonl", tmp_path / "revenue.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    located = old
    journal = FileJournal(lambda: located)
    journal.accept([_line(notebook, "before")])
    move = files.move_record

    def busy(old: files.Files, new: files.Files, *, wait: float) -> None:
        raise TimeoutError("the record is locked")

    monkeypatch.setattr(files, "move_record", busy)
    located = new
    health = journal.accept([_line(notebook, "during")])
    waiting = journal.read()
    monkeypatch.setattr(files, "move_record", move)
    moved = journal.read()

    assert health.status == "failed"
    assert [line.request for line in waiting.resolved] == ["before", "during"]
    assert [line.request for line in moved.resolved] == ["before", "during"]
    assert (_ids(new), _ids(old)) == (["before", "during"], [])


def test_a_retried_move_writes_each_line_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    old, new = tmp_path / "sales.py.jsonl", tmp_path / "revenue.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    located = old
    journal = FileJournal(lambda: located)
    journal.accept([_line(notebook, "before")])
    fsync = files.os.fsync
    failed = False

    # The new file takes the lines, then its sync fails.
    def fail_once(fd: int) -> None:
        nonlocal failed
        if not failed and stat.S_ISREG(os.fstat(fd).st_mode):
            failed = True
            raise OSError("disk went away")
        fsync(fd)

    monkeypatch.setattr(files.os, "fsync", fail_once)
    located = new
    first = journal.read()
    second = journal.read()

    assert (first.health.status, second.health.status) == ("failed", "saved")
    assert (_ids(new), _ids(old)) == (["before"], [])


def test_a_move_into_a_record_another_move_retired_keeps_every_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    a, b, c = (tmp_path / f"{name}.py.jsonl" for name in "abc")
    notebook = snapshot(cell("cell-a", code="x = 1"))
    located = {"a": a, "b": b}
    first = FileJournal(lambda: located["a"])
    second = FileJournal(lambda: located["b"])
    first.accept([_line(notebook, "A")])
    second.accept([_line(notebook, "B")])
    located.update(a=b, b=c)
    exclusive = files._exclusive
    second_holds_b = threading.Event()
    first_opened_b = threading.Event()

    # The second move holds b while the first move opens b and waits for it.
    @contextmanager
    def scheduled(handle: Any, wait: float) -> Generator[None]:
        mover = threading.current_thread().name
        if mover == "first" and pathlib.Path(handle.name) == b:
            first_opened_b.set()
        with exclusive(handle, wait):
            if mover == "second" and pathlib.Path(handle.name) == b:
                second_holds_b.set()
                assert first_opened_b.wait(5)
            yield

    monkeypatch.setattr(files, "_exclusive", scheduled)
    reads: dict[str, RecordRead] = {}
    moves = [
        threading.Thread(
            name="second", target=lambda: reads.update(second=second.read())
        ),
        threading.Thread(name="first", target=lambda: reads.update(first=first.read())),
    ]
    moves[0].start()
    assert second_holds_b.wait(5)
    moves[1].start()
    for move in moves:
        move.join(10)

    assert sorted(_ids(b) + _ids(c)) == ["A", "B"]
    assert {name: read.health.status for name, read in reads.items()} == {
        "first": "saved",
        "second": "saved",
    }


def test_a_record_reads_while_another_writer_holds_it(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    FileJournal(lambda: path).accept([_line(notebook, "chat-1")])

    with files._open(path, "a+b") as handle, files._exclusive(handle, 1):
        read = FileJournal(lambda: path).read()

    assert (read.error, [line.request for line in read.resolved]) == (None, ["chat-1"])


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX hard links")
def test_an_append_waiting_through_a_move_follows_the_record_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    old, new = tmp_path / "sales.py.jsonl", tmp_path / "revenue.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    located = old
    mover = FileJournal(lambda: located)
    writer = FileJournal(lambda: old)
    mover.accept([_line(notebook, "before")])
    # Another link keeps the old file's inode alive after the move removes it.
    os.link(old, tmp_path / "backup.jsonl")
    exclusive = files._exclusive
    mover_holds_old = threading.Event()
    writer_opened_old = threading.Event()

    # The writer opens the old file while the move holds it.
    @contextmanager
    def scheduled(handle: Any, wait: float) -> Generator[None]:
        name = threading.current_thread().name
        if name == "writer" and not writer_opened_old.is_set():
            writer_opened_old.set()
        with exclusive(handle, wait):
            if name == "mover" and pathlib.Path(handle.name) == old:
                mover_holds_old.set()
                assert writer_opened_old.wait(5)
            yield

    monkeypatch.setattr(files, "_exclusive", scheduled)
    located = new
    threads = [
        threading.Thread(name="mover", target=mover.read),
        threading.Thread(
            name="writer",
            target=lambda: writer.accept([_line(notebook, "concurrent")]),
        ),
    ]
    threads[0].start()
    assert mover_holds_old.wait(5)
    threads[1].start()
    for thread in threads:
        thread.join(10)

    assert [line.request for line in writer.read().resolved] == ["concurrent"]
    assert _ids(new) == ["before"]


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl locks")
def test_a_file_system_without_locks_fails_the_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    import fcntl

    def unsupported(fd: int, operation: int) -> None:
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(fcntl, "flock", unsupported)
    path = tmp_path / "sales.py.jsonl"
    journal = FileJournal(lambda: path)
    notebook = snapshot(cell("cell-a", code="x = 1"))

    health = journal.accept([_line(notebook, "chat-1")])

    assert health.status == "failed"
    assert health.reason is not None
    assert "not supported" in health.reason
    assert [line.request for line in journal.read().resolved] == ["chat-1"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_a_failed_read_is_reported_until_the_record_reads_again(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    FileJournal(lambda: path).accept([_line(notebook, "chat-1")])
    journal = FileJournal(lambda: path)

    path.chmod(0)
    try:
        failed = journal.read()
    finally:
        path.chmod(0o644)
    recovered = journal.read()

    assert (failed.health.status, failed.resolved) == ("failed", ())
    assert failed.error is not None
    assert (recovered.health.status, recovered.error) == ("saved", None)
    assert [line.request for line in recovered.resolved] == ["chat-1"]


def test_one_resolution_fits_even_past_the_pending_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_journal, "MAX_PENDING_BYTES", 10)
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: None)

    journal.accept([_line(notebook, "chat-1"), _line(notebook, "chat-2")])

    with pytest.raises(JournalFull):
        journal.accept([_line(notebook, "chat-3")])


def test_a_memory_journal_drops_whole_resolutions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import marimo_lens._adapters.memory.journal as journal_module

    monkeypatch.setattr(journal_module, "MAX_MEMORY_LINES", 3)
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = MemoryJournal()
    journal.accept([_line(notebook, "chat-1"), _line(notebook, "chat-2")])
    journal.accept([_line(notebook, "chat-3"), _line(notebook, "chat-4")])

    read = journal.read()

    assert [line.request for line in read.resolved] == ["chat-3", "chat-4"]
    assert read.health.reason is not None
    assert "2 oldest lines" in read.health.reason


def _read(path: pathlib.Path) -> RecordRead:
    return FileJournal(lambda: path).read()


class TestMemoryJournalContract(JournalContract):
    @pytest.fixture
    def journal(self) -> MemoryJournal:
        return MemoryJournal()


class TestFileJournalContract(JournalContract):
    @pytest.fixture
    def journal(self, tmp_path: pathlib.Path) -> FileJournal:
        record = tmp_path / "__marimo__" / "lens" / "sales.py.jsonl"
        return FileJournal(lambda: record)


class TestStoppedJournalContract(JournalContract):
    @pytest.fixture
    def journal(self, tmp_path: pathlib.Path) -> Journal:
        return FileJournal(lambda: tmp_path / "sales.py.jsonl").stop()


def test_a_stopped_journal_drops_no_line_it_started_from(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    import marimo_lens._adapters.memory.journal as journal_module

    monkeypatch.setattr(journal_module, "MAX_MEMORY_LINES", 1)
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: tmp_path / "sales.py.jsonl")
    journal.accept([_line(notebook, "chat-1"), _line(notebook, "chat-2")])

    stopped = journal.stop()
    stopped.accept([_line(notebook, "chat-3")])
    stopped.accept([_line(notebook, "chat-4")])

    assert [line.request for line in stopped.read().resolved] == [
        "chat-1",
        "chat-2",
        "chat-4",
    ]


def test_retrying_an_unsaved_resolution_keeps_one_line() -> None:
    journal = FileJournal(lambda: None)
    line = _line(snapshot(cell("a", code="x = 1")), "chat-1")
    journal.accept([line])
    journal.accept([line])

    assert journal.read().resolved == (line,)


def test_retry_of_an_oversized_pending_resolution_preserves_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_journal, "MAX_PENDING_BYTES", 1)
    journal = FileJournal(lambda: None)
    line = _line(snapshot(cell("a", code="x = 1")), "chat-1")
    journal.accept([line])

    assert journal.accept([line]).status == "unsaved"
    assert journal.read().resolved == (line,)


@pytest.mark.parametrize("linked", ["file", "folder", "gitattributes", "images"])
def test_a_record_is_never_written_through_a_symbolic_link(
    tmp_path: pathlib.Path, linked: str
) -> None:
    # A cloned repository can carry any of these links.
    outside = tmp_path / "home"
    outside.mkdir()
    (outside / "profile").write_text("export A=1\nexport B=2")
    folder = tmp_path / "clone" / "__marimo__" / "lens"
    path = folder / "sales.py.jsonl"
    link, target = {
        "file": (path, outside / "profile"),
        "folder": (folder, outside),
        "gitattributes": (folder / ".gitattributes", outside / "new"),
        "images": (folder / "images", outside),
    }[linked]
    link.parent.mkdir(parents=True)
    link.symlink_to(target)
    notebook = snapshot(cell("cell-a", code="x = 1"))
    image = png()
    line = _line(notebook, "chat-1")
    if linked == "images":
        sha256 = hashlib.sha256(image).hexdigest()
        trace = line.trace.model_copy(update={"image": _record_image(sha256)})
        line = line.model_copy(update={"trace": trace})
        images = {sha256: image}
    else:
        images = {}
    journal = FileJournal(lambda: path)

    health = journal.accept([line], images=images)

    assert [entry.name for entry in outside.iterdir()] == ["profile"]
    assert (outside / "profile").read_text() == "export A=1\nexport B=2"
    if linked == "gitattributes":
        assert health.status == "saved"
        return
    assert health.status == "failed"
    assert health.reason is not None
    assert f"{link} is a symbolic link" in health.reason
    link.unlink()
    assert journal.read().health.status == "saved"
    assert _ids(path) == ["chat-1"]


def _record_image(sha256: str) -> RecordImage:
    return RecordImage(
        sha256=sha256,
        width=2,
        height=2,
        captured_at="2026-10-21T10:00:00+00:00",
        outdated=False,
    )


def test_a_moved_record_leaves_a_linked_file_alone(tmp_path: pathlib.Path) -> None:
    victim, old, new = (tmp_path / name for name in ("profile", "a.jsonl", "b.jsonl"))
    victim.write_text("export A=1\n")
    at = old
    journal = FileJournal(lambda: at)
    journal.read()
    old.symlink_to(victim)
    at = new

    health = journal.read().health

    assert health.status == "failed"
    assert victim.read_text() == "export A=1\n"


def test_a_complete_last_line_that_lost_its_newline_stays(
    tmp_path: pathlib.Path,
) -> None:
    path = tmp_path / "sales.py.jsonl"
    before, after = {"cell-a": "x = 1"}, {"cell-a": "x = 2"}
    written = resolution("chat-1", before, after)
    FileJournal(lambda: path).accept(written.lines, codes=written.codes)
    for file in tmp_path.glob("*.jsonl"):
        file.write_bytes(file.read_bytes().removesuffix(b"\n"))
    later = resolution("chat-2", after, {"cell-a": "x = 3"})

    FileJournal(lambda: path).accept(later.lines, codes=later.codes)

    read = _read(path)
    assert [line.request for line in read.resolved] == ["chat-1", "chat-2"]
    assert set(read.codes.values()) == {"x = 1", "x = 2", "x = 3"}
    assert read.skipped == 0


def test_a_held_lock_stalls_no_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    fcntl = pytest.importorskip("fcntl")
    path = tmp_path / "sales.py.jsonl"
    notebook = snapshot(cell("cell-a", code="x = 1"))
    journal = FileJournal(lambda: path)
    journal.accept([_line(notebook, "chat-1")])
    monkeypatch.setattr(files, "LOCK_TIMEOUT_SECONDS", 0.2)
    with path.open("a+b") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        assert journal.accept([_line(notebook, "chat-2")]).status == "failed"
        monkeypatch.setattr(files, "LOCK_TIMEOUT_SECONDS", 1)

        started = time.monotonic()
        held = [journal.read() for _ in range(2)][-1]
        waited = time.monotonic() - started

    assert waited < 0.5
    assert held.health.status == "failed"
    assert [line.request for line in held.resolved] == ["chat-1", "chat-2"]
    assert journal.read().health.status == "saved"
    assert _ids(path) == ["chat-1", "chat-2"]
