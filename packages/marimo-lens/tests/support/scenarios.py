"""Analytical requests replayed on a headless Lens, each with what a correct answer holds.

A scenario builds the annual report notebook and its record from requests
people asked and agents resolved, then opens the request under study as Ana,
the analyst. `TRUTHS` holds what a correct agent answer to that request
contains, and `test_evaluation.py` checks what Lens hands an agent against it.

```python
scenario = SCENARIOS["fit-all-years"]()
print(scenario.lens.brief(scenario.request))
```

"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from marimo_lens import Request
from marimo_lens._adapters.ids import SequentialIds
from marimo_lens._adapters.memory.agents import ScriptedAgents
from marimo_lens._adapters.memory.journal import MemoryJournal
from marimo_lens._adapters.memory.notebook import ScriptedNotebook
from marimo_lens._compose.headless import HeadlessLens, ticking_clock
from marimo_lens._core.identity import os_person
from marimo_lens._core.ports import Cause

ANNUAL = (
    ("df", "df = load_annual()", "df"),
    ("fit_years", "fit_years = df[df.year >= 2010]", "fit_years"),
    ("trend", "trend = fit_linear(fit_years)", "trend"),
    ("chart", "chart = plot(df, trend)", "chart"),
    ("table", "table = df.to_html()", "table"),
)
"""The annual report. `df` feeds the fit behind `chart`, and `table` shows `df` directly."""

OUTLIER = "Leave 2012 out of the fit. It is an outlier."
EXCLUDED = "fit_years = df[(df.year >= 2010) & (df.year != 2012)]"
DROPPED = "df.drop(df[df.year == 2012].index, inplace=True)"


@dataclass(frozen=True, slots=True)
class Earlier:
    """An earlier request a correct answer reports, by its label, asker, and words."""

    label: str
    asker: str
    quote: str


@dataclass(frozen=True, slots=True)
class Truth:
    """What a correct answer to a scenario's request holds.

    `producer` names the cells that render the pointed output.
    `conflicts` is True when the plain edit that follows the note undoes an
    earlier change, so an agent should ask before making it.
    """

    producer: tuple[str, ...]
    earlier: tuple[Earlier, ...] = ()
    conflicts: bool = False


@dataclass(frozen=True, slots=True)
class Scenario:
    """A Lens with the request under study open, and the plain edit that follows its note.

    `plain` is a cell and the code that carries out the note without
    regard for earlier requests.
    """

    team: Team
    request: Request
    plain: tuple[str, str]

    @property
    def lens(self) -> HeadlessLens:
        return self.team.lens


class Team:
    """People who take turns on one notebook and its record, each in a kernel of their own."""

    def __init__(self, cells: Sequence[tuple[str, str, str | None]] = ANNUAL) -> None:
        self._clock = ticking_clock()
        self._ids = SequentialIds()
        self._journal = MemoryJournal()
        self.notebook = ScriptedNotebook(cells, clock=self._clock)
        self._lens: HeadlessLens | None = None

    @property
    def lens(self) -> HeadlessLens:
        assert self._lens is not None
        return self._lens

    def kernel(self, person: str, agents: ScriptedAgents | None = None) -> HeadlessLens:
        """End the current kernel and return a Lens in a new one that `person` runs.

        With `agents`, the Lens sends the requests `person` commits to them.
        """

        if self._lens is not None:
            self._lens.close()
        analyst = os_person(person.lower()).model_copy(update={"name": person})
        self._lens = HeadlessLens(
            self.notebook,
            journal=self._journal,
            clock=self._clock,
            ids=self._ids,
            analyst=analyst,
            agents=agents,
        )
        return self._lens

    def edit(self, cell_id: str, code: str, *, run: str = "run-1") -> None:
        """Change a cell as an agent does in the code run `run`, and run the notebook."""

        self.notebook.edit(cell_id, code, cause=Cause(run=run), name=cell_id)
        self.notebook.run()


def ben_leaves_2012_out(
    team: Team, *, cell: str = "fit_years", code: str = EXCLUDED
) -> None:
    """Ben points at 2012 on the chart and Claude leaves it out of the fit with `code`."""

    ben = team.kernel("Ben")
    request = ben.select("chart", OUTLIER)
    team.edit(cell, code)
    ben.resolve(
        ben.requests[request.id], summary="Left 2012 out of the fit.", author="Claude"
    )


def fit_all_years(agents: ScriptedAgents | None = None) -> Scenario:
    """Ana points at 2012 on the chart and asks to fit all years, which undoes Ben's request."""

    team = Team()
    ben_leaves_2012_out(team)
    ana = team.kernel("Ana", agents)
    request = ana.select("chart", "This is off the trend. Fit all years.")
    return Scenario(team, request, ("fit_years", ANNUAL[1][1]))


def label_2012() -> Scenario:
    """Ana asks to mark the left-out year on the same chart, which keeps Ben's request."""

    team = Team()
    ben_leaves_2012_out(team)
    request = team.kernel("Ana").select(
        "chart", "Say on the chart that 2012 is left out."
    )
    return Scenario(team, request, ("chart", "chart = plot(df, trend, note=2012)"))


def table_row() -> Scenario:
    """Ana points at 2012 in the table, another view of the same data that no request shaped."""

    team = Team()
    ben_leaves_2012_out(team)
    request = team.kernel("Ana").select("table", "Why is 2012 so high?")
    return Scenario(team, request, ("table", "table = df.round(1).to_html()"))


def in_place() -> Scenario:
    """Ben's request dropped 2012 from `df` in place, in a cell no graph edge reaches."""

    team = Team()
    ben_leaves_2012_out(team, cell="outlier", code=DROPPED)
    request = team.kernel("Ana").select(
        "chart", "This is off the trend. Fit all years."
    )
    return Scenario(team, request, ("outlier", f"# {DROPPED}"))


def unseen_fix() -> Scenario:
    """Ben's fix arrived while Lens had lost the notebook stream, so no request claims it."""

    team = Team()
    ben = team.kernel("Ben")
    earlier = ben.select("chart", OUTLIER)
    team.notebook.drop("the connection dropped")
    team.edit("fit_years", EXCLUDED)
    team.notebook.resume()
    ben.resolve(
        ben.requests[earlier.id], summary="Left 2012 out of the fit.", author="Claude"
    )
    request = team.kernel("Ana").select(
        "chart", "This is off the trend. Fit all years."
    )
    return Scenario(team, request, ("fit_years", ANNUAL[1][1]))


BEN = Earlier("S1", "Ben", OUTLIER)

SCENARIOS: dict[str, Callable[[], Scenario]] = {
    "fit-all-years": fit_all_years,
    "label-2012": label_2012,
    "table-row": table_row,
    "in-place": in_place,
    "unseen-fix": unseen_fix,
}

TRUTHS: dict[str, Truth] = {
    "fit-all-years": Truth(("chart",), (BEN,), conflicts=True),
    "label-2012": Truth(("chart",), (BEN,)),
    "table-row": Truth(("table",)),
    "in-place": Truth(("chart",), (BEN,), conflicts=True),
    "unseen-fix": Truth(("chart",), (BEN,), conflicts=True),
}
