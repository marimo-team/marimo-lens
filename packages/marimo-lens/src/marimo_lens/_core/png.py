"""PNG bytes that marimo displays as an image."""

from __future__ import annotations

import base64
from dataclasses import dataclass


@dataclass(frozen=True)
class _PngOutput:
    data_url: str

    def _mime_(self) -> tuple[str, str]:
        return ("image/png", self.data_url)


class PngBytes(bytes):
    """PNG bytes that marimo renders as the image they hold.

    marimo's chat hands the image that a code-mode call ends with to its model,
    as it does for `ctx.screenshot()`. The value stays `bytes` for code
    that writes or hashes it.
    """

    __slots__ = ()

    # marimo applies the display protocol before its registered bytes formatter.
    def _display_(self) -> _PngOutput:
        encoded = base64.b64encode(self).decode("ascii")
        return _PngOutput(f"data:image/png;base64,{encoded}")
