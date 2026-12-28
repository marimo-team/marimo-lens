"""Compare briefs for the same request under different policies.

Save one `cut()` as JSON and call `render_brief()` on it for each `Policy`.
The `[tool.marimo-lens.policy]` table sets the sections and character budget
for `lens.brief()` on a mounted Lens.

Examples:
    ```python
    from marimo_lens import evaluation

    cut = evaluation.cut(lens, "S1")
    short = evaluation.Policy(sections=("trace", "earlier"), budget=2_000)
    print(evaluation.render_brief(cut, short))
    ```
"""

from __future__ import annotations

from ._core.context.brief import render_brief
from ._core.context.policy import BriefSection, Policy
from ._core.request import Request
from ._core.types import Cut
from ._facade import LensReads

__all__ = ["BriefSection", "Cut", "Policy", "cut", "render_brief"]


def cut(lens: LensReads, request: Request | str | None = None) -> Cut | None:
    """Return the facts `lens.brief(request)` renders, or None when no request is open.

    Reading a cut leaves the request's work status unchanged. The cut includes
    the same evidence as the brief. Save it as JSON and pass it to
    `render_brief()` with the same policy to reproduce the brief.

    Args:
        lens: A live Lens, or the one `files.read()` returns.
        request: The request, its label, or its ID. None reads `lens.current`.

    Raises:
        LensError: `request_not_found`: the request is no longer open.
        LensError: `lens_closed`: the Lens is closed.
        TypeError: `request` is not a request, a string, or None.
    """

    with lens._lock:
        return lens._session.cut(lens._requested(request), reader=lens._reader)
