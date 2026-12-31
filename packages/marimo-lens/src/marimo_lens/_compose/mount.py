"""Mount the one Lens of a marimo runtime: `mount()`, `mounted()`, and marimo's hook."""

from __future__ import annotations

from typing import TypeVar

from .._adapters.files.settings import file_settings
from .._adapters.marimo_kernel.kernel import (
    current_cell_id,
    current_runtime_scope,
    embedded,
    notebook_path,
)
from .._adapters.marimo_kernel.snapshot import runtime_cell_status
from .._core.errors import LensError
from .._core.settings import Settings
from .kernel import Lens, edit_session, new_runtime
from .registry import LOCK, Held, held_in, mounted_in

_Mounted = TypeVar("_Mounted", bound=Lens)


def mount() -> Lens:
    """Mount the notebook's Lens, and return it.

    A marimo runtime holds one Lens. `mount()` creates it when none is
    mounted, and otherwise returns the mounted one with its open selections,
    marks, receipts, and browser views. A cell that ends with `mount()`
    displays it.

    The notebook's files hold its settings: `[tool.marimo-lens]` in the nearest
    `pyproject.toml`, and in the notebook's script metadata over it. `mount()`
    reads them again and applies what changed in place, except that a session
    record stays in memory until the kernel restarts.

    The Lens closes when the marimo runtime ends. Requests still open stay
    open in the record, and the next kernel lists them as interrupted.

    Examples:
        ```python
        marimo_lens.mount()
        ```

    Raises:
        LensError: `lens_unavailable`: no marimo runtime is active.
        LensError: `settings_invalid`: a settings file is invalid.
    """

    return mount_lens(Lens)


def mounted() -> Lens | None:
    """Return the Lens mounted in the active marimo runtime, or None.

    It never mounts or configures one. A cell that ends with `mounted()`
    displays a view of the mounted widget. Removing that output ends the
    view, and the Lens with its other views stays mounted.
    """

    return mounted_in(current_runtime_scope())


def in_runtime() -> bool:
    """Return whether code runs in a marimo runtime, where a Lens can mount."""

    return current_runtime_scope() is not None


def automatic_lens() -> Lens | None:
    """Return the Lens marimo shows next to the output of its import cell, or None.

    marimo calls this after a notebook cell that imports marimo runs in a
    live `marimo edit` session. The call mounts the notebook's Lens when its
    settings leave `autoload` on, and applies changed settings to a mounted
    one. It returns the Lens for one cell to show: this one, unless another
    cell shows it. Once marimo edits or deletes that cell, the next import
    cell to run shows it. While the settings turn `editor.visible` off, the
    call returns None, so `mounted()` returns a Lens that no import cell
    shows. A call from the setup cell does the same, since marimo never shows
    that cell's output. Every other call returns None.
    """

    cell_id = notebook_cell()
    scope = current_runtime_scope()
    if scope is None or cell_id is None or not edit_session():
        return None
    settings = file_settings(notebook_path())
    with LOCK:
        if mounted_in(scope) is None and not settings.autoload:
            return None
        held, lens = _apply(Lens, scope, settings)
        if settings.editor_visible and not held.shown_in - {cell_id}:
            return lens if held.show_in(cell_id) else None
        # marimo drops the Lens from this cell's output.
        held.shown_in.discard(cell_id)
        return None


def mount_lens(kind: type[_Mounted]) -> _Mounted:
    """Mount a `kind` Lens as `mount()` does. Tests mount browser-driven Lenses."""

    scope = current_runtime_scope()
    if scope is None:
        raise LensError(
            "lens_unavailable",
            "mount() runs in a marimo notebook's kernel, and none is active here.",
        )
    settings = file_settings(notebook_path())
    cell_id = notebook_cell()
    with LOCK:
        held, lens = _apply(kind, scope, settings)
        if cell_id is not None:
            held.show_in(cell_id)
        return lens


def notebook_cell() -> str | None:
    """The notebook cell that runs now, or None in code mode and in an app the notebook embeds."""

    cell_id = current_cell_id()
    if cell_id is None or embedded() or runtime_cell_status(cell_id) != "available":
        return None
    return cell_id


def _apply(
    kind: type[_Mounted], scope: object, settings: Settings
) -> tuple[Held, _Mounted]:
    """Return the mounted Lens with `settings`, creating it the first time."""

    held = held_in(scope, lambda: new_runtime(settings))
    settings = held.over(settings)
    lens = held.lens
    if lens is None:
        # Closing the widget leaves the runtime and its journal alive.
        if settings.record == "session":
            held.runtime.stop_writing()
        lens = held.lens = kind._create(settings, held.runtime)
    elif isinstance(lens, kind):
        lens._configure(settings)
    else:
        raise TypeError(f"The mounted Lens is not a {kind.__name__}.")
    return held, lens
