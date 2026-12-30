"""Every code a LensError carries is in the errors reference, and the reference names no other."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, get_args, get_origin

from marimo_lens._core.errors import LensErrorCode

REFERENCE = Path(__file__).resolve().parents[3] / "docs" / "reference" / "errors.md"
CODE_SECTIONS = ("## Error codes", "## Browser errors")


def _codes(alias: object) -> set[str]:
    if get_origin(alias) is Literal:
        return {str(value) for value in get_args(alias)}
    return {code for member in get_args(alias) for code in _codes(member)}


def _documented() -> set[str]:
    text = REFERENCE.read_text(encoding="utf-8")
    found: set[str] = set()
    for heading in CODE_SECTIONS:
        section = text.split(heading, 1)[1].split("\n## ", 1)[0]
        found.update(re.findall(r"^\| `([a-z_]+)`", section, flags=re.MULTILINE))
    return found


def test_the_errors_reference_lists_every_lens_error_code() -> None:
    assert _codes(LensErrorCode) - _documented() == set()


def test_the_errors_reference_names_no_unknown_code() -> None:
    assert _documented() - _codes(LensErrorCode) == set()
