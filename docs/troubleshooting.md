---
title: Troubleshooting
description: Fix a missing Lens button, an agent that receives nothing, unavailable targets and images, and gaps in the record.
---

# Troubleshooting

## The Lens button is missing

Run the cell that imports marimo. Lens appears after it.

If only the setup cell imports marimo, end another cell with
`marimo_lens.mount()`, because marimo shows no output for the setup cell.

If the button is still missing, check that `autoload` and `editor.visible` are on
in your [settings](./api#settings).

## My agent receives nothing

Hover over the list icon beside **Select** to see which agent is connected. If
there is none, [pair your agent](./agent-connection) again.

With several agents, pick one under **Send to**. Behind a proxy or a tailnet
name, give the agent the [local address](./agent-connection#connect-behind-a-proxy).

## My agent cannot find Lens

Check that the notebook's environment has `marimo-lens`:

```python
import marimo_lens

print(marimo_lens.__version__)
```

If `connect()` raises `lens_unavailable`, run the cell that imports marimo.

## Target unavailable

The output you selected is not on the page. Run its cell, or open the page that
shows it. For a [custom target](./custom-targets#make-a-part-selectable), check
that its `id` is unique and stayed the same.

## Image unavailable

Keep the output in view until Lens has captured it, then move the selection to
try again. Content from another website can block the image unless it allows
[cross-origin requests](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CORS).
Your agent still receives the note and the cells.

## The record is missing changes

Lens follows edits only in `marimo edit`, on a saved notebook. Apps and notebooks
in the browser keep requests in memory.

If you pressed **Stop writing**, restart the kernel to record again.

## Something else

[Errors and limits](./reference/errors) lists every error code with its fix. If
yours is not there, [open an issue](https://github.com/marimo-team/marimo-lens/issues).
