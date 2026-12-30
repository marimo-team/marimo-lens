"""Address what the browser points at, and validate the arguments of `reveal()`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import ValidationError

from ..._arguments import optional_text, validation_detail
from ..._core.bounds import (
    ATTENTION_DURATION_ADAPTER,
    MAX_ATTENTION_DURATION_MS,
    MAX_TRAIL_STEPS,
    OPTIONAL_ATTENTION_LABEL_ADAPTER,
    OPTIONAL_REVEAL_TEXT_ADAPTER,
)
from ..._core.request import Mark, Request, cell_id_of
from .protocol.messages import CellAttentionAddress


def attention_address(target: object) -> CellAttentionAddress | str:
    """The cell address of a cell, or the ID of the selection a request or mark names."""

    if isinstance(target, Request) and target.channel == "chat":
        raise ValueError(
            "A chat request points at no output. Pass one of request.cells."
        )
    if isinstance(target, (Mark, Request)):
        return target.id
    return CellAttentionAddress(kind="cell", cell_id=cell_id_of(target))


def work_address(request: Request) -> CellAttentionAddress | str | None:
    """Where work on a request shows: its selection, the first cell of a chat request, or nowhere."""

    if request.mark is not None:
        return request.id
    if not request.cells:
        return None
    return CellAttentionAddress(kind="cell", cell_id=request.cells[0])


def validated_duration_ms(value: object) -> int:
    try:
        return ATTENTION_DURATION_ADAPTER.validate_python(value)
    except ValidationError as error:
        error_type, _ = validation_detail(error)
        if error_type == "int_type":
            raise TypeError("duration_ms must be an integer.") from None
        raise ValueError(
            f"duration_ms must be between 1 and {MAX_ATTENTION_DURATION_MS} milliseconds."
        ) from None


def attention_label(value: object) -> str | None:
    try:
        return OPTIONAL_ATTENTION_LABEL_ADAPTER.validate_python(value)
    except ValidationError as error:
        error_type, message = validation_detail(error)
        if error_type in {"string_type", "none_required"}:
            raise TypeError("label must be a string or None.") from None
        raise ValueError(f"label {message}.") from None


def reveal_steps(
    target: object,
    *,
    label: str | None,
    message: str | None,
) -> list[tuple[CellAttentionAddress | str, str | None, str | None]]:
    """Normalize `Lens.reveal` arguments into addressed, labeled steps.

    A sequence holds steps, each a `RevealStep` or a bare request or cell.
    """

    if isinstance(target, Sequence) and not isinstance(target, (str, bytes)):
        if label is not None or message is not None:
            raise TypeError(
                "A list of reveal steps carries label and message in each step. "
                "Drop the label and message arguments."
            )
        steps = [
            step if isinstance(step, Mapping) else {"target": step} for step in target
        ]
    else:
        steps = [{"target": target, "label": label, "message": message}]
    if not 1 <= len(steps) <= MAX_TRAIL_STEPS:
        raise ValueError(f"reveal requires 1–{MAX_TRAIL_STEPS} steps.")
    normalized = []
    for step in steps:
        if "target" not in step:
            raise TypeError("Each reveal step must contain a target.")
        if set(step) - {"target", "label", "message"}:
            raise TypeError("Reveal steps accept only target, label, and message.")
        normalized.append(
            (
                attention_address(step["target"]),
                attention_label(step.get("label")),
                optional_text(
                    step.get("message"),
                    name="message",
                    adapter=OPTIONAL_REVEAL_TEXT_ADAPTER,
                ),
            )
        )
    return normalized
