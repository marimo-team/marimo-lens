"""Choose what the brief shows, and how long each read may be."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias, cast, get_args

BriefSection: TypeAlias = Literal[
    "part",
    "comments",
    "trace",
    "dataflow",
    "marks",
    "checks",
    "who_wrote",
    "earlier",
    "rule",
    "others",
]

SECTIONS: tuple[BriefSection, ...] = get_args(BriefSection)

BRIEF_CHARACTERS = 4_000
DATAFLOW_CHARACTERS = 16_000
TEXT_CHARACTERS = 64_000


@dataclass(frozen=True, slots=True, kw_only=True)
class Policy:
    """What the brief shows, in which order, and how long it may be.

    The brief reserves space for the note and the calls that fetch more,
    then gives priority to the trace and earlier requests with their rule.
    If the note and calls alone exceed the budget, the brief ends at the limit.

    Examples:
        ```python
        short = evaluation.Policy(sections=("trace", "earlier"), budget=2_000)
        print(evaluation.render_brief(cut, short))
        ```

    Args:
        sections: The sections to show, from `part`, `comments`, `trace`,
            `dataflow`, `marks`, `checks`, `who_wrote`, `earlier`, `rule`, and
            `others`. `rule` joins the earlier requests when it follows them,
            and the two fit or stay out together.
        budget: Characters in the whole brief, 4,000 by default. The earlier
            request rows may use half of them.

    Raises:
        ValueError: A section is unknown or repeated, or the budget is not positive.
    """

    sections: tuple[BriefSection, ...] = SECTIONS
    budget: int = BRIEF_CHARACTERS

    def __post_init__(self) -> None:
        unknown = [name for name in self.sections if name not in SECTIONS]
        if unknown:
            raise ValueError(
                f"Unknown brief sections {unknown!r}. Choose from {list(SECTIONS)!r}."
            )
        if len(set(self.sections)) != len(self.sections):
            raise ValueError("Each brief section can appear once.")
        if type(self.budget) is not int or self.budget < 1:
            raise ValueError("Policy.budget must be a positive integer.")


def policy_from_fields(value: object) -> Policy:
    """Return the `Policy` that a `[tool.marimo-lens] policy` table describes.

    Raises:
        TypeError: `value` is not a table, names a field `Policy` does not
            have, or holds `sections` as anything but an array.
        ValueError: A field's value is invalid.
    """

    if not isinstance(value, Mapping):
        raise TypeError("A policy is a table of Policy fields.")
    given = dict(cast(Mapping[str, Any], value))
    unknown = sorted(str(name) for name in given if name not in ("sections", "budget"))
    if unknown:
        raise TypeError(
            f"Policy has no field {unknown[0]!r}. Choose from ['budget', 'sections']."
        )
    if "sections" in given:
        if not isinstance(given["sections"], list):
            raise TypeError("Policy sections is an array of section names.")
        given["sections"] = tuple(given["sections"])
    return Policy(**given)
