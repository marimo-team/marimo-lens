"""Keep a notebook runtime's record in memory.

`MemoryJournal` keeps the lines, the PNGs, and the code texts they name for
the runtime's lifetime, as in a marimo app, in Pyodide, or once a notebook's
journal stopped writing.
"""

from __future__ import annotations

import pathlib
import threading
from collections import Counter, deque
from collections.abc import Iterator, Mapping, Sequence

from ..._core.ports import Journal
from ..._core.record.lines import Entry, serialize_line
from ..._core.record.read import (
    RecordHealth,
    RecordRead,
    entries_read,
    line_codes,
    line_image,
    new_lines,
)

MAX_MEMORY_LINES = 1_024
MAX_MEMORY_BYTES = 64 * 1024 * 1024


class MemoryJournal:
    """Keep the newest lines in memory for one notebook runtime.

    The journal holds at most `MAX_MEMORY_LINES` lines within
    `MAX_MEMORY_BYTES`, counting each image and code text once. Older
    batches leave first, each as a whole, and the health reason counts their
    lines. The newest batch always stays.

    `start` is what a journal that stopped writing held, which stays beside
    those bounds, and `images` that journal, which still finds its PNGs.
    """

    __slots__ = (
        "_batches",
        "_bytes",
        "_codes",
        "_count",
        "_evicted",
        "_images",
        "_lock",
        "_read",
        "_start",
        "_started_images",
        "_uses",
    )

    def __init__(
        self, start: RecordRead | None = None, *, images: Journal | None = None
    ) -> None:
        self._start = start or entries_read((), RecordHealth("session"))
        self._started_images = images
        self._lock = threading.Lock()
        self._batches: deque[tuple[tuple[Entry, ...], int]] = deque()
        self._images: dict[str, bytes] = {}
        self._codes: dict[str, str] = {}
        self._uses: Counter[str] = Counter()
        self._bytes = 0
        self._count = 0
        self._evicted = 0
        # The last read, kept while nothing changes so callers can tell an
        # unchanged record by identity.
        self._read: RecordRead | None = None

    def accept(
        self,
        lines: Sequence[Entry],
        *,
        images: Mapping[str, bytes] | None = None,
        codes: Mapping[str, str] | None = None,
    ) -> RecordHealth:
        with self._lock:
            lines = new_lines(lines, self._lines())
            if not lines:
                return self._health()
            self._read = None
            size = sum(len(serialize_line(line)) for line in lines)
            self._batches.append((tuple(lines), size))
            self._bytes += size
            self._count += len(lines)
            for line in lines:
                image = line_image(line)
                if image is not None:
                    if image.sha256 not in self._images:
                        self._images[image.sha256] = (images or {})[image.sha256]
                        self._bytes += len(self._images[image.sha256])
                    self._uses[image.sha256] += 1
                for address in line_codes(line):
                    text = (codes or {}).get(address)
                    if address not in self._codes and text is not None:
                        self._codes[address] = text
                        self._bytes += len(text)
                    self._uses[address] += 1
            while len(self._batches) > 1 and (
                self._count > MAX_MEMORY_LINES or self._bytes > MAX_MEMORY_BYTES
            ):
                self._evict()
            return self._health()

    def image(self, sha256: str) -> bytes | None:
        with self._lock:
            held = self._images.get(sha256)
        if held is None and self._started_images is not None:
            return self._started_images.image(sha256)
        return held

    def image_path(self, sha256: str) -> pathlib.Path | None:
        if self._started_images is None:
            return None
        return self._started_images.image_path(sha256)

    @property
    def path(self) -> pathlib.Path | None:
        return None

    def stop(self) -> Journal:
        return self

    def read(self) -> RecordRead:
        with self._lock:
            health = self._health()
            if self._read is None or self._read.health != health:
                self._read = entries_read(
                    self._lines(),
                    health,
                    codes={**self._start.codes, **self._codes},
                    skipped=self._start.skipped,
                    truncated=self._start.truncated,
                    error=self._start.error,
                )
            return self._read

    def _lines(self) -> Iterator[Entry]:
        yield from self._start.entries()
        for batch, _size in self._batches:
            yield from batch

    def _evict(self) -> None:
        batch, size = self._batches.popleft()
        self._bytes -= size
        self._count -= len(batch)
        self._evicted += len(batch)
        for line in batch:
            image = line_image(line)
            held = [*(() if image is None else (image.sha256,)), *line_codes(line)]
            for key in held:
                self._uses[key] -= 1
                if self._uses[key] > 0:
                    continue
                del self._uses[key]
                if key in self._images:
                    self._bytes -= len(self._images.pop(key))
                elif key in self._codes:
                    self._bytes -= len(self._codes.pop(key))

    def _health(self) -> RecordHealth:
        reason = "Kept in this notebook runtime until it restarts."
        if self._evicted:
            noun = "line" if self._evicted == 1 else "lines"
            reason += f" The {self._evicted} oldest {noun} no longer fit."
        return RecordHealth("session", reason)
