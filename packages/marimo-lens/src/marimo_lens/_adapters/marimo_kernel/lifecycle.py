"""Bind the mounted Lens to marimo's cell lifecycle."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from .kernel import RuntimeReadError, runtime_context


def keep_comms(*comms: object) -> Callable[[], None]:
    """Take `comms` and the widget modules they serve out of marimo's cell lifecycle.

    marimo registers a `CommLifecycleItem` on the cell that opens a widget
    comm and closes the comm when that cell reruns or is deleted. Opening an
    anywidget's comm also serves its ESM as a virtual file, and the
    `VirtualFileLifecycleItem` on the same cell removes that file when the
    cell reruns, since no output references it, or is deleted. A browser
    that displays the widget later imports the module from that file.

    The mounted Lens belongs to the runtime, so its comm and its layout's
    comm stay open, and its module stays served, until `Lens.close()` or
    the runtime ends. Every other item stays with its cell. The returned
    callable removes the module's file, as deleting its cell would. It holds
    the runtime's virtual file registry alone, since a Lens that held the
    runtime context would keep the runtime from ending.
    """

    from marimo._plugins.ui._impl.anywidget.init import CommLifecycleItem
    from marimo._runtime.virtual_file import VirtualFile, VirtualFileLifecycleItem

    try:
        context = runtime_context()
        registry = context.cell_lifecycle_registry.registry
        served = context.virtual_file_registry
    except (RuntimeReadError, AttributeError):
        return lambda: None
    modules = {
        spec.url
        for comm in comms
        if (spec := getattr(comm, "esm_spec", None)) is not None
    }
    files: list[VirtualFile] = []
    for cell_id, members in tuple(registry.items()):
        native: set[object] = set()
        for item in members:
            if type(item) is CommLifecycleItem:
                if any(item._comm is comm for comm in comms):
                    native.add(item)
            elif (
                type(item) is VirtualFileLifecycleItem
                and item.virtual_file.url in modules
            ):
                # Each file has a unique name, so one item serves each module.
                modules.discard(item.virtual_file.url)
                native.add(item)
                files.append(item.virtual_file)
        if native:
            # A new set keeps any iterator over the old one valid.
            registry[cell_id] = members - native

    def release() -> None:
        for file in files:
            served.remove(file)

    return release


def watch_cell(cell_id: str, gone: Callable[[], None]) -> None:
    """Call `gone` once marimo edits or deletes `cell_id`.

    marimo disposes a cell's lifecycle items when the cell runs again, and as
    a deletion when it edits or deletes the cell or edits one upstream of it.
    A plain rerun keeps the watch.
    """

    from marimo._runtime.cell_lifecycle_item import CellLifecycleItem

    class Watch(CellLifecycleItem):
        def create(self, context: Any) -> None:
            pass

        def dispose(self, context: Any, deletion: bool) -> bool:
            if deletion:
                gone()
            return deletion

    with contextlib.suppress(RuntimeReadError, AttributeError):
        runtime_context().cell_lifecycle_registry.inject(cell_id, Watch())
