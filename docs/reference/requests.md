---
title: Requests
description: The shape of a request, its mark, its brief and the history of earlier changes.
---

# Requests

A [`Request`](../api#request) is something a person asked for, by selecting an
output or in chat. This page describes what you read from one.

```python
import marimo_lens

lens = marimo_lens.connect()
request = lens.requests["S1"]
print(request.note, request.cells)
print(lens.brief(request))
```

`lens.requests` holds the open ones. A request is `open` until an agent resolves
it, then `replied` until the person marks the reply read.

Reopening keeps the request's `id` and gives it a new `opening`. `request.etags`
holds marimo's fingerprint of each cell when the request opened, so you can tell
whether a cell changed since.

## Mark

A request made by selecting has a [`mark`](../api#mark), which says where the
person pointed. A chat request has none.

`mark.target` names the cells behind the output in `cellIds`. Its `kind` says
what was selected:

| `kind`     | Selected                                                                                                              |
| ---------- | --------------------------------------------------------------------------------------------------------------------- |
| `notebook` | A cell's output.                                                                                                      |
| `code`     | A cell's code. `mark.lines` gives the current line range, starting at 1.                                              |
| `dom`      | A [custom target](../custom-targets), found by `domSelector`. `sources` lists the cells and values behind it, if any. |

`mark.at` is a point `(x, y)` or a region `(x, y, width, height)`, as fractions
of the target from its top left.

`mark.image` is a PNG of the output as the person saw it, or `None`. For how the
output looks now, call [`lens.cell_image()`](../api#lens-cell-image).

### DOM hint shape

`mark.dom_hint` describes the element under the point, or the smallest one around
the region. It has a `tag`, and where they apply `role`, `ariaLabel`, `title`,
`text`, `context`, `column`, `path` and `bounds`.

## Brief

[`lens.brief()`](../api#lens-brief) returns what an agent needs to start: the
note, the cells to read, earlier requests on them, and the
[rule for acting](../agents#respect-earlier-requests). It fits in 4,000
characters and names the calls that return the rest.

Reading a brief starts work on the request. To look without starting work, use
[`evaluation`](../api#evaluation):

```python
from marimo_lens import evaluation

cut = evaluation.cut(lens, "S1")
if cut is not None:
    policy = evaluation.Policy(sections=("trace",), budget=2000)
    print(evaluation.render_brief(cut, policy))
```

## History

[`lens.history()`](../api#lens-history) lists earlier requests on the same cells
and upstream, with each change and whether it is still there.

### Status

`status` says what the code shows now:

| `status`    | Meaning                                                                        |
| ----------- | ------------------------------------------------------------------------------ |
| `present`   | Every statement the request added is there, and what it removed is still gone. |
| `removed`   | The change is gone: the cell went back, was deleted, or lost a statement.      |
| `rewritten` | Other code took its place, in this cell or another.                            |
| `unknown`   | A statement was edited, or Lens cannot compare the code. `reason` says which.  |

For an edited statement, compare `code` with `editedTo` yourself. Lens does not
judge whether they mean the same.

`effect` says whether a `present` change still reaches the output:

| `effect`   | Meaning                                                            |
| ---------- | ------------------------------------------------------------------ |
| `reaches`  | Its cell made the output, feeds it or reads it.                    |
| `detached` | Nothing connects its cell to the output any more.                  |
| `shadowed` | Later code in the cell overwrites what it assigned.                |
| `unknown`  | It may change an object in place, which marimo's graph leaves out. |

### Relation

In a [cut](../api#evaluation-cut), `relation` says whether an earlier request was
about the `same-part` of the output, an `other-part`, or is `uncertain`. Name the
[parts](./attributes#parts) of an output to make this exact.

### Standing

`standing` says whether a person still wants the change: `confirmed`,
`withdrawn`, or `None` when nobody said. An agent can only
[propose](../api#lens-propose-standing) one, by quoting the person.

## Text for other tools

[`lens.text()`](../api#lens-text) returns the selection with the code and control
values behind it, for a reader that cannot open the notebook. Check
[what you share](../data-and-trust) before you send it.
