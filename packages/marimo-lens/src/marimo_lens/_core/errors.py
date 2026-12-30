"""Errors that Lens operations raise, and the refusals of its state transitions."""

from __future__ import annotations

from typing import Literal, TypeAlias

RejectionCode: TypeAlias = Literal[
    "agents_unavailable",
    "comment_limit_reached",
    "image_dimensions_exceeded",
    "image_metadata_mismatch",
    "image_not_found",
    "image_store_full",
    "image_too_large",
    "invalid_image",
    "invalid_png",
    "mark_context_limit",
    "mark_exists",
    "mark_is_request",
    "mark_limit_reached",
    "mark_not_found",
    "mark_not_request",
    "request_not_found",
    "resolution_not_found",
    "revision_conflict",
    "selection_already_open",
    "selection_capture_changed",
    "selection_context_limit",
    "selection_identity_changed",
    "selection_label_conflict",
    "selection_limit_reached",
    "selection_not_found",
    "selection_read_only",
]
"""Why a state transition refused a change. A Lens call raises it as a `LensError`."""

LensErrorCode: TypeAlias = (
    Literal[
        "browser_unavailable",
        "capture_busy",
        "capture_failed",
        "capture_pending",
        "capture_timeout",
        "cell_not_found",
        "lens_cell_exists",
        "lens_closed",
        "lens_unavailable",
        "mark_unavailable",
        "output_unavailable",
        "record_full",
        "request_limit_reached",
        "runtime_unavailable",
        "settings_invalid",
        "unasked_reversal",
        "undoes_mismatch",
        "view_ambiguous",
        "view_unavailable",
    ]
    | RejectionCode
)
"""Every code a `LensError` carries. `docs/reference/errors.md` lists each one."""


class LensError(RuntimeError):
    """Report a Lens operation that could not be applied.

    Its message starts with the code, says what happened, and names the call
    that helps.

    Examples:
        ```python
        try:
            lens.brief("S9")
        except marimo_lens.LensError as error:
            print(error.code)
        ```

    Attributes:
        code (str): The stable code of the failure, such as
            `request_not_found`.
        revision (int | None): The selection revision when the call failed, or
            None when no Lens holds one.
    """

    def __init__(
        self,
        code: LensErrorCode,
        message: str,
        *,
        revision: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code: LensErrorCode = code
        self.revision = revision

    def __str__(self) -> str:
        # Code-mode transports report uncaught errors as traceback text, so
        # the recovery code must appear there, not only as an attribute.
        return f"{self.code}: {super().__str__()}"


def revision_conflict(expected: int, current: int) -> LensError:
    """Return the error for a guarded call that named an outdated revision."""

    return LensError(
        "revision_conflict",
        f"Expected Lens revision {expected}, but the current revision is {current}. "
        "Each resolve and each selection change advances it, so read "
        "lens.requests again and retry with the fresh request.",
        revision=current,
    )


def lens_closed(revision: int) -> LensError:
    """Return the error for a call on a Lens that closed."""

    return LensError(
        "lens_closed",
        "This Lens is closed. Get the notebook's Lens with marimo_lens.connect().",
        revision=revision,
    )


def runtime_unavailable(revision: int) -> LensError:
    """Return the error for a call that needs a notebook Lens cannot read."""

    return LensError(
        "runtime_unavailable",
        "Lens cannot read the notebook's cells from marimo. Call again once the "
        "kernel runs.",
        revision=revision,
    )


class Rejection(ValueError):
    """A refused change, with a stable code that callers branch on."""

    def __init__(self, code: RejectionCode, message: str) -> None:
        super().__init__(message)
        self.code: RejectionCode = code
