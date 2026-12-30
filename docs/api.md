---
title: Python API
description: Mount Lens, configure the notebook, and read and resolve requests from marimo code mode.
---

# Python API

Lens appears by itself in the marimo editor. Elsewhere, call
`marimo_lens.mount()` in a cell. An agent reaches the same Lens with
`marimo_lens.connect()`, in each call.

```python
import marimo._code_mode as cm
import marimo_lens
from marimo_lens import evaluation, files

lens = marimo_lens.connect()
print(lens.brief("S1"))
```

Pass a request as the object, its label or its ID. Where a call takes a cell, a
string is a cell ID. In the examples, `ctx` comes from
`async with cm.get_context() as ctx`, and `cut` from `evaluation.cut(lens, "S1")`.

## Settings

Set these in the nearest `pyproject.toml`, or in the notebook's
[script metadata](https://peps.python.org/pep-0723/), which takes precedence:

```toml
[tool.marimo-lens]
record = "session"
dom_selector = "#report"
policy = { sections = ["trace", "earlier"], budget = 2000 }
```

| Key              | Default      | Effect                                                                                                                                 |
| ---------------- | ------------ | -------------------------------------------------------------------------------------------------------------------------------------- |
| `autoload`       | `true`       | Mount when a cell imports marimo in a live editor.                                                                                     |
| `editor.visible` | `true`       | Display the mounted Lens below the import cell. An explicit `mount()` still displays it when hidden.                                   |
| `record`         | `"notebook"` | Write the [record](./reference/record) beside the notebook in a live editor. `"session"` keeps it in memory, as other modes always do. |
| `record_images`  | `true`       | Keep the annotated PNG of each resolved selection.                                                                                     |
| `dom_selector`   | unset        | Add [custom targets](./custom-targets) matching this CSS selector.                                                                     |
| `policy`         | `Policy()`   | Set [sections and character budget](#evaluation-policy) for the brief.                                                                 |

Rerun the cell that imports marimo to apply a change. To write the record again
after `"session"`, restart the kernel.

<!--@include: ../apps/docs/.vitepress/cache/api.md-->
