"""Keep a notebook's record as JSON Lines in its `__marimo__/lens/` folder.

A notebook `sales.py` keeps three files there. `sales.py.jsonl` holds the
requests: when each opened, resolved, or closed, and the standings,
proposals and reads, and the `record/1` lines Lens 0.2.6 left there, which
`record_1` reads. `sales.py.activity.jsonl` holds
what happened to the notebook: edits and deliveries. `sales.py.codes.jsonl`
holds each code text a line names, once, under its address. Selection images
live beside them as `images/<sha256>.png`.

Each file only grows. An image or a code text is written before the line
that names it, so a line never names one the writer did not finish. A
newline commits a line. Under the writer lock, an append first ends a complete
final line that lost its newline, as an editor or a sync tool can leave it, and
drops an unfinished one, which only a writer that stopped mid-line
leaves, then appends whole lines. Readers ignore an unterminated final line,
because another process may still be writing it, and read on from where they
stopped, so a read after an append parses only the appended lines. A reader
checks that the file still holds the last line it read where it read it, so
a file rewritten under its name reads whole again.
`.gitattributes` marks the files `merge=union -text`: every line is its
own event, so git joins two branches' records by keeping both sides' lines,
and checks the files out with the line endings Lens wrote. A file from a
checkout that made them CRLF reads the same, and a write or a move holds each
of its lines once.

A cloned repository can carry any of these names as a symbolic link, so Lens
refuses to write to a record file, its folder, or its `images` folder through
one.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import IO, Generic, TypeVar

from ..._core.record.lines import (
    MAX_LINE_BYTES,
    DeliveryLine,
    EditLine,
    Entry,
    code_address,
    parse_line,
)
from ..._core.record.read import line_image
from .record_1 import read_record_1

MAX_READ_BYTES = 16 * 1024 * 1024

LOCK_TIMEOUT_SECONDS = 2.0

GITATTRIBUTES = "*.jsonl merge=union -text\n"

# How much of the last line it read a reader keeps to check the file by.
MAX_LAST_BYTES = 64 * 1024

# Windows refuses to read a locked byte, so its lock takes one past any record.
# `msvcrt.locking` reaches no offset beyond 2 GiB.
_LOCKED_BYTE = 2**31 - 2

# The lock is held by someone else. Any other error fails the write, because
# appending without the lock could interleave lines from two kernels.
_BUSY = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK})

_Item = TypeVar("_Item")


@dataclass(frozen=True, slots=True)
class Files:
    """The three files of one notebook's record."""

    requests: pathlib.Path
    activity: pathlib.Path
    codes: pathlib.Path

    @classmethod
    def of(cls, record: pathlib.Path) -> Files:
        """The files of the record whose requests file is `record`."""

        stem = record.name.removesuffix(".jsonl")
        return cls(
            record,
            record.with_name(f"{stem}.activity.jsonl"),
            record.with_name(f"{stem}.codes.jsonl"),
        )

    def all(self) -> tuple[pathlib.Path, ...]:
        return (self.requests, self.activity, self.codes)


@dataclass(slots=True)
class Pending:
    line: Entry
    data: bytes
    # The PNG that a resolution's `trace.image` names, kept until the line
    # is written.
    image: bytes | None
    # The code texts the line names that the record may not hold yet.
    codes: Mapping[str, str] = field(default_factory=dict)
    # A failed write may still have reached the file, so the next write
    # checks the file for this line first.
    attempted: bool = False


@dataclass(slots=True)
class Tail(Generic[_Item]):
    """The committed items of one file as far as a reader read them.

    `offset` is where the next read starts, and `last` is the committed
    line that ends there, or its final `MAX_LAST_BYTES`. `truncated` is
    true when the first read began after the start of the file, which it does
    for a file longer than `MAX_READ_BYTES`.
    """

    device: int
    inode: int
    offset: int
    last: bytes
    items: list[_Item]
    skipped: int
    truncated: bool


def follow(
    path: pathlib.Path,
    tail: Tail[_Item] | None,
    parse: Callable[[bytes], _Item | None],
) -> Tail[_Item] | None:
    """Read the lines of `path` committed since `tail`, or from its last `MAX_READ_BYTES`.

    Returns `tail` itself when nothing was appended, and None when the file
    does not exist. A file that holds other bytes where `tail` read its
    last line was rewritten in place, and reads whole again.
    """

    try:
        handle = open(path, "rb")  # noqa: SIM115 - the with below closes it
    except FileNotFoundError:
        return None
    with handle:
        stat = os.fstat(handle.fileno())
        size = stat.st_size
        resumed = (
            tail
            if tail is not None
            and (tail.device, tail.inode) == (stat.st_dev, stat.st_ino)
            and size >= tail.offset
            and _ends_with(handle, tail.offset, tail.last)
            else None
        )
        if resumed is not None:
            if size == resumed.offset:
                return resumed
            start, truncated = resumed.offset, resumed.truncated
        else:
            truncated = size > MAX_READ_BYTES
            # One byte before the window tells whether it starts a line.
            start = size - MAX_READ_BYTES - 1 if truncated else 0
        handle.seek(start)
        data = handle.read(size - start)
    committed = data[: data.rfind(b"\n") + 1]
    offset = start + len(committed)
    last = committed[committed.rfind(b"\n", 0, -1) + 1 :][-MAX_LAST_BYTES:]
    if resumed is None and truncated:
        committed = committed[committed.find(b"\n") + 1 :]
    items: list[_Item] = list(resumed.items) if resumed is not None else []
    skipped = resumed.skipped if resumed is not None else 0
    for raw in committed.split(b"\n"):
        if not raw.strip():
            continue
        item = parse(raw)
        if item is None:
            skipped += 1
        else:
            items.append(item)
    if resumed is not None and not last:
        last = resumed.last
    return Tail(stat.st_dev, stat.st_ino, offset, last, items, skipped, truncated)


def _ends_with(handle: IO[bytes], offset: int, last: bytes) -> bool:
    """Return whether the file holds `last` as the bytes that end at `offset`."""

    handle.seek(offset - len(last))
    return handle.read(len(last)) == last


def parse_code(raw: bytes) -> tuple[str, str] | None:
    """Return one `(address, text)` of the codes file, or None for one that does not check out."""

    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    address, text = data.get("address"), data.get("text")
    if not isinstance(address, str) or not isinstance(text, str):
        return None
    return (address, text) if code_address(text) == address else None


def code_line(address: str, text: str) -> bytes:
    data = {"address": address, "text": text}
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8", "surrogatepass"
    )


def is_activity(line: Entry) -> bool:
    return isinstance(line, (EditLine, DeliveryLine))


def append(
    record: Files,
    entries: Sequence[Pending],
    *,
    held_codes: Mapping[str, str],
    wait: float,
) -> None:
    """Write images, then code texts, then lines, so no line names what is unwritten.

    `held_codes` are the code texts the record already holds, and `wait`
    the seconds to wait for a file another writer holds.
    """

    folder = record.requests.parent
    _refuse_link(folder)
    folder.mkdir(parents=True, exist_ok=True)
    _mark_union(folder)
    for entry in entries:
        image = line_image(entry.line)
        if image is not None and entry.image is not None:
            store_image(folder / "images", image.sha256, entry.image)
    retried = any(entry.attempted for entry in entries)
    codes = {
        address: text
        for entry in entries
        for address, text in entry.codes.items()
        if address not in held_codes
    }
    if codes:
        _append_lines(
            record.codes,
            [code_line(address, text) for address, text in codes.items()],
            skip_held=retried,
            wait=wait,
        )
    for path, wanted in (
        (record.requests, lambda entry: not is_activity(entry.line)),
        (record.activity, lambda entry: is_activity(entry.line)),
    ):
        lines = [entry.data for entry in entries if wanted(entry)]
        if lines:
            _append_lines(path, lines, skip_held=retried, wait=wait)


def _mark_union(folder: pathlib.Path) -> None:
    """Keep `.gitattributes` in the record folder, so git merges records by union."""

    path = folder / ".gitattributes"
    with suppress(OSError):
        # On Windows, creating a file follows a link to a missing one.
        _refuse_link(path)
        with open(path, "x", encoding="utf-8") as file:
            file.write(GITATTRIBUTES)


def _refuse_link(path: pathlib.Path) -> None:
    if path.is_symlink():
        raise OSError(
            f"{path} is a symbolic link, and Lens writes its record only to its "
            "own files. Remove the link to keep the record."
        )


def _open(path: pathlib.Path, mode: str) -> IO[bytes]:
    """Open a record file to write to it, and never what a symbolic link names."""

    _refuse_link(path)
    return open(
        path,
        mode,
        # A link that took the name since the check fails here.
        opener=lambda name, flags: os.open(
            name, flags | getattr(os, "O_NOFOLLOW", 0), 0o666
        ),
    )


def _append_lines(
    path: pathlib.Path, lines: Sequence[bytes], *, skip_held: bool, wait: float
) -> None:
    """Append whole newline-terminated lines under the writer lock.

    With `skip_held`, lines the file already holds stay out, so a retried
    write or move adds nothing twice. A held line counts with either line
    ending.
    """

    for _attempt in range(3):
        with _open(path, "a+b") as handle, _exclusive(handle, wait):
            # A move retired the file this handle locked: open the name again.
            if not _names(handle, path):
                continue
            size = _end_last_line(handle)
            if size == 0:
                _sync_directory(path.parent)
            held: set[bytes] = set()
            if skip_held and size:
                handle.seek(0)
                held = {raw.removesuffix(b"\r") for raw in handle.read().split(b"\n")}
            payload = b"".join(line for line in lines if line[:-1] not in held)
            if payload:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            return
    raise OSError(f"The record file {path} kept moving while Lens wrote to it.")


def store_image(directory: pathlib.Path, sha256: str, data: bytes) -> None:
    """Write a PNG under its digest unless the file already holds it."""

    final = directory / f"{sha256}.png"
    try:
        if hashlib.sha256(final.read_bytes()).hexdigest() == sha256:
            return
    except FileNotFoundError:
        pass
    _refuse_link(directory)
    directory.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=directory, prefix=f".{sha256}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, final)
    except BaseException:
        pathlib.Path(temporary).unlink(missing_ok=True)
        raise
    _sync_directory(directory)


def move_record(old: Files, new: Files, *, wait: float) -> None:
    """Move a renamed notebook's record files and copy the images its lines name."""

    _refuse_link(new.requests.parent)
    for source, target in zip(old.all(), new.all(), strict=True):
        _move_file(source, target, wait=wait)


def _move_file(old: pathlib.Path, new: pathlib.Path, *, wait: float) -> None:
    """Move one record file and copy the images its lines name.

    The old file stays locked until it is empty. A writer that waited on it
    meanwhile finds the name gone and appends under the name it was given.
    Lines the new file already holds are skipped, so a retried move adds
    nothing twice. Images stay in the old folder too, because other records
    there may name them.
    """

    try:
        source = _open(old, "r+b")
    except FileNotFoundError:
        return
    with source, _exclusive(source, wait):
        _end_last_line(source)
        source.seek(0)
        data = source.read()
        if new.parent != old.parent:
            _copy_images(data, old.parent / "images", new.parent / "images")
        new.parent.mkdir(parents=True, exist_ok=True)
        _append_lines(
            new,
            [line + b"\n" for raw in data.split(b"\n") if (line := raw.rstrip(b"\r"))],
            skip_held=True,
            wait=wait,
        )
        source.truncate(0)
        source.flush()
        os.fsync(source.fileno())
        # Windows keeps an open file in place. The empty file then holds nothing.
        with suppress(OSError):
            old.unlink()


def _names(handle: IO[bytes], path: pathlib.Path) -> bool:
    """Return whether `path` still names the file `handle` holds."""

    try:
        named = path.stat()
    except FileNotFoundError:
        return False
    held = os.fstat(handle.fileno())
    return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)


def _copy_images(data: bytes, source: pathlib.Path, target: pathlib.Path) -> None:
    for raw in data.splitlines():
        line = parse_line(raw)
        if line is None and (converted := read_record_1(raw)) is not None:
            line = converted.line
        image = line_image(line) if line is not None else None
        if image is None:
            continue
        try:
            png = (source / f"{image.sha256}.png").read_bytes()
        except FileNotFoundError:
            continue
        if hashlib.sha256(png).hexdigest() == image.sha256:
            store_image(target, image.sha256, png)


def _sync_directory(directory: pathlib.Path) -> None:
    """Make a new or replaced entry in `directory` survive a power loss."""

    if sys.platform == "win32":
        return
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _end_last_line(handle: IO[bytes]) -> int:
    """End a complete final line that lost its newline, or drop an unfinished one, and return the size."""

    size = handle.seek(0, os.SEEK_END)
    if size == 0:
        return 0
    start = max(0, size - MAX_LINE_BYTES - 1)
    handle.seek(start)
    tail = handle.read()
    if tail.endswith(b"\n"):
        return size
    end = tail.rfind(b"\n")
    # A final line longer than any Lens writes ends too, so readers skip it whole.
    if (end < 0 and start > 0) or _complete(tail[end + 1 :]):
        handle.write(b"\n")
        return size + 1
    committed = start + end + 1 if end >= 0 else 0
    handle.truncate(committed)
    return committed


def _complete(raw: bytes) -> bool:
    """Whether `raw` is a whole JSON object, which no unfinished write of one is."""

    try:
        return isinstance(json.loads(raw), dict)
    except (ValueError, RecursionError):
        return False


@contextmanager
def _exclusive(handle: IO[bytes], wait: float) -> Generator[None, None, None]:
    deadline = time.monotonic() + wait
    while not _try_lock(handle):
        if time.monotonic() >= deadline:
            raise TimeoutError("Another writer holds the Lens record.")
        time.sleep(0.02)
    try:
        yield
    finally:
        _unlock(handle)


def _try_lock(handle: IO[bytes]) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(_LOCKED_BYTE)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in _BUSY:
            return False
        raise
    return True


def _unlock(handle: IO[bytes]) -> None:
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(_LOCKED_BYTE)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        return
