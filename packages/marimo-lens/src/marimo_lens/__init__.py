"""Point at notebook outputs, hand them to an agent, and keep a record of each request.

A marimo runtime holds one `Lens`. `mount()` creates or returns it,
`mounted()` returns it or None, and `connect()` returns it to an agent or
raises. Its `requests` are the analyst's open selections and chat requests,
each a `Request`, and its `marks` every `Mark` on the outputs, which agents add
with `lens.mark()` to point back at evidence. A call takes a request by itself,
its label, or its ID, and a string where a cell fits is a cell ID. `skill()`
returns the workflow for agents.

`marimo_lens.files` reads the same requests on notebook files,
`marimo_lens.types` holds the shapes Lens returns, and
`marimo_lens.evaluation` compares the briefs Lens can render.

Examples:
    ```python
    import marimo_lens

    lens = marimo_lens.connect()
    print(lens.requests)
    print(lens.brief("S1"))
    ```
"""

from __future__ import annotations

from importlib import metadata
from typing import TYPE_CHECKING

from . import agent as agent
from . import files, types
from ._agent import add_lens_cell, connect, skill
from ._compose.deprecated import deprecated_name as _deprecated_name
from ._compose.kernel import Lens
from ._compose.mount import automatic_lens, mount, mounted
from ._core.errors import LensError
from ._core.request import Author, Mark, Request

__version__ = metadata.version("marimo-lens")

# Code-mode tracebacks name the error by its module, and agents match on
# `marimo_lens.LensError`.
LensError.__module__ = __name__

if not TYPE_CHECKING:
    __getattr__ = _deprecated_name

__all__ = [
    "Author",
    "Lens",
    "LensError",
    "Mark",
    "Request",
    "__version__",
    "add_lens_cell",
    "automatic_lens",
    "connect",
    "files",
    "mount",
    "mounted",
    "skill",
    "types",
]
