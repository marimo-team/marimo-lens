"""The comments on the request's mark, oldest first."""

from __future__ import annotations

from ..calls import lens_request
from .view import EARLIER_NOTE, ROWS, Section, View, quote


def render(view: View) -> str:
    comments = view.request["comments"]
    if not comments:
        return ""
    lines = ["Comments on its mark, oldest first:"]
    lines.extend(
        f"- {comment['author']}: {quote(comment['text'], EARLIER_NOTE)}"
        for comment in comments[-ROWS:]
    )
    if len(comments) > ROWS:
        lines.insert(
            1,
            f"- {len(comments) - ROWS} earlier in "
            f"{lens_request(view.title)}.mark.comments",
        )
    return "\n".join(lines)


SECTION = Section(title="comments", render=render)
