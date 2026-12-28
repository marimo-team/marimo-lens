"""Read marimo's kernel context: runtime scope, running cell, and notebook file."""

from __future__ import annotations

import os
import pathlib
import sys
import threading
from collections.abc import Callable, Mapping
from typing import Any


def current_runtime_scope() -> object | None:
    """Return the notebook's marimo UI registry as an opaque runtime identity.

    An app that the notebook embeds shares the notebook's runtime.
    """

    try:
        return read_runtime_attribute(root_context(), "ui_element_registry")
    except RuntimeReadError:
        return None


def embedded() -> bool:
    """Return whether the code that runs belongs to an app the notebook embeds.

    In a kernel, `app.embed()` runs the app in a context of its own. In a
    script, it runs the app with `app.run()` in the script's context,
    under a `__main__` module named for the app's file.
    """

    from marimo._runtime.context.script_context import ScriptRuntimeContext

    try:
        context = runtime_context()
        if read_runtime_attribute(context, "parent") is not None:
            return True
    except RuntimeReadError:
        return False
    if not isinstance(context, ScriptRuntimeContext):
        return False
    running = getattr(sys.modules.get("__main__"), "__file__", None)
    return _absolute(running) != _absolute(context.filename)


def _absolute(name: object) -> str | None:
    return os.path.abspath(name) if isinstance(name, str) and name else None


def current_cell_id() -> str | None:
    """Return the ID of the notebook cell that is executing, if any."""

    try:
        execution = read_runtime_attribute(runtime_context(), "execution_context")
        cell_id = read_runtime_attribute(execution, "cell_id")
    except RuntimeReadError:
        return None
    return str(cell_id) if cell_id is not None else None


def shows_output(cell_id: str) -> bool:
    """Whether marimo's editor shows what `cell_id` outputs. Its setup cell shows errors alone."""

    from marimo._ast.names import SETUP_CELL_NAME

    return cell_id != SETUP_CELL_NAME


def editor_kernel(*, published: Callable[[], bool]) -> bool:
    """Distinguish a live editor from a run, script, or export.

    Export also uses edit mode. A live server can identify itself through
    kernel metadata or its local host record, independently of the inbox API.
    """

    try:
        context = root_context()
        if read_runtime_attribute(context, "session_mode") != "edit":
            return False
        kernel = read_runtime_attribute(context, "_kernel")
        metadata = read_runtime_attribute(kernel, "app_metadata")
        return (
            read_runtime_attribute(metadata, "agent_connection") is not None
            or published()
        )
    except RuntimeReadError:
        return False


class RuntimeReadError(RuntimeError):
    """A host-owned runtime value could not be read."""

    def __init__(self, source: Exception) -> None:
        self.source = source
        name = type(source).__name__
        detail = source.args[0] if len(source.args) == 1 else None
        super().__init__(f"{name}: {detail}" if isinstance(detail, str) else name)


def record_path() -> pathlib.Path | None:
    """Return the notebook's Lens record file, or None for an unsaved notebook.

    The record lives in the notebook's `__marimo__` folder, which marimo
    resolves through `notebook_output_dir()` and `sys.pycache_prefix`.
    """

    path = notebook_path()
    return None if path is None else record_path_for(path)


def notebook_filename(context: Any, namespace: Mapping[str, Any]) -> str:
    # marimo updates the notebook's __file__ when it renames the file, but
    # keeps the runtime context's filename from kernel start.
    try:
        current = read_namespace_value(namespace, "__file__")
    except (KeyError, RuntimeReadError):
        current = None
    if isinstance(current, str) and current:
        return current
    return str(getattr(context, "filename", "") or "")


def runtime_globals(context: Any) -> tuple[Mapping[str, Any], bool]:
    # The private runtime context may expose globals through a failing descriptor.
    try:
        value = read_runtime_attribute(context, "globals")
    except RuntimeReadError:
        return {}, False
    if not isinstance(value, Mapping):
        return {}, False
    return value, True


def runtime_context() -> Any:
    """Return marimo's runtime context or raise `RuntimeReadError`."""

    from marimo._runtime.context import get_context

    return read_runtime_context(get_context)


def root_context() -> Any:
    """Return the runtime context of the notebook, past any app it embeds.

    `app.embed()` runs the embedded app in a context of its own, whose
    `parent` leads back to the notebook's context.
    """

    context = runtime_context()
    while (parent := read_runtime_attribute(context, "parent")) is not None:
        context = parent
    return context


def read_runtime_context(get_context: Callable[[], Any]) -> Any:
    try:
        return get_context()
    except Exception as error:
        raise RuntimeReadError(error) from error


def read_runtime_attribute(value: Any, name: str) -> Any:
    try:
        return getattr(value, name, None)
    except Exception as error:
        raise RuntimeReadError(error) from error


def read_namespace_value(namespace: Mapping[str, Any], name: str) -> Any:
    try:
        return namespace[name]
    except KeyError:
        raise
    except Exception as error:
        raise RuntimeReadError(error) from error


def record_path_for(notebook: pathlib.Path) -> pathlib.Path:
    """Return the Lens record file of the notebook at `notebook`.

    marimo mirrors only absolute paths under `sys.pycache_prefix`, and the
    kernel names its notebook by absolute path, so a relative one resolves
    from the working directory first.
    """

    from marimo._utils.paths import notebook_output_dir

    notebook = notebook.absolute()
    return notebook_output_dir(notebook) / "lens" / f"{notebook.name}.jsonl"


def notebook_path() -> pathlib.Path | None:
    """The notebook file this kernel runs, or None while it has no name.

    An app the notebook embeds reads the notebook's file.
    """

    from marimo._runtime.context.script_context import ScriptRuntimeContext

    try:
        context = root_context()
    except RuntimeReadError:
        return None
    if isinstance(context, ScriptRuntimeContext):
        # A script's `__file__` names an app it embeds while that app runs.
        filename = str(context.filename or "")
    else:
        namespace, _complete = runtime_globals(context)
        filename = notebook_filename(context, namespace)
    return pathlib.Path(filename).absolute() if filename else None


def marimo_thread(target: Callable[[], None]) -> threading.Thread:
    """A marimo thread, so traits Lens publishes from it reach the browser.

    `mo.Thread` routes `print` through an override it installs in the
    notebook's globals, which marimo otherwise avoids for libraries such as
    numba. Lens never prints, so the notebook keeps the `print` it had.
    """

    from marimo._runtime.threads import Thread

    try:
        namespace, _complete = runtime_globals(runtime_context())
    except RuntimeReadError:
        namespace = {}
    had_print = "print" in namespace
    thread = Thread(target=target, daemon=True)
    if not had_print and isinstance(namespace, dict):
        namespace.pop("print", None)
    return thread
