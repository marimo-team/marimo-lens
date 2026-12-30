---
title: Agent workflow
description: Read a request, respect earlier ones and reply on the output, from an agent that runs Python in the notebook.
---

# Agent workflow

An agent works with Lens in Python, in the notebook's kernel. The packaged skill
holds the full instructions, and a [paired agent](./agent-connection) reads it by
itself:

```python
import marimo_lens

print(marimo_lens.skill().body)
```

This page shows the steps the skill follows, for when you write your own agent or
instructions.

## Read the request

```python
import marimo_lens

lens = marimo_lens.connect()
print(lens.requests)
print(lens.brief("S1"))
```

The [brief](./reference/requests#brief) names the cells to read and the earlier
requests on them. Reading it tells the person that you are **Working**, and Lens
counts your edits toward that request until you resolve it.

When a person asks in chat, open a request with their words first, so that the
change is recorded too:

```python
import marimo_lens

lens = marimo_lens.connect()
request = lens.open_request(
    "Drop refunds",
    cells=["Hbol"],
    requester="Ana",
)
print(lens.brief(request))
```

## Respect earlier requests

Every brief that lists earlier requests ends with this rule:

> Keep what every present change does. An edit that restructures its code
> and keeps its effect needs no permission: make it, check the result, and
> name the request in your summary. Before an edit that removes or
> reverses what someone else's confirmed or unset request asked for, stop
> and ask the person you are answering, unless they already said to undo
> that request or that its requester agreed. Wanting the opposite is no
> agreement, even when they name or doubt the earlier request: quote it to
> them and wait. With agreement, pass undoes= naming the earlier request.
> Change a withdrawn one freely. If an edit removed or rewrote a change,
> ask about restoring it only if you edit that cell. Leave a later
> request's reversal in place and name it. For unknown status, say what
> you cannot tell.

Lens enforces the part it can check. `resolve()` raises `unasked_reversal` when
your edits undid a protected change and you did not name it in `undoes`.

## Point at evidence

Mark a place on an output, or step through cells with a Trail:

```python
import marimo_lens

lens = marimo_lens.connect()
lens.mark("Hbol", "Refunds are gone.", author="Claude")
lens.reveal(
    [
        {"target": "MJUe", "message": "This holds all orders."},
        {"target": "Hbol", "message": "This sums sales only."},
    ],
    duration_ms=None,
)
```

## Reply

Run the cells you changed and check the result, then resolve the request. The
summary becomes the receipt below the output:

```python
import marimo_lens

lens = marimo_lens.connect()
lens.resolve(
    "S1",
    summary="Dropped refunds before summing revenue.",
    author="Claude",
)
```

Resolve questions too, with the answer as the summary. If the request changed
while you worked, `resolve()` raises `revision_conflict`. Read the brief again.

[Errors and limits](./reference/errors) lists each error with its fix.
