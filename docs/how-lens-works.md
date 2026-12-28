---
title: How Lens works
description: Follow one request from a point on a chart to the cells behind that chart, the earlier request on those cells and the agent's reply.
---

# How Lens works

A chart leaves out the cells that computed it and the reasons they were written
that way. When you point at an output, Lens gives your agent both.

Take a chart with a trend line. Last week, Ben asked to leave 2012 out of the
fit because it is an outlier. Today, Ana points at 2012 and asks to fit all
years.

<llm-exclude>

<figure class="lens-story">
  <div class="lens-story-cell">
    <code>annual_data</code>
    <p>One value per year</p>
  </div>
  <div class="lens-story-cell">
    <code>fit_years</code>
    <p>Drops 2012</p>
  </div>
  <div class="lens-story-cell">
    <code>trend_chart</code>
    <svg viewBox="0 0 200 92" aria-hidden="true">
      <path d="M14 78 186 58" class="lens-story-trend" />
      <circle cx="14" cy="78" r="4" /><circle cx="48" cy="75" r="4" />
      <circle cx="117" cy="67" r="4" /><circle cx="152" cy="61" r="4" /><circle cx="186" cy="58" r="4" />
      <g class="lens-story-pick">
        <circle cx="83" cy="22" r="4" />
        <path d="M68 7h30v30H68z" />
        <path d="M65.500 4.500h5v5h-5zM95.500 4.500h5v5h-5zM65.500 34.500h5v5h-5zM95.500 34.500h5v5h-5z" />
        <text x="108" y="26">2012</text>
      </g>
    </svg>
  </div>
  <blockquote class="lens-story-ben">
    <strong>Ben, last week</strong>
    Leave 2012 out of the fit. It is an outlier.
  </blockquote>
  <blockquote class="lens-story-ana">
    <strong>Ana, today</strong>
    Fit all years.
  </blockquote>
</figure>

</llm-exclude>

Lens follows the chart back to `fit_years`, where the filter is, and to Ben, who
asked for it. The agent can now ask Ana before it undoes Ben's change.

## Try it

<llm-exclude>

```marimo-config
requires-python = ">=3.11,<3.16"
dependencies = [
    "marimo",
    "marimo-lens",
]
```

This is Ben's filter, with the receipt of his request below it:

```python marimo echo=true
fit_years = [row for row in annual_data if row[0] != 2012]
```

<div class="lens-mount">

```python marimo output=false
from datetime import UTC, datetime, timedelta
from html import escape

import marimo as mo
import marimo_lens
from marimo._runtime.context import get_context
from marimo_lens import evaluation
from marimo_lens._compose.headless import headless, ticking_clock

get_revision, set_revision = mo.state(0)
show_reply = mo.ui.run_button(label="Show the agent's reply")
```

```python marimo output=false
annual_data = [
    (2010, 21.0),
    (2011, 22.8),
    (2012, 58.0),
    (2013, 26.4),
    (2014, 28.1),
    (2015, 30.2),
]
```

```python marimo
lens = marimo_lens.mount()
lens.observe(
    lambda change: set_revision(int(change["new"]["revision"])), names="_state"
)
# A page has no record from last week, so replay Ben's request into this one.
_filter, _code = next(
    (_id, _cell.code)
    for _id, _cell in get_context().graph.cells.items()
    if "fit_years" in _cell.defs
)
_past = headless(
    [(_filter, "fit_years = list(annual_data)")],
    clock=ticking_clock((datetime.now(UTC) - timedelta(weeks=1)).isoformat()),
)
_request = _past.open_request(
    "Leave 2012 out of the fit. It is an outlier.", cells=[_filter], requester="Ben"
)
_past.notebook.edit(_filter, _code)
_past.resolve(_request, summary="Filtered 2012 out of fit_years.", author="Claude")
lens._runtime.store.journal = _past.journal
lens._session.prepare()
lens
```

</div>

You are Ana. Press the Lens button at the bottom right, press **Select** and
click 2012. Write "Fit all years" and press **Done**.

```python marimo
def _x(year):
    return 48 + (year - 2010) * 82


def _y(value):
    return 190 - (value - 15) * 3.4


_mean_year = sum(_year for _year, _ in fit_years) / len(fit_years)
_mean = sum(_value for _, _value in fit_years) / len(fit_years)
_slope = sum(
    (_year - _mean_year) * (_value - _mean) for _year, _value in fit_years
) / sum((_year - _mean_year) ** 2 for _year, _ in fit_years)
_start, _end = (_mean + _slope * (_year - _mean_year) for _year in (2010, 2015))
_points = "".join(
    f'<circle cx="{_x(_year)}" cy="{_y(_value):.0f}" r="6" '
    f'aria-label="{_year}: {_value}" />'
    f'<text x="{_x(_year)}" y="222" text-anchor="middle">{_year}</text>'
    for _year, _value in annual_data
)
trend_chart = mo.Html(
    f"""
    <figure class="lens-chart" data-marimo-lens-label="Annual trend">
      <figcaption>Annual trend</figcaption>
      <svg viewBox="0 0 506 232" role="img" aria-label="One value per year with a trend line that 2012 lies far above">
        <path d="M{_x(2010)} {_y(_start):.0f} {_x(2015)} {_y(_end):.0f}" />
        {_points}
      </svg>
    </figure>
    """
)
trend_chart
```

Your agent reads a brief of your selection, the cells behind the chart and the
earlier requests on those cells:

```python marimo
get_revision()
_request = lens.current
# Rendering the cut shows the brief and leaves the request unstarted.
_brief = (
    evaluation.render_brief(evaluation.cut(lens, _request))
    if _request is not None and _request.channel == "selection"
    else "Select 2012 to see the brief."
)
mo.Html(f'<pre class="lens-readout" aria-live="polite">{escape(_brief)}</pre>')
```

```python marimo
show_reply
```

```python marimo output=false
if show_reply.value and lens.current is not None:
    _request = lens.current
    lens.comment(
        _request,
        "Ben left 2012 out on purpose, as an outlier. Fit it anyway?",
        author="Claude",
    )
    lens.reveal(
        _request,
        label="Claude asks",
        message="Ben left 2012 out on purpose, as an outlier. Fit it anyway?",
        duration_ms=8_000,
    )
```

</llm-exclude>

<llm-only>

The page holds this chart live. Selecting 2012 prints the brief an agent would
read, which lists the chart's cell, `fit_years` and `annual_data` upstream, and
Ben's request with the rule for acting on it. The scripted agent replies with a
comment on the selection: "Ben left 2012 out on purpose, as an outlier. Fit it
anyway?"

</llm-only>

## Your selection

A selection is a point or a region on an output, or lines of code, with your
note. Lens keeps it with an image of what you saw. See
[Select outputs](./selections).

## The cells behind your selection

Lens finds the cell that made the output and follows marimo's
[dataflow graph](https://docs.marimo.io/guides/editor_features/dataflow/)
upstream. The brief lists those cells nearest first, and the agent reads the
code it needs.

## Earlier requests

In the marimo editor, Lens keeps a [record](./reference/record) beside the
notebook of who asked for what and which code changed. For each change it checks
whether the code is still there. Only a person can say whether it is still
wanted.

An agent follows [one rule](./agents#respect-earlier-requests): ask before
undoing what someone else asked for.

## The agent's reply

The agent answers on the output. It can mark a place, walk you through related
cells, and leave a receipt that says what it changed. See
[Review replies](./replies).

The [marimo-lens paper](https://arxiv.org/abs/2612.05904) describes the design
and tests it on public team notebooks.
