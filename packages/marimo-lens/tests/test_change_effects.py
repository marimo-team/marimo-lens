"""Whether a present change may modify another cell's object in place."""

from __future__ import annotations

import pytest
from marimo_lens._compose.headless import headless

SHARED = "df, fig, ax, axes, items, cfg, con = load()"


def _effect(added: str) -> tuple[str | None, str | None]:
    lens = headless(
        [("i", "import random\nimport marimo as mo"), ("s", SHARED), ("c", "k = 0")]
    )
    request = lens.select("c", "Change it")
    lens.notebook.edit("c", f"k = 0\n{added}")
    lens.resolve(request, summary="Done.")
    [change] = lens.history()[0]["changes"]
    assert change["status"] == "present"
    return change["effect"], change["reason"]


@pytest.mark.parametrize(
    ("added", "name"),
    [
        pytest.param("df['c'] = 1", "df", id="item"),
        pytest.param("cfg.size.width = 1", "cfg", id="attribute"),
        pytest.param("random.seed_used = 1", "random", id="library-setting"),
        pytest.param("items += [1]", "items", id="augmented"),
        pytest.param("x = df\nx['c'] = 1", "df", id="alias"),
        pytest.param("x = cfg.size\nx.width = 1", "cfg", id="alias-of-an-attribute"),
        pytest.param("for r in items:\n    r['k'] = 1", "items", id="loop-variable"),
        pytest.param(
            "for i, r in enumerate(items):\n    r.k = 1", "items", id="enumerated"
        ),
        pytest.param(
            "for a in axes.ravel():\n    a.grid()", "axes", id="loop-over-a-view"
        ),
        pytest.param("ax.plot(k)\nk", "ax", id="dropped-result"),
        pytest.param("con.execute('DROP TABLE t')\nk", "con", id="dropped-query"),
        pytest.param("normalize(df)\nk", "df", id="passed-to-a-notebook-function"),
        pytest.param("random.shuffle(items)", "items", id="passed-to-a-library"),
        pytest.param("setattr(cfg, 'k', 1)", "cfg", id="setattr"),
        pytest.param("with lock:\n    items.append(1)", "items", id="in-a-block"),
        pytest.param("_ = items.append(1)", "items", id="assigned-to-nothing"),
        pytest.param(
            "[items.append(i) for i in range(3)]", "items", id="in-a-comprehension"
        ),
        pytest.param(
            "def f():\n    items.append(1)\nf()", "items", id="in-a-called-function"
        ),
        pytest.param("fig.update_layout(title='A')", "fig", id="shown-update"),
        pytest.param("ax.set_title('A')", "ax", id="shown-setter"),
        pytest.param("items.append(1)", "items", id="shown-append"),
        pytest.param("cfg.update(k=1)", "cfg", id="shown-verb"),
        pytest.param("fig.add_trace(k).update_layout(title='A')", "fig", id="chain"),
    ],
)
def test_a_change_that_may_modify_a_shared_object_has_an_unknown_effect(
    added: str, name: str
) -> None:
    effect, reason = _effect(added)

    assert effect == "unknown"
    assert reason is not None
    assert f"`{name}`" in reason


@pytest.mark.parametrize(
    "added",
    [
        pytest.param("mo.md('Total')\nk", id="library-call"),
        pytest.param("mo.stop(df is None)\nk", id="library-call-on-a-shared-object"),
        pytest.param("random.sample(items, 2)\nk", id="library-function"),
        pytest.param("mo.output.append(df)\nk", id="library-output"),
        pytest.param("print(df)\nk", id="print"),
        pytest.param("df", id="shown-name"),
        pytest.param("df.describe()", id="shown-result"),
        pytest.param("chart(df)", id="shown-chart"),
        pytest.param("x = df.dropna()\nx['c'] = 1", id="copy"),
        pytest.param("x = df[df.a > 0]\nx['c'] = 1", id="filtered"),
        pytest.param("x = df\nx = x.copy()\nx['c'] = 1", id="alias-then-copy"),
        pytest.param("def f():\n    items.append(1)", id="function-never-called"),
        pytest.param("def f(items):\n    items.append(1)\nf([])", id="own-parameter"),
        pytest.param("own = []\nown.append(1)\nk", id="own-object"),
        pytest.param("for r in [1, 2]:\n    print(r)", id="own-loop"),
    ],
)
def test_a_change_that_modifies_nothing_shared_reaches_its_cell(added: str) -> None:
    assert _effect(added) == ("reaches", None)
