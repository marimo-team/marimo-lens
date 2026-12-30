from typing import Literal

from hypothesis import given
from hypothesis import strategies as st
from marimo_lens._compose.headless import headless
from marimo_lens._core.identity import git_person, named_person
from marimo_lens._core.record.lines import RecordActor
from marimo_lens._core.record.rule import Asking, verdict
from marimo_lens.types import RecordedActor, RecordedChange, RecordedStanding

from tests.support.factories import requested

ANA = named_person("Ana")
# Ana by her git email: the same name from another source, which the rule
# cannot tell is Ana.
ANA_BY_GIT = git_person("ana@example.com", "Ana")
PEOPLE = [ANA, ANA_BY_GIT, named_person("Ben"), None]


def recorded(actor: RecordActor) -> RecordedActor:
    return RecordedActor(
        kind="person", source=actor.source, id=actor.id, name=actor.name
    )


@given(
    earlier=st.sampled_from(PEOPLE),
    requester=st.sampled_from(PEOPLE),
    standing=st.sampled_from(["confirmed", "withdrawn", None]),
)
def test_verdict_agrees_with_the_rule_for_each_status(
    earlier: RecordActor | None,
    requester: RecordActor | None,
    standing: Literal["confirmed", "withdrawn"] | None,
) -> None:
    lens = headless([("a", "x = 0")])
    ask = lens.select("a", "Count the rows")
    lens.notebook.edit("a", "x = 1")
    lens.resolve(ask, summary="Done.")
    [row] = requested(lens.history())
    row["author"] = recorded(earlier) if earlier is not None else None
    row["standing"] = (
        None
        if standing is None
        else RecordedStanding(
            value=standing,
            author=recorded(ANA),
            setAt=row["resolvedAt"],
            quote=None,
        )
    )
    asking = Asking("open", "Count", requester)
    protected = earlier is not None and (
        requester is None or earlier.key != requester.key
    )
    present = (
        "free"
        if standing == "withdrawn"
        else "ask"
        if protected
        else "own"
        if earlier is not None
        else "keep"
    )
    change: RecordedChange = row["changes"][0]
    change["status"] = "present"
    assert verdict(row, change, asking) == present
    change["status"] = "unknown"
    assert verdict(row, change, asking) == "unknown"
    for lost in ("removed", "rewritten"):
        change["status"] = lost
        for cause, expected in (
            (None, "restore"),
            ("unrecorded", "restore"),
            ("edit-1", "restore"),
            ("request-1", "leave"),
        ):
            change["changedBy"] = cause
            assert verdict(row, change, asking) == expected
