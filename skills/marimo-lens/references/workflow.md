# marimo Lens code-mode recipes

Reconnect in each [kernel call](setup.md#run-lens-through-marimo-pair).
Substitute the notebook's cell IDs, request labels and your name in the examples.

## Requests Lens sends

A connected agent can receive a batch of up to eight requests in
`marimo edit`. A message for S1 has this shape.

```json
{
  "kind": "marimo-lens.request",
  "requests": [
    {
      "id": "selection-1",
      "label": "S1",
      "opening": "e-4f1c9a2b7d3e6f80",
      "note": "Why is Central so low?",
      "cells": [{ "id": "Hbol", "name": "net_chart" }]
    }
  ],
  "rule": "Rule for acting: ...",
  "fetch": [
    "import marimo_lens",
    "lens = marimo_lens.connect()",
    "print(lens.brief('e-4f1c9a2b7d3e6f80'))"
  ],
  "dataflow": "print(lens.dataflow('e-4f1c9a2b7d3e6f80'))",
  "resolve": "lens.resolve('e-4f1c9a2b7d3e6f80', summary=..., author='Claude Code')"
}
```

The requests are open already. Run `fetch` to read their briefs. For
the full note, read the request itself through `lens.requests`.
The message quotes up to 1,000 UTF-16 units per note. Inspect the code before
editing. Use `dataflow` to trace inputs, substituting another `opening` to
inspect its cells. Keep each opening and the supplied resolver name when
you reply. A reopen assigns a fresh opening so an old message cannot
resolve it. A delivery identifies the recipient of a message. Several
agents can still work on the same request.

## Introductions

When the record holds changes and no request waits, an agent that connects
gets a `marimo-lens.introduction` message once. It needs no reply. Run its
`start` line with the chat request you act on. If you have already edited, run
it now, put back what an edit undid, and ask.

## Capture a current cell image

Use `lens.cell_image()` when you need the analyst's browser, a ruler to
place a mark, or an alternative to the [host screenshot](../SKILL.md#verify-visual-edits).
The image includes marks and a ruler in fractions of the whole output.

```python
from tempfile import NamedTemporaryFile

import marimo_lens

lens = marimo_lens.connect()
cell_png = lens.cell_image("BYtC")
with NamedTemporaryFile(
    prefix="marimo-lens-", suffix=".png", delete=False
) as image_file:
    image_file.write(cell_png)
    print(image_file.name)
```

The first call starts capture and raises `capture_pending`. End the
call so marimo can deliver the browser's reply. Retry the same block in a
fresh call until it returns bytes or another error. Finish one capture
before starting another. The result is consumed once.

Open the printed file on the shared filesystem and delete it. In marimo's
chat, end the retry with `lens.cell_image("BYtC")` to receive the image
directly. For the Lens controls themselves, use shadow-aware locators
and screenshots in the browser.

On `view_ambiguous`, Lens asks pages to announce themselves again.
Retry once to exclude closed pages. Choose a listed name or pass
`view=request` for the page the analyst used. Keep the same view on
retries. After `capture_timeout`, that lets another matching page answer.
For `view_unavailable`, ask the analyst to reopen the view or choose
a listed one that can verify the same result.

## Present and resolve

After the [verification checks](../SKILL.md#finish-verify-reveal-resolve)
succeed for S2, reveal the selection and reply in the same call.
Use the label whose brief you read so a change still raises
`revision_conflict`.

```python
import marimo_lens

lens = marimo_lens.connect()
lens.reveal(
    lens.requests["S2"],
    duration_ms=4_000,
    label="Updated aggregation",
    message="I updated the aggregation and checked the chart totals against the source.",
)
lens.resolve(
    "S2",
    summary="Counted distinct artists per region and checked chart totals against the source.",
    author="<your name>",
)
```

End the call so the browser can show the result. A rebuilding target
can leave a notice at the dock. Verify it reattaches. Let the analyst
read the message before the next reveal. A Trail ends when it is dismissed
or replaced, or a step's cell reruns. Batch requests only when one summary
describes their shared outcome.

If your reply reports an agreed reversal with `undoes=`, the earlier
request can ask whether the analyst still wants it. Reading your reply
and setting the earlier request's standing are separate decisions.

When you commit the notebook for a request, add a `Lens-Request:` trailer
with its label or ID, so the brief joins the commit to the request after a
later commit replaces its lines.

```text
Count distinct artists by region

Lens-Request: S2
```

## Operation recovery

Read `LensError.code`, also visible at the start of the exception message.
Keep requests open while a problem prevents verification.

| Code                                                                  | Recovery                                                                                  |
| --------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `lens_unavailable`                                                    | Wait for a pending mount or use [setup](setup.md).                                        |
| `lens_cell_exists`                                                    | Identify the duplicate agent-managed cells and agree which to retain before deleting any. |
| `revision_conflict`                                                   | Read the brief or mark again and reassess its note, anchor and target.                    |
| `request_not_found`, `selection_not_found`, `mark_not_found`          | Recheck `lens.requests` or `lens.marks` for a new opening or a closed item.               |
| `cell_not_found`                                                      | Check current IDs in code mode.                                                           |
| `request_limit_reached`                                               | Check the number of named cells and finish any answered chat requests first.              |
| `mark_limit_reached`, `mark_context_limit`, `selection_context_limit` | Retire your read marks, shorten the text or resolve verified requests.                    |
| `comment_limit_reached`                                               | Put the outcome in the summary.                                                           |
| `mark_is_request`                                                     | Answer the person's request through `resolve()`.                                          |
| `capture_busy`                                                        | Finish the pending capture first.                                                         |
| `record_full`                                                         | Ask the analyst to save the notebook or restore write access.                             |
| `runtime_unavailable`                                                 | Report the missing runtime evidence.                                                      |

When `lens.record` is `None`, check the Requests footer before promising
a file. A session record ends with its kernel.
