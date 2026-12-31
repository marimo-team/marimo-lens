"""Hold the Lens runtime and the one mounted Lens of each marimo runtime until it ends."""

from __future__ import annotations

import logging
import threading
import weakref
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .._adapters.marimo_kernel.kernel import shows_output
from .._adapters.marimo_kernel.lifecycle import watch_cell

if TYPE_CHECKING:
    from .._core.services.runtime import LensRuntime
    from .._core.settings import Settings
    from .kernel import Lens

_LOGGER = logging.getLogger(__name__)

# Mounting checks for a Lens and creates one under this lock, so two callers
# in one runtime never mount two.
LOCK = threading.RLock()

# Reads and writes of `_HELD` alone, never held while other code runs. Python
# ends a runtime in any thread, even one that a mount in progress waits for,
# so ending takes this lock and never the mount lock.
_ENTRIES = threading.RLock()


class Held:
    """What a marimo runtime holds: its Lens runtime, its mounted Lens, and the cells that show it.

    `arguments` are the settings that deprecated `Lens(...)` calls gave, by
    the cell that ran each call, or None outside a cell.
    """

    __slots__ = ("__weakref__", "arguments", "lens", "runtime", "shown_in")

    def __init__(self, runtime: LensRuntime) -> None:
        self.runtime = runtime
        self.lens: Lens | None = None
        self.shown_in: set[str] = set()
        self.arguments: dict[str | None, Mapping[str, Any]] = {}

    def show_in(self, cell_id: str) -> bool:
        """Keep that `cell_id` shows the Lens until marimo edits or deletes that cell.

        Returns False for a cell whose output marimo never shows. Callers hold
        the mount lock.
        """

        if not shows_output(cell_id):
            return False
        if cell_id not in self.shown_in:
            self.shown_in.add(cell_id)
            held = weakref.ref(self)

            def gone() -> None:
                live = held()
                if live is not None:
                    live.shown_in.discard(cell_id)

            watch_cell(cell_id, gone)
        return True

    def keep_arguments(self, cell_id: str | None, arguments: Mapping[str, Any]) -> None:
        """Put `arguments` over the file settings until marimo edits or deletes `cell_id`."""

        watched = self.arguments.pop(cell_id, None) is not None
        # The call that ran last wins.
        self.arguments[cell_id] = arguments
        if cell_id is None or watched:
            return
        held = weakref.ref(self)

        def gone() -> None:
            live = held()
            if live is not None:
                live.arguments.pop(cell_id, None)

        watch_cell(cell_id, gone)

    def over(self, settings: Settings) -> Settings:
        for arguments in self.arguments.values():
            settings = replace(settings, **arguments)
        return settings

    def end(self) -> None:
        """End with the marimo runtime: write what waits, then close the Lens.

        The requests the Lens left open stay open in the record, so the next
        kernel shows them as interrupted.
        """

        try:
            lens, self.lens = self.lens, None
            self.runtime.end()
            if lens is not None:
                lens.close()
        except Exception:
            _LOGGER.exception("Lens could not end with its marimo runtime")


# Keyed by the runtime's scope. A runtime that marimo releases ends its Lens.
# The Lens threads that follow the editor and message agents hold marimo's
# context, so an editor kernel's Lens ends when its process exits.
_HELD: weakref.WeakKeyDictionary[object, Held] = weakref.WeakKeyDictionary()


def held_in(scope: object, runtime: Callable[[], LensRuntime]) -> Held:
    """Return what `scope` holds, starting it with `runtime()` the first time."""

    with LOCK:
        with _ENTRIES:
            held = _HELD.get(scope)
        if held is None:
            held = Held(runtime())
            with _ENTRIES:
                _HELD[scope] = held
            weakref.finalize(scope, held.end)
        return held


def mounted_in(scope: object | None) -> Lens | None:
    if scope is None:
        return None
    with LOCK, _ENTRIES:
        held = _HELD.get(scope)
        return None if held is None else held.lens


def shown_in(lens: Lens) -> str | None:
    """Return a cell that shows `lens`, the same one in any run order, or None."""

    with LOCK, _ENTRIES:
        for held in _HELD.values():
            if held.lens is lens:
                return min(held.shown_in, default=None)
    return None


def release(lens: Lens) -> None:
    with _ENTRIES:
        for held in _HELD.values():
            if held.lens is lens:
                held.lens = None
                held.shown_in.clear()
