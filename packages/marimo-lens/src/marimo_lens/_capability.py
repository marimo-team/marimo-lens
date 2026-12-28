"""Read the installed Lens agent briefing."""

from __future__ import annotations

import sys
from types import ModuleType

from ._agent import skill

__all__ = []

# pydoc's NAME line shows this first line alone, so `help()` on this module
# opens with when an agent needs Lens. Code mode's own listing shows only the
# capability name and its import.
_SUMMARY = (
    "The analyst's requests and what earlier ones changed. Open a chat request "
    "and read the brief before working on it."
)


class _CapabilityModule(ModuleType):
    def __dir__(self) -> list[str]:
        # pydoc enumerates members four times after reading the docstring.
        # Keep the resource-backed property out of those member scans.
        return [name for name in super().__dir__() if name != "__doc__"]

    # marimo discovers this module through metadata. Read the skill when help()
    # requests the briefing, so discovery and imports stay lazy. Its reference
    # files load on demand through `marimo_lens.skill()`.
    @property
    def __doc__(self) -> str | None:  # pyrefly: ignore [bad-override]
        summary = self.__dict__.get("__doc__")
        if not isinstance(summary, str):
            return None
        return f"{_SUMMARY}\n\n{skill().body.strip()}\n"

    @__doc__.setter
    def __doc__(self, value: str | None) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.__dict__["__doc__"] = value


sys.modules[__name__].__class__ = _CapabilityModule
