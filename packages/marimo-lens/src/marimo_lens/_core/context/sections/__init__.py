"""The brief's sections, one module each, named in `SECTIONS`.

Each module renders its section from the public `Cut` through a `View`
and returns an empty string to leave it out. A new section is one module, its
name in `BriefSection`, and its entry here.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..policy import BriefSection
from . import (
    checks,
    comments,
    dataflow,
    earlier,
    marks,
    others,
    part,
    rule,
    trace,
    who_wrote,
)
from .view import Section, View

SECTIONS: Mapping[BriefSection, Section] = {
    "part": part.SECTION,
    "comments": comments.SECTION,
    "trace": trace.SECTION,
    "dataflow": dataflow.SECTION,
    "marks": marks.SECTION,
    "checks": checks.SECTION,
    "who_wrote": who_wrote.SECTION,
    "earlier": earlier.SECTION,
    "rule": rule.SECTION,
    "others": others.SECTION,
}

__all__ = ["SECTIONS", "Section", "View"]
