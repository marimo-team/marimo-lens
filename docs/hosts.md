---
title: Lens in your own page
description: Show a running notebook's Lens in a report, dashboard or app of your own, and link its elements to cells.
---

# Lens in your own page

If you render a notebook's outputs in a page of your own, you can show its Lens
there too. People select what your page shows, and requests are shared with the
marimo editor.

Your page needs to be a client of marimo's
[host protocol](https://github.com/marimo-team/marimo/blob/main/protocols/host/spec.md)
that can render marimo widgets.

## Find the Lens

marimo sends a `model-lifecycle` message when a widget opens. Lens is the one
whose state has `_display` with the schema `marimo-lens.display/1`. Keep its
model ID until it closes:

```js
let lens = null;

function onNotification({ op, model_id, message }) {
  if (op !== "model-lifecycle") return;
  if (message.method === "open") {
    const schema = message.state._display?.schema;
    if (schema === "marimo-lens.display/1") lens = model_id;
  } else if (message.method === "close" && model_id === lens) {
    lens = null;
  }
}
```

Subscribe over a WebSocket with `kinds=runtime,marimo` to also receive the
widgets that are already open. The server-sent events snapshot leaves them out.

`_display` also carries `editorVisible`, the `editor.visible`
[setting](./api#settings). marimo's own editor shows its Lens when it is `true`.
Your page can mount the Lens either way. When the setting changes, marimo sends a
`model-lifecycle` message with `method: "update"` and the new `_display` in its
`state`.

## Mount it

Render marimo's widget element in the same document as the outputs. Attribute
values are JSON, so the model ID keeps its quotes:

```html
<div data-marimo-lens-view="report">
  <marimo-anywidget
    data-initial-value="{}"
    data-model-id='"3f0c9a5e1d7b4c2f8a60"'
  ></marimo-anywidget>
</div>
```

Give the page a `data-marimo-lens-view` name that stays the same across reloads,
so selections find their way back. Keep the widget mounted while cells run.

To hide the bar in marimo's own editor, set this in `pyproject.toml`:

```toml
[tool.marimo-lens.editor]
visible = false
```

## Link elements to cells

| Your element shows          | Set                                                                    |
| --------------------------- | ---------------------------------------------------------------------- |
| A cell's whole output       | `data-marimo-lens-output-cell-id`                                      |
| One value of a cell         | `data-marimo-lens-cell-id` and `data-marimo-lens-selector`             |
| Something drawn from values | `data-marimo-lens-inputs`, with the IDs of the elements for the values |
| Text of the page itself     | `data-marimo-lens-target`                                              |

```html
<main>
  <div data-marimo-lens-output-cell-id="PKri">…</div>
  <strong
    id="orders"
    data-marimo-lens-cell-id="Hbol"
    data-marimo-lens-selector="summary.orders"
    data-marimo-lens-label="Orders"
  >
    510
  </strong>
  <figure id="share" data-marimo-lens-inputs="orders">…</figure>
  <p id="method" data-marimo-lens-target>Counts gross orders.</p>
</main>
```

Give each element a unique `id` that stays the same, except for whole outputs.
Set `aria-busy="true"` while an element renders. See
[HTML attributes](./reference/attributes) for the rest.

## Handle reloads and closing

- When the model closes or the kernel restarts, drop the ID and wait for the next
  one.
- Send widget messages with `keepalive`, and send the last one from `pagehide`,
  so that Lens notices when a page closes.
- When several pages are open, an agent passes `view=` to mark a place in one.

## Decide who sees it

Anyone who can use Lens can send requests to a connected agent, which can change
the notebook. Lens records them all under the name of the person who runs the
kernel. Show it only to people you would let edit the notebook.

The output of the cell that imports marimo contains the Lens widget. If you show
that cell without the model, hide its `<marimo-anywidget>`.
