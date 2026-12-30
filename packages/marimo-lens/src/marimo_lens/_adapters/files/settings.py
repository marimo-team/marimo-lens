"""Read a notebook's file settings from `pyproject.toml` and its script metadata."""

from __future__ import annotations

import os
import pathlib
import re
import stat
import threading
import tomllib
from typing import Any

from ..._core.settings import Settings, invalid, layered

# The reference implementation from PEP 723, inline script metadata.
_BLOCK = re.compile(
    r"(?m)^# /// (?P<type>[a-zA-Z0-9-]+)$\s(?P<content>(^#(| .*)$\s)+)^# ///$"
)

# A file's modification time, size, and inode, or None when no file is there.
_Identity = tuple[int, int, int] | None

# The settings last read for each notebook, with the identity of each file
# that read depended on.
_READ: dict[pathlib.Path, tuple[tuple[_Identity, ...], Settings]] = {}
_READ_LOCK = threading.Lock()


def file_settings(notebook: pathlib.Path | None) -> Settings:
    """Return the settings the files around `notebook` give, or the defaults for None.

    `[tool.marimo-lens]` in the nearest `pyproject.toml` at or above the
    notebook's folder comes first, and `[tool.marimo-lens]` in the
    notebook's `# /// script` block overrides it key by key. A call parses
    the files again once one of them changes, appears, or goes.

    Raises:
        LensError: `settings_invalid`: a file cannot be read or parsed, or
            its table is invalid. The message names the file.
    """

    if notebook is None:
        return Settings()
    sources, pyproject = _sources(notebook)
    with _READ_LOCK:
        known = _READ.get(notebook)
    if known is not None and known[0] == sources:
        return known[1]
    layers: list[tuple[str, object]] = []
    if pyproject is not None:
        table = _tool(_toml(_read(pyproject), source=str(pyproject)))
        if table is not None:
            layers.append((str(pyproject), table))
    script = _script(notebook)
    if script is not None:
        source = f"{notebook} script metadata"
        table = _tool(_toml(script, source=source))
        if table is not None:
            layers.append((source, table))
    settings = layered(layers)
    with _READ_LOCK:
        _READ[notebook] = (sources, settings)
    return settings


def _sources(
    notebook: pathlib.Path,
) -> tuple[tuple[_Identity, ...], pathlib.Path | None]:
    """Return the identities the settings depend on, and the nearest `pyproject.toml`.

    A `pyproject.toml` that appears in a folder below the nearest one
    becomes the nearest, so each folder up to it counts.
    """

    identities = [_identity(notebook)]
    for folder in (notebook.parent, *notebook.parent.parents):
        path = folder / "pyproject.toml"
        identity = _identity(path)
        identities.append(identity)
        if identity is not None:
            return tuple(identities), path
    return tuple(identities), None


def _identity(path: pathlib.Path) -> _Identity:
    try:
        found = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(found.st_mode):
        return None
    return (found.st_mtime_ns, found.st_size, found.st_ino)


def _script(notebook: pathlib.Path) -> str | None:
    try:
        text = _read(notebook)
    except FileNotFoundError:
        return None
    blocks = [
        match.group("content")
        for match in _BLOCK.finditer(text)
        if match.group("type") == "script"
    ]
    if len(blocks) > 1:
        raise invalid(str(notebook), "the notebook has several script blocks.")
    if not blocks:
        return None
    return "".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in blocks[0].splitlines(keepends=True)
    )


def _read(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError) as error:
        raise invalid(str(path), f"cannot be read: {error}") from error


def _toml(text: str, *, source: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise invalid(source, f"is not valid TOML: {error}") from error


def _tool(document: dict[str, Any]) -> object | None:
    tool = document.get("tool")
    if not isinstance(tool, dict):
        return None
    return tool.get("marimo-lens")
