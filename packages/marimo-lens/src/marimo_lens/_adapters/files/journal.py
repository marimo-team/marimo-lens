"""Write the notebook's record files and keep the lines a write could not commit.

The file layout and write order live in `files`. When marimo renames the
notebook, the journal moves the record to the new name before it next reads
or writes.
"""

from __future__ import annotations

import hashlib
import pathlib
import re
import threading
from collections.abc import Callable, Mapping, Sequence

from ..._core.ports import Journal, JournalFull
from ..._core.record.lines import Entry, parse_line, serialize_line
from ..._core.record.read import (
    RecordHealth,
    RecordRead,
    entries_read,
    line_image,
    new_lines,
)
from ..memory.journal import MemoryJournal
from . import record_file as files
from .record_1 import read_record_1

MAX_PENDING_LINES = 256

MAX_PENDING_BYTES = 64 * 1024 * 1024

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class FileJournal:
    """Write the record to the notebook's record files.

    `locate` returns the requests file for the notebook now, or None while
    the notebook has no file name. Lines wait in memory until a write
    succeeds, at most `MAX_PENDING_LINES` lines within
    `MAX_PENDING_BYTES` beyond the batch being accepted. Past that bound
    the journal refuses new lines instead of dropping old ones.

    A write waits `LOCK_TIMEOUT_SECONDS` for a file another writer holds. A
    read retries a write or move that failed without waiting, so a held file
    never stalls the reads after it.
    """

    __slots__ = (
        "_codes_1",
        "_files",
        "_locate",
        "_lock",
        "_move_failure",
        "_pending",
        "_read",
        "_tails",
        "_verified",
        "_write_failure",
    )

    def __init__(self, locate: Callable[[], pathlib.Path | None]) -> None:
        self._locate = locate
        self._lock = threading.Lock()
        self._files: files.Files | None = None
        self._pending: list[files.Pending] = []
        self._write_failure: str | None = None
        self._move_failure: str | None = None
        self._tails: tuple[
            files.Tail[Entry] | None,
            files.Tail[Entry] | None,
            files.Tail[tuple[str, str]] | None,
        ] = (None, None, None)
        # The code texts that `record/1` lines carry themselves.
        self._codes_1: dict[str, str] = {}
        # The last read and what it was built from, returned again while
        # nothing changed so callers can tell an unchanged record by identity.
        self._read: tuple[tuple[object, ...], RecordRead] | None = None
        self._verified: dict[pathlib.Path, tuple[int, int]] = {}

    def accept(
        self,
        lines: Sequence[Entry],
        *,
        images: Mapping[str, bytes] | None = None,
        codes: Mapping[str, str] | None = None,
    ) -> RecordHealth:
        with self._lock:
            entries = [
                files.Pending(
                    line,
                    serialize_line(line),
                    (images or {})[image.sha256]
                    if (image := line_image(line))
                    else None,
                    dict(codes or {}),
                )
                for line in new_lines(lines, (item.line for item in self._pending))
            ]
            record = self._record()
            wait = files.LOCK_TIMEOUT_SECONDS
            if not self._fits(entries):
                self._flush(record, wait=wait)
            if not self._fits(entries):
                raise JournalFull(
                    "The record holds as many unwritten requests as it can. "
                    + (
                        "Save the notebook so Lens can write them."
                        if record is None
                        else "Make its folder writable so Lens can write them."
                    )
                )
            self._pending.extend(entries)
            self._flush(record, wait=wait)
            return self._health(record, None)

    def read(self) -> RecordRead:
        with self._lock:
            record = self._record()
            self._flush(record, wait=_retry_wait(self._write_failure))
            return self._held(record)

    @property
    def path(self) -> pathlib.Path | None:
        with self._lock:
            record = self._record()
            return None if record is None else record.requests

    def stop(self) -> Journal:
        with self._lock:
            if self._files is None and (path := self._locate()) is not None:
                self._files = files.Files.of(path)
            # Images stay where Lens wrote them, so a rename moves nothing now.
            path = None if self._files is None else self._files.requests
            self._locate = lambda: path
            waiting, self._pending = self._pending, []
            session = MemoryJournal(self._held(self._files), images=self)
            for entry in waiting:
                image = line_image(entry.line)
                session.accept(
                    [entry.line],
                    images={image.sha256: entry.image}
                    if image is not None and entry.image is not None
                    else None,
                    codes=entry.codes,
                )
            return session

    def _held(self, record: files.Files | None) -> RecordRead:
        """The lines on disk now and those waiting for a write. It writes nothing."""

        error = self._follow(record)
        health = self._health(record, error)
        requests, activity, codes = self._tails
        pending = tuple(entry.line for entry in self._pending)
        inputs = (requests, activity, codes, pending, health, error)
        if self._read is not None and _same(self._read[0], inputs):
            return self._read[1]
        stored = [
            *(requests.items if requests else ()),
            *(activity.items if activity else ()),
        ]
        texts = {**self._codes_1, **dict(codes.items if codes else ())}
        for entry in self._pending:
            texts.update(entry.codes)
        read = entries_read(
            new_lines((*stored, *pending), ()),
            health,
            codes=texts,
            skipped=sum(tail.skipped for tail in self._tails if tail),
            truncated=any(tail.truncated for tail in self._tails if tail),
            error=error,
        )
        self._read = (inputs, read)
        return read

    def image(self, sha256: str) -> bytes | None:
        if not _SHA256.match(sha256):
            return None
        with self._lock:
            for entry in self._pending:
                image = line_image(entry.line)
                if image is not None and image.sha256 == sha256:
                    return entry.image
            path = self._image_file(sha256)
            if path is None:
                return None
            try:
                data = path.read_bytes()
            except OSError:
                return None
            return data if hashlib.sha256(data).hexdigest() == sha256 else None

    def image_path(self, sha256: str) -> pathlib.Path | None:
        if not _SHA256.match(sha256):
            return None
        with self._lock:
            path = self._image_file(sha256)
            if path is None:
                return None
            try:
                stat = path.stat()
            except OSError:
                return None
            stamp = (stat.st_mtime_ns, stat.st_size)
            if self._verified.get(path) != stamp:
                try:
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                except OSError:
                    return None
                if digest != sha256:
                    return None
                self._verified[path] = stamp
            return path

    def _image_file(self, sha256: str) -> pathlib.Path | None:
        record = self._record()
        if record is None:
            return None
        return record.requests.parent / "images" / f"{sha256}.png"

    def _record(self) -> files.Files | None:
        """Locate the record files, moving them after marimo renamed the notebook."""

        path = self._locate()
        if path is None:
            return None
        found = files.Files.of(path)
        if self._files is not None and self._files != found:
            try:
                files.move_record(
                    self._files, found, wait=_retry_wait(self._move_failure)
                )
            except OSError as error:
                # Stay on the intact old files until a later call moves them.
                detail = str(error) or type(error).__name__
                self._move_failure = (
                    f"Lens could not move the record to {path}: {detail}"
                )
                return self._files
            self._tails = (None, None, None)
        self._files, self._move_failure = found, None
        return found

    def _fits(self, entries: Sequence[files.Pending]) -> bool:
        # A single resolution always fits, so its images can use the whole
        # image budget that selections allow.
        if not entries or not self._pending:
            return True
        count = len(self._pending) + len(entries)
        size = sum(
            len(entry.data)
            + len(entry.image or b"")
            + sum(len(text) for text in entry.codes.values())
            for entry in (*self._pending, *entries)
        )
        return count <= MAX_PENDING_LINES and size <= MAX_PENDING_BYTES

    def _flush(self, record: files.Files | None, *, wait: float) -> None:
        if record is None or not self._pending:
            return
        self._follow(record)
        held = self._tails[2]
        try:
            files.append(
                record,
                self._pending,
                held_codes=dict(held.items) if held else {},
                wait=wait,
            )
        except OSError as error:
            for entry in self._pending:
                entry.attempted = True
            detail = str(error) or type(error).__name__
            self._write_failure = f"Lens could not write the record: {detail}"
        else:
            self._pending.clear()
            self._write_failure = None

    def _follow(self, record: files.Files | None) -> str | None:
        """Read what each record file gained since the last read, or why it cannot be read."""

        if record is None:
            self._tails = (None, None, None)
            return None
        requests, activity, codes = self._tails
        try:
            self._tails = (
                files.follow(record.requests, requests, self._request),
                files.follow(record.activity, activity, parse_line),
                files.follow(record.codes, codes, files.parse_code),
            )
        except OSError as error:
            detail = str(error) or type(error).__name__
            return f"Lens could not read the record: {detail}"
        return None

    def _request(self, raw: bytes) -> Entry | None:
        """Parse one line of the requests file, which can hold `record/1` lines."""

        line = parse_line(raw)
        if line is None and (converted := read_record_1(raw)) is not None:
            self._codes_1.update(converted.codes)
            return converted.line
        return line

    def _health(self, record: files.Files | None, error: str | None) -> RecordHealth:
        if record is None:
            return RecordHealth("unsaved", "The notebook has no file name yet.")
        reason = self._write_failure or self._move_failure or error
        if reason is not None:
            return RecordHealth("failed", reason)
        return RecordHealth("saved")


def _retry_wait(failure: str | None) -> float:
    """Seconds to wait for a held file, none for a step that already failed."""

    return files.LOCK_TIMEOUT_SECONDS if failure is None else 0.0


def _same(last: tuple[object, ...], inputs: tuple[object, ...]) -> bool:
    """Whether a read built from `last` still stands: the same file tails and the same rest."""

    tails = all(a is b for a, b in zip(last[:3], inputs[:3], strict=True))
    return tails and last[3:] == inputs[3:]
