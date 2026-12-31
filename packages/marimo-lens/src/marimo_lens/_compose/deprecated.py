"""Keep code written for marimo-lens 0.2.x running, with a warning that names the replacement.

marimo-lens 0.4.0 removes this module and `marimo_lens.agent`. With them go
the `Constructed` base of `Lens`, `__getattr__` in the package, and
`Held.arguments`.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, Self, TypedDict, TypeVar, cast

from .._adapters.files.settings import file_settings
from .._adapters.marimo_kernel.kernel import current_runtime_scope, notebook_path
from .._core.request import RevealStep
from .._core.settings import layered
from .._core.types import (
    Diagnostic,
    RecordedChange,
    RecordedImage,
    RecordedRequest,
)

if TYPE_CHECKING:
    from .kernel import Lens

_Mounted = TypeVar("_Mounted", bound="Lens")


class RecordOptions(TypedDict, total=False):
    """The fields of `Record` as a dict. Deprecated with it."""

    keep: Literal["notebook", "session"]
    images: bool
    history: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Record:
    """The record `Lens(record=...)` keeps. Deprecated: the notebook's settings hold it."""

    keep: Literal["notebook", "session"] = "notebook"
    images: bool = True
    history: bool = True


_REMOVED = {
    "context": (
        "Read the open requests from lens.requests, one request's context from "
        "lens.brief(), and the resolved requests from lens.history()."
    ),
    "start_activity": (
        "Call lens.brief() for a request. The page shows the work on it until "
        "lens.resolve()."
    ),
    "stop_activity": "lens.resolve() ends the work the page shows for a request.",
    "identity": (
        "A notebook has one Lens, which marimo_lens.connect() returns in each call."
    ),
}


class Constructed:
    """What a `Lens` still takes from 0.2.x: construction, and errors for its old methods."""

    def __new__(
        cls,
        *,
        record: Record | RecordOptions | bool | None = None,
        dom_selector: str | None = None,
    ) -> Self:
        settings = record_settings(record)
        if dom_selector is not None:
            settings["dom_selector"] = dom_selector
        lens = mount_with(cast("type[Lens]", cls), settings)
        # On 0.2.x, a Lens without `record` wrote no files.
        writes = record is None and lens._settings.record == "notebook"
        warn(
            "marimo_lens.Lens()",
            "Call marimo_lens.mount() instead."
            + setting_lines(settings)
            + (
                "\nLens now records requests in files beside the notebook.\n"
                'To keep them in memory, set record = "session" under\n'
                "[tool.marimo-lens] in the nearest pyproject.toml."
                if writes
                else ""
            ),
        )
        return cast("Self", lens)

    def __init__(self, **_arguments: object) -> None:
        """Leave the Lens that `__new__` returns as mounting built it."""

    if not TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any:
            if name in _REMOVED:
                raise AttributeError(
                    f"marimo-lens 0.3.0 removed Lens.{name}. {_REMOVED[name]} "
                    "Agents read the workflow in marimo_lens.skill().body.",
                )
            raise AttributeError(
                f"{type(self).__name__!r} object has no attribute {name!r}"
            )


def mount_with(kind: type[_Mounted], arguments: Mapping[str, object]) -> _Mounted:
    """Mount a `kind` Lens with `arguments` over the notebook's file settings.

    They hold until marimo edits or deletes the cell that runs now, and
    outside a cell until the runtime ends.

    Raises:
        LensError: `settings_invalid`: a value does not fit its setting.
    """

    from .kernel import new_runtime
    from .mount import mount_lens, notebook_cell
    from .registry import LOCK, held_in

    checked = layered([("marimo_lens.Lens()", arguments)])
    values = {name: getattr(checked, name) for name in arguments}
    scope = current_runtime_scope()
    if not values or scope is None:
        return mount_lens(kind)
    settings = replace(file_settings(notebook_path()), **values)
    with LOCK:
        held = held_in(scope, lambda: new_runtime(settings))
        held.keep_arguments(notebook_cell(), values)
        return mount_lens(kind)


def record_settings(
    record: Record | RecordOptions | bool | None,
) -> dict[str, object]:
    """Return the `[tool.marimo-lens]` keys that say what `record` said on 0.2.x."""

    if record is None:
        return {}
    if isinstance(record, bool):
        record = Record(keep="notebook" if record else "session")
    elif isinstance(record, Mapping):
        record = Record(**record)
    settings: dict[str, object] = {"record": record.keep}
    # Images were the default, so `record_images` in the files stands.
    if record.images is not True:
        settings["record_images"] = record.images
    return settings


def setting_lines(settings: Mapping[str, object]) -> str:
    """Return the lines to add where `settings` differ from what the notebook's files give."""

    files = file_settings(notebook_path())
    lines = [
        # A JSON string or boolean is the same value in TOML.
        f"{name} = {json.dumps(value, ensure_ascii=False)}"
        for name, value in settings.items()
        if value != getattr(files, name)
    ]
    if not lines:
        return ""
    return "\n".join(
        [
            "\nTo keep the arguments, put these lines in the nearest pyproject.toml",
            "or in the notebook's script metadata:",
            "[tool.marimo-lens]",
            *lines,
        ]
    )


def warn(name: str, instead: str) -> None:
    """Warn at the line that called the caller of this function.

    marimo's console does not wrap lines, so the message starts below the
    file path, and each line of it fits the width of a cell.
    """

    warnings.warn(
        f"\n{name} is deprecated.\nmarimo-lens 0.4.0 removes it.\n{instead}",
        FutureWarning,
        stacklevel=3,
    )


_MOVED = {
    kind.__name__: kind
    for kind in (
        Diagnostic,
        RecordedChange,
        RecordedImage,
        RecordedRequest,
        RevealStep,
    )
}
"""The types that `marimo_lens.types` exports now."""

_WITHOUT_SUCCESSOR = frozenset(
    {
        "ActivityHandle",
        "CellReference",
        "ChatRequestReference",
        "LensContext",
        "LensReferences",
        "NotebookReference",
        "RequestReference",
        "SelectionReference",
        "SelectionTargetReference",
    }
)
"""The types of what `Lens.context()` and the activities returned.

`typing.Any` stands for each, so an annotation still evaluates, while calling
one or passing it to `isinstance()` raises a `TypeError`.
"""


def deprecated_name(name: str) -> object:
    """The package's `__getattr__`: the 0.2.x names that `marimo_lens` still exports."""

    if name == "notebook_lens":
        from .mount import mounted

        warn("marimo_lens.notebook_lens()", "Call marimo_lens.mounted() instead.")
        return mounted
    if name in ("Record", "RecordOptions"):
        warn(
            f"marimo_lens.{name}",
            "Set record and record_images under [tool.marimo-lens] instead,\n"
            "in the nearest pyproject.toml or in the notebook's script metadata.",
        )
        return Record if name == "Record" else RecordOptions
    if name in _MOVED:
        warn(
            f"marimo_lens.{name}",
            f"Write this instead:\nfrom marimo_lens.types import {name}",
        )
        return _MOVED[name]
    if name in _WITHOUT_SUCCESSOR:
        warn(
            f"marimo_lens.{name}",
            "No type replaces it. Until then it is typing.Any.\n"
            "Delete the import and the annotations that use it.",
        )
        return Any
    raise AttributeError(f"module 'marimo_lens' has no attribute {name!r}")
