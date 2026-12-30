"""The settings of a notebook's Lens, and the `[tool.marimo-lens]` tables that set them.

The settings layer the built-in defaults, `[tool.marimo-lens]` in the
notebook's `pyproject.toml`, and `[tool.marimo-lens]` in the notebook's
script metadata. A later layer overrides an earlier one key by key, and
`[tool.marimo-lens.editor]` key by key within it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias, cast

from pydantic import ValidationError

from .bounds import DOM_SELECTOR_ADAPTER
from .context.policy import Policy, policy_from_fields
from .errors import LensError

KEYS = ("autoload", "editor", "record", "record_images", "dom_selector", "policy")
EDITOR_KEYS = ("visible",)

Keep: TypeAlias = Literal["notebook", "session"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Settings:
    """What the notebook's files say about its Lens.

    `autoload` decides whether marimo's editor mounts a Lens on its own,
    and `editor_visible` whether the editor displays the mounted Lens on
    its own. `record` is where the record lives: in the notebook's folder, or
    in memory for this session. `record_images` keeps each resolved
    selection's annotated PNG in it.
    """

    autoload: bool = True
    editor_visible: bool = True
    record: Keep = "notebook"
    record_images: bool = True
    dom_selector: str | None = None
    policy: Policy = field(default_factory=Policy)


def layered(layers: Sequence[tuple[str, object]]) -> Settings:
    """Return the defaults with each `(source, table)` layer over them, in order.

    Raises:
        LensError: `settings_invalid`: a table holds an unknown key or a
            value of the wrong shape. The message names the source and key.
    """

    values: dict[str, Any] = {}
    for source, table in layers:
        values.update(_layer(source, table))
    return Settings(**values)


def _layer(source: str, table: object) -> dict[str, Any]:
    if not isinstance(table, Mapping):
        raise invalid(source, "[tool.marimo-lens] must be a table.")
    values: dict[str, Any] = {}
    for key, value in cast(Mapping[object, object], table).items():
        name = str(key)
        if name == "editor":
            values.update(_editor(source, value))
            continue
        try:
            values[name] = _value(name, value)
        except (TypeError, ValueError) as error:
            raise invalid(source, str(error), key=name) from error
    return values


def _editor(source: str, table: object) -> dict[str, Any]:
    if not isinstance(table, Mapping):
        raise invalid(source, "editor must be a table.", key="editor")
    values: dict[str, Any] = {}
    for key, value in cast(Mapping[object, object], table).items():
        name = str(key)
        if name != "visible":
            raise invalid(
                source,
                f"Unknown key. Choose from {list(EDITOR_KEYS)!r}.",
                key=f"editor.{name}",
            )
        if not isinstance(value, bool):
            raise invalid(
                source, "visible must be true or false.", key="editor.visible"
            )
        values["editor_visible"] = value
    return values


def _value(key: str, value: object) -> object:
    if key in ("autoload", "record_images"):
        if not isinstance(value, bool):
            raise TypeError(f"{key} must be true or false.")
        return value
    if key == "record":
        if value not in ("notebook", "session"):
            raise ValueError('record must be "notebook" or "session".')
        return value
    if key == "dom_selector":
        return _dom_selector(value)
    if key == "policy":
        return policy_from_fields(value)
    raise TypeError(f"Unknown key. Choose from {list(KEYS)!r}.")


def _dom_selector(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("dom_selector must be a string.")
    selector = value.strip()
    if not selector:
        raise ValueError("dom_selector must not be empty.")
    try:
        return DOM_SELECTOR_ADAPTER.validate_python(selector)
    except ValidationError as error:
        raise ValueError(
            "dom_selector must contain nonblank valid Unicode with at most "
            "1,024 UTF-16 code units."
        ) from error


def invalid(source: str, detail: str, *, key: str | None = None) -> LensError:
    """The `settings_invalid` error for `source`, or for `key` of its table."""

    where = source if key is None else f"{source}: [tool.marimo-lens] {key}"
    return LensError("settings_invalid", f"{where}: {detail}")
