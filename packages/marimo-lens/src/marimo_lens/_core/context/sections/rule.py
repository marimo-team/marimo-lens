"""The rule for acting on earlier changes, after the earlier requests it judges."""

from __future__ import annotations

from ...record.rule import RULE
from .view import Section, View


def render(view: View) -> str:
    cut = view.cut
    if not cut["earlier"] or cut["coverage"] == "unreadable":
        return ""
    return RULE


SECTION = Section(title="the rule for acting", render=render, follows="earlier")
