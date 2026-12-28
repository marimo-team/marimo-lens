"""Identifier adapters for the core's `Ids` port.

`random_ids` draws each identifier from the operating system's random
source, so record event IDs stay unique across kernels and machines.
`SequentialIds` counts up from one, so a headless run names the same
things the same way each time.
"""

from __future__ import annotations

import secrets
import threading


def random_ids(length: int) -> str:
    return secrets.token_hex((length + 1) // 2)[:length]


class SequentialIds:
    """Hand out `1`, `2`, `3`, and on, as zero-padded hexadecimal digits."""

    __slots__ = ("_last", "_lock")

    def __init__(self) -> None:
        self._last = 0
        self._lock = threading.Lock()

    def __call__(self, length: int) -> str:
        with self._lock:
            self._last += 1
            return f"{self._last:0{length}x}"
