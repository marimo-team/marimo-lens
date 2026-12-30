---
title: Custom targets
description: Name outputs and make parts of your own HTML selectable with data attributes or a CSS selector.
---

# Custom targets

You can select every cell output without any setup. Use HTML attributes to name
an output, or to make parts of your own HTML selectable one by one.

## Name an output

Add `data-marimo-lens-label`, and optionally `data-marimo-lens-detail`, to the
HTML a cell returns:

```python
import marimo as mo

mo.Html("""
<section
  data-marimo-lens-label="Revenue forecast"
  data-marimo-lens-detail="Monthly total in USD"
>
  <h3>Revenue</h3>
  <p>$42,000</p>
</section>
""")
```

Lens shows the name while you point at the output, and your agent reads it.

## Make a part selectable

Give an element `data-marimo-lens-target` and a unique `id` to select it on its
own:

```html
<section id="revenue-card" data-marimo-lens-target>
  <h3>Revenue</h3>
  <p>$42,000</p>
</section>
```

Keep the `id` the same across runs. A selection finds its element by that `id`
after the page reloads.

If you cannot edit the HTML, match it with a CSS selector in `pyproject.toml` or
the notebook's script metadata:

```toml
[tool.marimo-lens]
dom_selector = "#revenue-card"
```

## Try it

Everything on this page is a target. Press the Lens button at the bottom right,
press **Select**, click this card or anything else, and press **Done** to see
what Lens captured.

<llm-exclude>

```marimo-config
requires-python = ">=3.11,<3.16"
dependencies = [
    "marimo",
    "marimo-lens",
]
```

<div class="lens-mount" data-marimo-lens-pick="*">

```python marimo output=false
from html import escape
import json

import marimo as mo
import marimo_lens

get_revision, set_revision = mo.state(0)
```

```python marimo
lens = marimo_lens.mount()
lens.observe(
    lambda change: set_revision(int(change["new"]["revision"])), names="_state"
)
lens
```

</div>

```python marimo
mo.Html("""
<section
  id="revenue-card"
  class="lens-chart"
  data-marimo-lens-target
  data-marimo-lens-label="Revenue forecast"
  data-marimo-lens-detail="Monthly total in USD"
>
  <h3>Revenue</h3>
  <p>$42,000</p>
</section>
""")
```

```python marimo
get_revision()
_mark = lens.current.mark if lens.current else None
_captured = (
    json.dumps(
        {
            "target": {
                _key: _mark.target[_key]
                for _key in ("kind", "domSelector", "cellIds")
                if _key in _mark.target
            },
            "description": _mark.description,
            "dom_hint": {
                _key: _mark.dom_hint[_key]
                for _key in ("tag", "text")
                if _mark.dom_hint and _key in _mark.dom_hint
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    if _mark
    else "Select something to see its mark."
)
mo.Html(f'<pre class="lens-readout" aria-live="polite">{escape(_captured)}</pre>')
```

</llm-exclude>

<llm-only>

The page mounts Lens with `data-marimo-lens-pick="*"`, which makes every element
a target. Selecting the revenue card prints its `target`, `description` and
`dom_hint` from `lens.current.mark`.

</llm-only>

## Select within a container

Set `data-marimo-lens-scope` on a container to make the matching elements inside
it selectable:

```html
<main data-marimo-lens-scope=".card, section, figure">
  <div id="outlook" class="card">
    <h2>Outlook</h2>
    <p>Focus on <em>this phrase</em>.</p>
  </div>
</main>
```

Clicking the phrase selects the card and tells your agent that you clicked the
`em` element.

## Link HTML to the cells that produce it

HTML that shows values from several cells can name them, so Lens traces the
right ones. Publish each value on an element, then list those elements in
`data-marimo-lens-inputs`:

```html
<span
  id="revenue-data"
  hidden
  data-marimo-lens-cell-id="Hbol"
  data-marimo-lens-selector="summary.revenue"
></span>
<section id="card" data-marimo-lens-inputs="revenue-data">…</section>
```

See [HTML attributes](./reference/attributes) for every attribute, and
[Lens in your own page](./hosts) to use them outside marimo's editor.
