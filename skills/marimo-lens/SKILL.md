---
name: marimo-lens
description: >-
  Use with marimo pair whenever an analyst asks about or wants changes to a
  live marimo notebook that has Lens, a `lens` capability in `help(cm)` or a
  `marimo_lens.mount(` cell, in chat or by pointing at an output. Lens
  records the request, reports what earlier requests decided about its cells,
  and closes it with a summary. Also adds Lens to a notebook.
---

# Work with marimo Lens

Run `help(cm)` once per kernel. Use Lens for the analyst's selections and
for requests you open from chat. The record keeps their replies, the code
they changed and what people say they still want.

Each block runs in a fresh scratchpad. Reconnect in each call and carry
a label or ID across calls, as in `lens.brief("S1")`. Where a cell fits, a
string is a cell ID. `lens.history()` also takes a request's label or ID.
`lens.requests` holds open requests only.

## Start: request, brief, and code together

Quote a chat instruction in `open_request()` before investigating or editing,
and read the brief, then the code of the cells it names. Name the request's
cells when known, and pass `requester=` when the message says who is asking.

```python
import marimo._code_mode as cm
import marimo_lens

ctx = cm.get_context()
lens = marimo_lens.connect()
request = lens.open_request("<the analyst's message, quoted>")
print(request)
print(lens.brief(request))
for cell_id in request.cells:
    cell = ctx.cells[cell_id]
    print(cell.id, cell.status, cell.errors, cell.code, sep="\n")
if request.channel == "chat" and not request.cells:
    for cell in ctx.cells:
        print(cell.id, cell.name, cell.status, cell.code.splitlines()[:1])
```

For a `marimo-lens.request` message, use its `fetch` and `resolve` lines.
The selection is already open. If `request_not_found` signals that this
opening ended, read `lens.requests` again. For "address my selection",
replace the `open_request()` line with `request = lens.current`.

Reading a live brief starts work on that request, as opening a chat request
does. Until it closes, code runs count for every open request whose brief was
read, even across agents. Finish unrelated requests separately.

For a selection, look at what the analyst saw. Read the mark's
target and comments. In marimo's chat, end the call with
`request.mark.image`. Elsewhere, open the printed path and delete the file.

```python
from tempfile import NamedTemporaryFile

import marimo_lens

lens = marimo_lens.connect()
request = lens.requests["S1"]
if request.mark.image:
    with NamedTemporaryFile(suffix=".png", delete=False) as image_file:
        image_file.write(request.mark.image)
        print(image_file.name)
```

Report missing image evidence.

## Inspect and edit

Read cell bodies, errors, `ctx.graph.ancestors(cell_id)`, and relevant
`ctx.globals[name]` values. Check `lens.history(cell_id)` for each cell you
edit. A change's `status` describes the code. The request's `standing` records
what a person said. For an `edited` statement, compare `code` and `editedTo`.
`resolve()` refuses an edit that undid a change unasked.

Rule for acting: keep what every present change does. An edit that
restructures its code and keeps its effect needs no permission: make it,
check the result, and name the request in your summary. Before an edit that
removes or reverses what someone else's confirmed or unset request asked
for, stop and ask the person you are answering, unless they already said to
undo that request or that its requester agreed. Wanting the opposite is no
agreement, even when they name or doubt the earlier request: quote it to
them and wait. With agreement, pass undoes= naming the earlier request.
Change a withdrawn one freely. If an edit removed or rewrote a change, ask
about restoring it only if you edit that cell. Leave a later request's
reversal in place and name it. For unknown status, say what you cannot tell.

Only the analyst sets standing. Quote their words when proposing an answer.
`lens.propose_standing("S1", "withdrawn", quote="<their words>", author="<you>")`.

Edit the inspected full cell body and queue its run.

```python
import marimo._code_mode as cm

async with cm.get_context() as ctx:
    ctx.edit_cell("Hbol", "revenue = sales[sales.kind != 'refund'].sum()")
    ctx.run_cell("Hbol")
```

marimo raises `StaleCellError` when the cell changed after you read it.
Read it again and reassess. Verify in a fresh call after queued runs finish.

## Verify visual edits

For text, a number or a table, print `cell.output.data` in a fresh call and
skip the capture. For a chart or a layout, capture the result.

```python
import marimo._code_mode as cm

ctx = cm.get_context()
cell = ctx.cells["Hbol"]
assert cell.status == "idle" and not cell.errors
await ctx.screenshot(cell.id, save_to="/tmp/lens-output.png")
print("/tmp/lens-output.png")
```

Open the PNG, then delete it. In marimo's chat, end the call with
`await ctx.screenshot(cell.id)` instead. Without Playwright in the kernel, use
`lens.cell_image(cell)`, which needs the notebook open in a browser.

## Point back with marks

A mark points at evidence on an output, and a comment adds to a mark. Use
the reply for your answer.

```python
import marimo._code_mode as cm
import marimo_lens

ctx = cm.get_context()
lens = marimo_lens.connect()
me = marimo_lens.Author("<your name>")
lens.mark(ctx.cells["regions"], "West fell 62%.", text="West", author=me)
lens.mark(ctx.cells["chart"], "Most runs end by turn 51.", author=me)
lens.comment("S1", "Refunds tripled in June to August.", author=me)
```

Your name picks your mark color, or pass `color=`. `text` marks the element that shows those words, and
omitting it marks the whole output. Mark only a place you can verify. For a place on a
chart, read [Selections](references/selections.md) first.

## Finish: verify, reveal, resolve

After verification, reveal and resolve in one call, by the label or ID whose
brief you read.

```python
import marimo._code_mode as cm
import marimo_lens

ctx = cm.get_context()
lens = marimo_lens.connect()
name = "S1"
undoes = []  # the earlier request, once they agreed to undo it
cell = ctx.cells["Hbol"]
assert cell.status == "idle" and not cell.errors
warnings = [
    item
    for item in lens.check()
    if item["severity"] == "warning"
    and item["code"] != "LR010"  # yours to judge
    and not (undoes and item["code"] == "LR008")  # the agreed undo
    and (
        item["cellId"] == cell.id
        or item["requestId"] == lens.requests[name].id
        or (item["cellId"] is None and item["requestId"] is None)
    )
]
if warnings:
    raise RuntimeError(f"Review Lens warnings before resolving: {warnings}")
lens.reveal(
    cell,
    duration_ms=4_000,
    label="Revenue",
    message="Refunds are filtered before the total.",
)
lens.resolve(
    name,
    summary="Filtered refunds before summing revenue and checked the total.",
    author="<your name>",
    undoes=undoes,
)
```

Reveal a selection with `lens.reveal(lens.requests[name], duration_ms=4_000)`.
Resolve by the label or ID you used to read the brief, since a fresh
`Request` hides changes made since. On `revision_conflict`, read the brief again and reassess.
Follow chat instructions over older notes.

Resolve answered questions even when no edit was needed. Batch requests that
share an outcome. When a decision belongs to the analyst, ask and keep the
request open.

## Notebook tours

Inspect landmark cells, then reveal a Trail and resolve its chat request.
Use 1 to 16 idle graph cells with no errors.

```python
import marimo_lens

lens = marimo_lens.connect()
lens.reveal(
    [
        {"target": "Hbol", "label": "Inputs", "message": "Monthly revenue by region."},
        {"target": "lEQa", "label": "Revenue", "message": "Compare regions."},
    ],
    duration_ms=None,
)
```

The Trail ends when it is dismissed or replaced, or a step's cell reruns.

## Mounting and deeper reference

For `lens_unavailable`, queue `marimo_lens.add_lens_cell(ctx)` inside
`async with cm.get_context() as ctx`, then connect in a fresh call.
A live editor normally records beside the notebook. **Stop writing**
keeps the record in memory for the rest of this kernel. For a lasting
change at the analyst's request, set `record = "session"` under
`[tool.marimo-lens]` in the nearest `pyproject.toml` or the notebook's
script metadata. The notebook takes precedence. Call `marimo_lens.mount()`
to apply changed settings in place.

Read a packaged reference with
`print(marimo_lens.skill().file("references/workflow.md").read_text())`.

- [Workflow](references/workflow.md) for browser capture and recovery.
- [Selections](references/selections.md) for multiple selections or notebooks.
- [Setup](references/setup.md) for installation and mounting.
- [Targets](references/targets.md) for HTML and widgets.
- [Notebook files](references/notebook-files.md) for requests with no kernel.
