# Work from Lens selections

Use the [core skill](../SKILL.md) for a single request. For "this" or
"here", start with `lens.current`. Follow an explicit instruction over an
older note. Print `lens.requests` to find other open requests before you
read their briefs. Each live brief starts work on its request.

## Select a workset

### Selections in other notebooks

`connect()` sees the kernel running the call. If the analyst refers to a
missing selection, find the notebooks in scope with `marimo pair list`.
Run this inventory in each of those notebooks, in parallel across kernels.

```python
import json

import marimo_lens

lens = marimo_lens.connect()
print(
    json.dumps(
        [
            {"label": request.label, "note": request.note, "cells": request.cells}
            for request in lens.requests
            if request.channel == "selection"
        ],
        ensure_ascii=False,
    )
)
```

Pass each notebook's ID to [marimo pair](setup.md#run-lens-through-marimo-pair).
Read its list in `stdout`. Labels can repeat across notebooks. If S2 asks for
an edit in another notebook, make and verify the edit there, then reveal
and resolve S2 in the original notebook. marimo's AI panel reaches its own
notebook only. Tell the analyst when they need another panel or marimo pair.

### Address every open selection

With `lens` connected, collect all selection requests, including ones that
share an output. Carry their labels across calls.

```python
address_workset = [
    request for request in lens.requests if request.channel == "selection"
]
```

Read each brief as you start work on it. Check the note, comments, target,
and image for each selection separately. Keep ambiguous or blocked requests
open and say what you still need. When an edit answers several requests,
read those briefs before editing and resolve them together. Finish unrelated
work separately so the record can distinguish the changes.

## Locate the evidence

Use `request.mark.target["kind"]` to decide what to inspect. Start with
the named cells and their immediate dependencies. Expand the graph to
answer specific questions.

| Kind       | Where to look                                                                                                                           |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `notebook` | Read the producing cell, input values and errors.                                                                                       |
| `code`     | Inspect `request.mark.lines` in the current body. If the lines are gone, read `request.mark.unavailable` before choosing a replacement. |
| `dom`      | Match `viewKey`, `documentPath` and `domSelector` in the host page. Read `description["renderSource"]` on the mark when present.        |

The target's `sources` describe notebook inputs. Check each symbolic
selector against the producing code and live values. An empty trace can
mean Lens could not infer a producer. Inspect the page source too. Use the
label, tag, text and `dom_hint` to search source when the selector uses a
browser-generated `data-marimo-lens-target-id`. Keep the opaque document
ID inside the request. Pass the request itself to `reveal()`, including
for regions with several producers or none.

Compare `request.etags` with the host stream for changed cells. `LV003`
flags code that changed since the request opened. For a plotted aggregate,
identify the measure and entity key before interpreting a mark. If a join
can multiply entities, compare row and distinct entity counts.

For a [tour](../SKILL.md#notebook-tours), use `ctx.cells` for notebook
order and `ctx.graph.cells` for eligible stops. A tour can proceed with
an empty selection list.

## Inspect and mark the output

### Inspect the image

Open each available `request.mark.image` before identifying a visible
feature. The brief tells you when the image is pending, failed, or
predates a move. Use the [image export](../SKILL.md#start-request-brief-and-code-together)
for local files and delete them after reading. Check that your image reader
actually displayed the pixels. With text access alone, verify code, values,
status and errors and disclose the visual limit. Attribute any description
of appearance to its source.

For an edited output, get a [fresh capture](workflow.md#capture-a-current-cell-image).
For a host page, check the saved source and open the exact view at desktop
and narrow widths. Inspect its layout, styles and neighbors, then compare
the new screenshots with the original selection. A cell capture covers
only the output.

### Marks and comments

`lens.marks` includes both people's selections and agent marks, in the
same label sequence. Reuse your `Author` and color. An agent mark leaves
`lens.current` unchanged. **Mark read** hides it and sets
`acknowledged_at`. You can still find it in `lens.marks` and remove it
with `lens.unmark()`. Resolve people's requests through `lens.resolve()`.

Use `lens.comment()` to add evidence to an existing mark. Comments leave
the request valid for resolution. Include the outcome in the reply so the
analyst can read it after the selection closes. Each mark holds up to 32
comments. Retire your read marks first when approaching the limit of 32
agent marks or the space reserved for people.

#### Mark a place you can verify

Prefer `text=` when the output names the feature. Lens finds the innermost
element showing all the words. `"West"` might identify a table cell and
`"West 114"` its row. Check the current table page.

For a position on a chart, read the ruler on the full output. Run the
call again after `capture_pending`.

```python
import marimo._code_mode as cm
import marimo_lens

lens = marimo_lens.connect()
lens.cell_image(cm.get_context().cells["chart"])
```

Read `(x, y)` or `(x, y, width, height)` as fractions of the whole output.
Different views lay out the same chart at different widths. Use the
same `view=` for capture and placement, as in
`lens.mark(cell, note, at=(0.42, 0.31), view=request)`. A point or region
needs a view when several documents show Lens. If you cannot verify a
position, omit both `text` and `at` to mark the whole output.

Print `lens.marks` in a fresh call. Check `dom_hint` for placement and
`unavailable` for a failure. Unmark a misplaced mark and try again.
Use `comment()` when `mark_exists` names a mark already there.

## Present the result

If an existing cell answers the question, verify and show it. For a new
result, add the smallest view that answers the question and use
`hide_code=True` unless the analyst wants the implementation.

Follow the [presentation recipe](workflow.md#present-and-resolve) after
checking the affected cells and requests. Give each reveal a label naming
the result and one sentence explaining it. Labels take 40 UTF-16 units,
messages 1,000 and reply summaries 240. Reveal each distinct surface.
When verification fails, leave a comment explaining what remains open.
