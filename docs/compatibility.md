---
title: Compatibility
description: Supported Python and marimo versions, and what Lens does in the editor, in apps, in the browser and on notebook files.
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
