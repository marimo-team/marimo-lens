---
title: Request record
description: The files Lens keeps beside a notebook, which edits it counts for a request, and how to query them.
---

# Request record

The record keeps who asked for what, which cells changed and why. Lens writes it
beside a saved notebook in `marimo edit`. Read it from Python with
[`lens.history()`](../api#lens-history), or query the files.

## Files

For `analysis.py`, the files are in `__marimo__/lens/`, and `lens.record` gives
the path of the first:

| File                         | Contents                                        |
| ---------------------------- | ----------------------------------------------- |
| `analysis.py.jsonl`          | Requests, replies and answers                   |
| `analysis.py.activity.jsonl` | Later edits, and messages sent to agents        |
| `analysis.py.codes.jsonl`    | The code of each cell before and after a change |
| `images/<sha256>.png`        | The images of resolved selections               |

If you set `sys.pycache_prefix`, the folder is under that path.

Commit the folder to share the record with your team, or
[keep it private](../data-and-trust#keep-the-record-private). When you rename a
notebook outside marimo, rename its three JSONL files to match.

## Which edits count

A reply records every change made since its request opened:

- An edit in the marimo editor counts for each open request.
- An edit an agent makes in code counts for the requests whose brief was read.
  With several of those, it counts for each one whose dataflow holds the edited
  cell: its own cells, the cells upstream, and those that change their objects.
  An edit to any other cell, such as a new one, counts for all of them.
- An edit to the notebook file from outside marimo counts for none.

Afterwards, Lens keeps following the cells that a request changed. That is how it
can tell that a later edit removed the change.

After a kernel restart, Lens finds a cell again by its code, ignoring formatting.

## When Lens cannot write

Lens holds up to 256 lines in memory and tries again on the next request. If
`resolve()` raises `record_full`, save the notebook or make the folder writable.
The request stays open.

A record kept in memory holds the newest 1,024 lines, up to 64 MiB.

## Query the record

Lens 0.2 wrote its lines with the schema `marimo-lens.record/1`, which
`lens.history()` reads and these queries skip.

List the resolved requests with [DuckDB](https://duckdb.org/) in a marimo SQL
cell:

```python
_requests = mo.sql(
    """
    SELECT request, "at", channel, label, note,
        len(changes) AS changed_cells,
        'images/' || trace.image.sha256 || '.png' AS image
    FROM read_json_auto('__marimo__/lens/analysis.py.jsonl')
    WHERE schema = 'marimo-lens.resolved/2'
    ORDER BY "at"
    """
)
```

On Windows, install `tzdata` in the notebook's environment, which marimo needs
to show the times.

Join the codes file to see each cell before and after its change:

```python
_changes = mo.sql(
    """
    WITH changes AS (
        SELECT request, "at", unnest(changes) AS change
        FROM read_json_auto('__marimo__/lens/analysis.py.jsonl')
        WHERE schema = 'marimo-lens.resolved/2'
    ),
    codes AS (
        SELECT address, text
        FROM read_json_auto('__marimo__/lens/analysis.py.codes.jsonl')
    )
    SELECT request, change.cellId AS cell,
        old.text AS before, new.text AS after
    FROM changes
    LEFT JOIN codes AS old ON old.address = change.before
    LEFT JOIN codes AS new ON new.address = change.after
    ORDER BY changes."at"
    """
)
```

The [`marimo-lens` command](./cli) reads the same files without a kernel.
