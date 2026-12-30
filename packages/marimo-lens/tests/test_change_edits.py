"""What a later edit of a cell makes of a recorded change, through the public reads.

Each case is one cell: its code before the request, after it, and now.
"""

from __future__ import annotations

import warnings
from typing import Literal

import pytest
from marimo_lens._compose.headless import headless
from marimo_lens.types import RecordedChange

DOCUMENTED = 'def f():\n    """Do it.{}\n    more"""\n    return 1'


def _query(text: str) -> str:
    return f'd = mo.sql(f"""{text}""")'


def _change(before: str, after: str, now: str) -> RecordedChange:
    lens = headless([("c", before), ("p", "table(1)")])
    request = lens.select("c", "Change it")
    lens.notebook.edit("c", after)
    lens.resolve(request, summary="Done.")
    lens.notebook.edit("c", now)
    row = next(row for row in lens.history() if row["id"] == request.id)
    [change] = row["changes"]
    return change


@pytest.mark.parametrize(
    ("before", "after", "now"),
    [
        pytest.param(
            "k = 0",
            "k = 0\na = {'x':1,'y':(2)}",
            'k = 0\na = {\n  "x": 1,\n  "y": 2,\n}',
            id="quotes-and-layout",
        ),
        pytest.param("k = 0", "k = 0\na = 1000", "k = 0\na = 1_000", id="digits"),
        pytest.param("k = 0", "k = 0\na = 'ab'", "k = 0\na = ('a' 'b')", id="joined"),
        pytest.param("k = 0", "k = 0\nb = u'x'", 'k = 0\nb = "x"', id="u-prefix"),
        pytest.param("k = 0", "k = 0\nb = f'x'", 'k = 0\nb = "x"', id="f-prefix"),
        pytest.param(
            "k = 0", DOCUMENTED.format("   "), DOCUMENTED.format(""), id="docstring"
        ),
        pytest.param(
            "y = 0",
            "y = [f(x) for x in xs]",
            "y = [f(row) for row in xs]",
            id="comprehension-variable",
        ),
        pytest.param(
            "y = 0",
            "y = sorted(xs, key=lambda x: x.size)",
            "y = sorted(xs, key=lambda row: row.size)",
            id="lambda-parameter",
        ),
        pytest.param(
            _query("SELECT * FROM t"),
            _query("SELECT f(a, b) FROM {t} WHERE k = 'a  b' -- net\nLIMIT 5"),
            _query(
                "\n    SELECT f(\n        a, b\n    )\n    FROM {t}\n"
                "    WHERE k = 'a  b'   -- net\n    LIMIT 5\n"
            ),
            id="query-layout",
        ),
        pytest.param(
            "def f(x):\n    return x",
            "def f(x):\n    x = x.dropna()\n    return x",
            "def f(x, y=0):\n    x = x.dropna()\n    return x",
            id="another-parameter-of-the-function-around-it",
        ),
        pytest.param(
            "a = 1", "a = 1\nb = a + 1", "a = 1\nb = a + 1\nc = 3", id="code-beside-it"
        ),
    ],
)
def test_an_edit_that_cannot_change_what_the_code_does_keeps_a_change_present(
    before: str, after: str, now: str
) -> None:
    assert _change(before, after, now)["status"] == "present"


ADDED = "x = df[df.a > 5]"


@pytest.mark.parametrize(
    ("before", "after", "now", "was", "reads"),
    [
        pytest.param("x = df", ADDED, "x = df[df.a > 50]", *2 * [None], id="threshold"),
        pytest.param("x = df", ADDED, "x = df[5 < df.a]", *2 * [None], id="mirrored"),
        pytest.param(
            "x = df", ADDED, "x = df[not df.a <= 5]", *2 * [None], id="turned-twice"
        ),
        pytest.param(
            "x = df", ADDED, "x = df[(df.a > 5) & ~df.b]", *2 * [None], id="one-more"
        ),
        pytest.param(
            "x = df",
            ADDED,
            "m = df.a > 5\nx = df[m]",
            None,
            "x = df[m]",
            id="split-out",
        ),
        pytest.param(
            "x = raw", "x = raw * rate", "x = raw * rate * 0", *2 * [None], id="zeroed"
        ),
        pytest.param(
            "x = gross",
            "x = gross - refunds",
            "x = gross if True else refunds",
            *2 * [None],
            id="dead-branch",
        ),
        pytest.param(
            "k = 0",
            "k = 0\ntax = p * 0.2",
            "k = 0\nvat = p * 0.2",
            "tax = p * 0.2",
            "vat = p * 0.2",
            id="renamed",
        ),
        pytest.param(
            "k = 0",
            "k = 0\nf = lambda x: x",
            "k = 0\nf = lambda y: y",
            "f = lambda x: x",
            "f = lambda y: y",
            id="parameter-of-a-named-lambda",
        ),
        pytest.param(
            "k = 0",
            "k = 0\nshow(x, 2)",
            "k = 0\nshow(x, 3)",
            "show(x, 2)",
            "show(x, 3)",
            id="call",
        ),
        pytest.param(
            _query("SELECT * FROM t LIMIT 5"),
            _query("SELECT * FROM t WHERE a > 5 LIMIT 5"),
            _query("SELECT * FROM t WHERE a > 5 LIMIT 9"),
            "d = mo.sql(f'SELECT * FROM t WHERE a > 5 LIMIT 5')",
            "d = mo.sql(f'SELECT * FROM t WHERE a > 5 LIMIT 9')",
            id="query",
        ),
        pytest.param(
            _query("SELECT 1"),
            _query("SELECT 'a  b'"),
            _query("SELECT 'a b'"),
            *2 * [None],
            id="space-in-a-query-s-text",
        ),
        pytest.param(
            _query("SELECT 1"),
            _query("SELECT 1 -- one\\n + 2"),
            _query("SELECT 1 -- one + 2"),
            *2 * [None],
            id="end-of-a-query-s-comment",
        ),
    ],
)
def test_a_statement_edited_in_place_is_unknown_with_the_code_now(
    before: str, after: str, now: str, was: str | None, reads: str | None
) -> None:
    change = _change(before, after, now)

    assert change["status"] == "unknown"
    assert change["effect"] is None
    [edited] = [each for each in change["statements"] if each["now"] == "edited"]
    assert (was or edited["code"]) == edited["code"]
    assert (reads or edited["editedTo"]) == edited["editedTo"] is not None
    assert change["reason"] == (f"`{edited['code']}` now reads `{edited['editedTo']}`.")


@pytest.mark.parametrize(
    ("before", "after", "now"),
    [
        pytest.param("x = df", ADDED, "x = df[df.a <= 5]", id="inverse-test"),
        pytest.param("x = df", ADDED, "x = df[~(df.a > 5)]", id="negated"),
        pytest.param("x = df", "x = df[~df.a]", "x = df[df.a]", id="negation-dropped"),
        pytest.param("x = df", ADDED, "x = df[(df.a > 5) | True]", id="widened"),
        pytest.param("k = a", "k = a and b", "k = a or b", id="or"),
        pytest.param("n = g", "n = g - r", "n = g + r", id="other-arithmetic"),
        pytest.param("t = 0", "t = 0\nt += fee", "t = 0\nt -= fee", id="other-sign"),
        pytest.param("n = 10", "n = 20", "n = 30", id="constant"),
        pytest.param("k = 0", "k = 0\nprint(a)", "k = 0\nsave(b)", id="other-call"),
        pytest.param(
            "m = 1\nx = df", f"m = 1\n{ADDED}", "m = 2\nx = df.head()", id="replaced"
        ),
    ],
)
def test_an_edit_that_turns_or_replaces_what_a_change_added_rewrites_it(
    before: str, after: str, now: str
) -> None:
    change = _change(before, after, now)

    assert (change["status"], change["reason"]) == ("rewritten", None)
    assert "missing" in [each["now"] for each in change["statements"]]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            "def f():\n    return 1", "@cache\ndef f():\n    return 1", id="decorator"
        ),
        pytest.param("import pandas as pd", "import polars as pd", id="import"),
        pytest.param("t = 0\nt += 1", "t = 0\nt += 2", id="augmented"),
        pytest.param("a = f()\nb = g()", "b = g()\na = f()", id="order"),
        pytest.param("x = 1", "# units: EUR\nx = 1", id="comment"),
        pytest.param('mo.md("# Title")', 'mo.md("## Title")', id="heading"),
    ],
)
def test_code_restored_to_what_it_was_removes_the_change(
    before: str, after: str
) -> None:
    assert _change(before, after, after)["status"] == "present"
    assert _change(before, after, before)["status"] == "removed"


@pytest.mark.parametrize(
    ("before", "after", "now", "status"),
    [
        pytest.param(
            "a = f()\nb = g()\nc = 1",
            "b = g()\na = f()\nc = 1",
            "b = g()\na = f()\nc = 2",
            "present",
            id="the-new-order-stands",
        ),
        pytest.param(
            "a = f()\nb = g()\nc = 1",
            "b = g()\na = f()\nc = 1",
            "a = f()\nb = g()\nc = 2",
            "removed",
            id="the-old-order-is-back",
        ),
        pytest.param(
            "a = f()\nb = g()\nc = 1",
            "b = g()\na = f()\nc = 1",
            "c = 1\nb = g()\na = f()",
            "unknown",
            id="another-order",
        ),
        pytest.param(
            "a = f()\nb = g()",
            "b = g()\na = f()",
            "b = g()",
            "unknown",
            id="half-of-it",
        ),
        pytest.param(
            "x = 1",
            "# units: EUR\nx = 1",
            "x = 2 #units: EUR",
            "present",
            id="comment-stands",
        ),
        pytest.param(
            "x = 1", "# units: EUR\nx = 1", "x = 2", "removed", id="comment-gone"
        ),
        pytest.param(
            "x = 1",
            "# units: EUR\nx = 1",
            "# units: USD\nx = 1",
            "unknown",
            id="comment-edited",
        ),
        pytest.param(
            "# old\nx = 1", "x = 1", "# old\nx = 2", "removed", id="comment-back"
        ),
        pytest.param(
            "a = 1",
            "a = 1\na = a * 2\na = a + 1",
            "a = 1\na = a + 1\na = a * 2",
            "unknown",
            id="added-statements-swapped",
        ),
        pytest.param(
            "a = 1",
            "a = 1\nb = 2\nc = 3",
            "c = 3\nb = 2\na = 1",
            "present",
            id="unrelated-statements-swapped",
        ),
        pytest.param(
            "x = df",
            ADDED,
            f"{ADDED}\nx = df",
            "unknown",
            id="undone-by-the-next-statement",
        ),
    ],
)
def test_a_change_of_order_or_comments_is_judged_by_that_order_or_text(
    before: str, after: str, now: str, status: str
) -> None:
    change = _change(before, after, now)

    assert change["status"] == status
    assert (change["reason"] is None) == (status != "unknown")


@pytest.mark.parametrize(
    ("after", "now", "status"),
    [
        pytest.param("a = 1\nb = 2", "a = 1\nb = 2\nc = (", "unknown", id="broken-now"),
        pytest.param("a = (", "a = (\nb = [", "present", id="broken-then-and-now"),
        pytest.param("a = (\nb = 1", "a = (\nb = 2", "unknown", id="broken-and-edited"),
        pytest.param("a = (", "a = (1)", "unknown", id="fixed-another-way"),
        pytest.param("a = (", "a = 0", "removed", id="fixed-by-the-code-before"),
    ],
)
def test_a_broken_cell_is_unknown_unless_the_change_s_lines_stand(
    after: str, now: str, status: str
) -> None:
    change = _change("a = 0", after, now)

    assert change["status"] == status
    assert (change["reason"] is None) == (status != "unknown")


INTRO = "Intro."
CLAIM = "North beats South in sales by 5 percent."


@pytest.mark.parametrize(
    ("after", "now"),
    [
        pytest.param(CLAIM, CLAIM.replace("5", "7"), id="number"),
        pytest.param(CLAIM, CLAIM.replace("beats", "never beats"), id="negation"),
        pytest.param(
            CLAIM, "South beats North in sales by 5 percent.", id="word-order"
        ),
        pytest.param(
            "Revenue increased in the north region.",
            "Revenue decreased in the north region.",
            id="antonym",
        ),
        pytest.param("Growth was -5 percent.", "Growth was 5 percent.", id="sign"),
        pytest.param(
            "See [docs](https://a.b/x) for more on this.",
            "See [docs](https://c.d/x) for more on this.",
            id="link",
        ),
        pytest.param(
            "Refunds are left out of totals here.",
            "Refunds are left out of all sums.",
            id="six-of-nine-words",
        ),
    ],
)
def test_an_edited_sentence_is_unknown_with_both_sentences(
    after: str, now: str
) -> None:
    change = _change(
        f'mo.md("{INTRO}")', f'mo.md("{INTRO} {after}")', f'mo.md("{INTRO} {now}")'
    )

    assert change["status"] == "unknown"
    assert change["reason"] == f'"{after}" now reads "{now}".'
    assert change["statements"][0]["now"] == "edited"
    assert change["statements"][0]["editedTo"] == f"mo.md('{INTRO} {now}')"


@pytest.mark.parametrize(
    ("now", "status"),
    [
        pytest.param(f"{CLAIM}\\n\\n{INTRO}", "present", id="moved-and-rewrapped"),
        pytest.param(
            f"{INTRO} {CLAIM} West is new.", "present", id="one-more-sentence"
        ),
        pytest.param(f"Welcome. {CLAIM}", "present", id="another-sentence-edited"),
        pytest.param(INTRO, "removed", id="gone"),
        pytest.param("", "removed", id="empty"),
        pytest.param(
            f"{INTRO} Shipping counts toward every region.", "rewritten", id="replaced"
        ),
        pytest.param(
            f"{INTRO} North beats South in 2024.",
            "rewritten",
            id="four-of-nine-words",
        ),
    ],
)
def test_a_sentence_a_change_wrote_stands_or_is_gone(now: str, status: str) -> None:
    change = _change(
        f'mo.md("{INTRO}")', f'mo.md("{INTRO} {CLAIM}")', f'mo.md("{now}")'
    )

    assert (change["status"], change["reason"]) == (status, None)


def test_the_sentence_a_change_replaced_removes_it_when_it_is_back() -> None:
    before, after = "Totals include refunds.", "Totals exclude refunds."
    now = f"Welcome to sales. {before}"

    assert _change(*(f'mo.md("{text}")' for text in (before, after, now)))[
        "status"
    ] == ("removed")
    both = _change(
        *(f'mo.md("{text}")' for text in (before, after, f"{after} {before}"))
    )
    assert both["status"] == "unknown"
    assert both["reason"] is not None
    assert f'"{before}" again' in both["reason"]


@pytest.mark.parametrize("action", ["always", "error"])
def test_reading_a_cell_repeats_no_syntax_warning_of_its_code(
    action: Literal["always", "error"],
) -> None:
    with warnings.catch_warnings(record=True) as shown:
        warnings.simplefilter(action)
        change = _change("x = 1", 'x = "\\d+"', 'x = "\\d+"\ny = 1 is x')
        lens = headless([("c", 'x = "\\d+"')])
        lens.brief(lens.select("c", "Explain it"))

    assert [str(each.message) for each in shown] == []
    assert change["status"] == "present"
