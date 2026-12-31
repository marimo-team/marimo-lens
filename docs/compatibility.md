---
title: Compatibility
description: Supported Python and marimo versions, what Lens does in the editor, in apps, in the browser and on notebook files, and how to upgrade from 0.2.
---

# Compatibility

Lens needs Python 3.11 through 3.15 and marimo 0.26.1 or newer.

| Where                                                                                         | Select and trace | Records code changes | Sends to agents |
| --------------------------------------------------------------------------------------------- | ---------------- | -------------------- | --------------- |
| `marimo edit`                                                                                 | Yes              | Yes, once saved      | Yes             |
| `marimo run`                                                                                  | Yes              | No                   | No              |
| marimo in the browser ([Pyodide](https://pyodide.org/))                                       | Yes              | No                   | No              |
| Notebook files, through [Python](./api#notebook-files) or the [command line](./reference/cli) | From the file    | Reads the record     | No              |

Where Lens sends nothing, [ask your agent](./agent-connection#use-an-agent-that-receives-no-messages)
to read the selection.

Lens works in current browsers, with a mouse, a keyboard or touch. It cannot see
inside frames from another website.

The marimo extension for VS Code (0.17.3) does not say which cell an output
belongs to, so use marimo's browser editor to select outputs.

## Upgrade from 0.2

Cells that create Lens the 0.2 way still run. Each name in this table shows a
`FutureWarning` with what to write instead, and version 0.4.0 removes it:

| In 0.2                                                                 | Write instead                                            |
| ---------------------------------------------------------------------- | -------------------------------------------------------- |
| `Lens()`                                                               | [`marimo_lens.mount()`](./api#mount)                     |
| `Lens(dom_selector="#report")`                                         | `dom_selector = "#report"` in [settings](./api#settings) |
| `Lens(record=True)`, `Lens(record=False)`                              | `record = "notebook"`, `record = "session"` in settings  |
| `RecordOptions`, `Record(images=False)`                                | `record_images = false` in settings                      |
| `Record(history=False)`                                                | No replacement. Lens lists resolved requests             |
| `notebook_lens()`                                                      | `marimo_lens.mounted()`                                  |
| `from marimo_lens import Diagnostic`                                   | `from marimo_lens.types import Diagnostic`               |
| `LensContext`, `CellReference` and the other types of `lens.context()` | No replacement. They are `typing.Any` until 0.4.0        |
| `marimo_lens.agent.connect()`                                          | `marimo_lens.connect()`                                  |

In the editor, marimo shows Lens on its own once a cell imports marimo, so you can
delete the old `Lens()` cell. Until you edit or delete it, its arguments take
precedence over your settings.

Lens lists the requests that 0.2 recorded and keeps their lines as written. They
have no author and their replies show as unread, because 0.2 saved neither.

::: warning Lens now writes files by default
In the editor, `Lens()` keeps a record beside the notebook. To keep it in memory,
[set `record = "session"`](./data-and-trust#keep-the-record-private) before you
open the notebook.
:::

Agents need the instructions for the installed version, which
`marimo_lens.skill().body` holds. `lens.context()` and the activity methods raise
an error that names their replacements.
