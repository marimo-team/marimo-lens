---
title: Command line
description: Print the brief of a selection on a notebook file, and check its record, without a kernel.
---

# Command line

`marimo-lens` reads a notebook file and its record without a kernel. You can also
run it as `python -m marimo_lens`.

## `context`

Print the [brief](./requests#brief) of a selection on a notebook, as an agent
would read it:

```bash
marimo-lens context sales.py --cell revenue_chart \
  --note "Central looks off" --at 0.42,0.31
```

```text
# Request S1 (selection)

An index of where to look. Read the code of the cells it names.

Note: "Central looks off"

Part: a point on the output of its producing cell, "revenue_chart".
Image: none (pending).

Trace:
- Cell `vblA` (revenue_chart), lines 18-21: not run, read from the notebook file

Upstream, nearest first (2 cells in all):
- 1 step: `MJUe` (net), lines 12-15
- 2 steps: `Hbol` (data), lines 6-9

Earlier requests on these cells and upstream: none recorded.

Next Lens calls:
- `--format history` output: earlier requests on its cells and upstream, with each statement a change added or removed and where it is now.
- `--format dataflow` output: every cell upstream of the request's cells, nearest first, with its lines, the names it defines and reads, and the cells that read it.
- `--format text` output: the code of the selected cells and the cells upstream, with what each defines and reads.
```

Choose another `--format` for the details, such as every cell upstream:

```bash
marimo-lens context sales.py --cell revenue_chart --format dataflow
```

```text
# Dataflow of request S1: `vblA` (revenue_chart), lines 18-21

Cells appear nearest first, by ID and name, with their lines in the notebook file, the names they define and read, and the cells outside this list that read them. A step is one dependency hop upstream.

The request's cells:
- `vblA` (revenue_chart), lines 18-21; reads `chart`, `net`

1 step upstream:
- `MJUe` (net), lines 12-15; defines `net`; reads `sales`

2 steps upstream:
- `Hbol` (data), lines 6-9; defines `sales`; reads `load`
```

Describe the selection:

| Option            | Value                                                                                      |
| ----------------- | ------------------------------------------------------------------------------------------ |
| `--cell CELL`     | Name or ID of the selected cell. Required.                                                 |
| `--note NOTE`     | What the person asked.                                                                     |
| `--at X,Y`        | A point, or `X,Y,WIDTH,HEIGHT` for a region, as fractions of the output from its top left. |
| `--dom-hint JSON` | The element under the point, as a [DOM hint](./requests#dom-hint-shape).                   |
| `--image PNG`     | Path to an image of what the person saw.                                                   |

Choose what to print:

| Option              | Prints                                                                                 |
| ------------------- | -------------------------------------------------------------------------------------- |
| `--format brief`    | The brief. The default.                                                                |
| `--format dataflow` | Every cell upstream.                                                                   |
| `--format history`  | Earlier requests on these cells. Add `--all` for the whole notebook.                   |
| `--format text`     | The code of the selected cells and those upstream.                                     |
| `--format json`     | The [cut](../api#evaluation-cut) behind the brief.                                     |
| `--policy FILE`     | The brief under a JSON [policy](../api#evaluation-policy), such as `{"budget": 2000}`. |
| `--record PATH`     | The same, with the record at `PATH`.                                                   |

The command exits with `2` when it cannot read the notebook, the record, the
policy or the selection.

## `check`

Run the [record checks](./checks#request-record) on one or more notebooks, for
example in CI:

```bash
marimo-lens check analysis.py
```

```text
analysis.py: LR001 unreadable-record-line [warning] The record holds 1 line Lens cannot read: a fragment of an interrupted write, an edit by hand, or a schema it does not read.
```

Add `--json` for one JSON object per line. The command exits with `0` when there
are no warnings, `1` when there are, and `2` when it cannot read a notebook.
