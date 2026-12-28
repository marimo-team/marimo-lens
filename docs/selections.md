---
title: Select outputs
description: Point at an output, a region or lines of code, write a note and send it to your agent.
---

# Select outputs

Press the Lens button at the bottom right, then **Select**. Click for a point,
or drag for a region. Write a note and press **Done** to send it to your agent.
Selecting never changes your notebook.

<llm-exclude>

```marimo-config
requires-python = ">=3.11,<3.16"
dependencies = [
    "marimo",
    "marimo-lens",
]
```

Try both on this chart:

<div class="lens-mount">

```python marimo output=false
import marimo as mo
import marimo_lens
```

```python marimo
marimo_lens.mount()
```

</div>

```python marimo
_revenue = [("January", 42), ("February", 58), ("March", 67), ("April", 51)]
_bars = "".join(
    f'<div role="listitem" aria-label="{_month}, {_value} thousand">'
    f"<span>{_month}</span>"
    f'<i style="width:{_value / 67 * 100:.0f}%"></i>'
    f"<span>{_value}</span></div>"
    for _month, _value in _revenue
)
mo.Html(
    f"""
    <figure class="lens-chart">
      <figcaption>Monthly revenue in thousands</figcaption>
      <div class="lens-bars" role="list">{_bars}</div>
    </figure>
    """
)
```

</llm-exclude>

`Option+L` on macOS, or `Alt+L` elsewhere, opens Lens and starts selecting. On a
touch screen, tap for a point, or hold and then drag for a region.

## Select code

With **Select** on, click a cell's code to select the cell, or drag across lines
to select those. Lens follows the lines by their text as you edit.

## Change a selection

Each selection gets a label such as `S1`. Click it to edit the note, drag it to
move the point, or drag a corner to resize a region. Your agent receives the
change when you press **Done**.

**Cancel** discards a new selection and leaves a saved one as it was.

If someone edits the same note in another window, Lens keeps your draft and
shows theirs. Choose **Replace** to send yours, or **Cancel** to keep theirs.

## Choose what your agent works on

Click a selection to make it the current one. That is what your agent opens when
you ask it to "address my Lens selection". With several agents connected, pick
one under **Send to** in the [requests list](./replies#follow-your-requests).

## Use the keyboard

| Where                | Keys                      | Action                                   |
| -------------------- | ------------------------- | ---------------------------------------- |
| Anywhere             | `Option+L` or `Alt+L`     | Start selecting                          |
| While selecting      | `↑` `↓`, then `Enter`     | Move between outputs, then place a point |
|                      | `Escape`                  | Stop selecting                           |
| In a note            | `Cmd+Enter`, `Ctrl+Enter` | Send the note                            |
|                      | `Escape`                  | Leave the note, twice if you wrote text  |
| On a region's corner | Arrows, `Shift` + arrows  | Resize by 1% or 5%                       |
| In the requests list | `↑` `↓`, then `Enter`     | Move between requests, then open one     |
| On the Lens bar      | Arrows, `Home`            | Move the bar, or return it to its corner |

On macOS, `Option+L` types a letter while the cursor is in a cell or a text
field. Press **Select** there.

Lens announces mode changes, saved selections and agent activity to screen
readers.
