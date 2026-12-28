---
title: HTML attributes
description: Every data-marimo-lens-* attribute, where it goes, what it means and how Lens matches targets, sources, parts and views.
---

# HTML attributes

Every name on this page starts with `data-marimo-lens-`, so `target` stands for
`data-marimo-lens-target`. [Custom targets](../custom-targets) shows the common
ones at work.

## Targets

| Attribute       | Set it on                | Value                                                                                         |
| --------------- | ------------------------ | --------------------------------------------------------------------------------------------- |
| `target`        | An element               | None. Makes the element selectable on its own.                                                |
| `scope`         | A container              | CSS selector for the elements to select inside it. A click elsewhere picks the nearest block. |
| `label`         | A target or cell output  | Name shown while pointing, up to 256 characters.                                              |
| `detail`        | The element with `label` | Second line under the label, up to 512 characters.                                            |
| `context`       | A target or its ancestor | None. Keeps the captured image inside this element.                                           |
| `render-source` | A target                 | JSON with a `path` and optional `line`, `column` and `symbol` of the code that draws it.      |
| `media`         | A target                 | JSON with a `path` and optional `page`, or `start` and `end` in seconds.                      |

Give each target a unique `id` that stays the same across runs. Labels show as
plain text. Lens passes the paths on as evidence and never opens them.

When targets overlap, a click picks the output of a cell first, then the nearest
`target` or `inputs` element, then the innermost match of `dom_selector`.

## Sources

| Attribute        | Set it on                            | Value                                                            |
| ---------------- | ------------------------------------ | ---------------------------------------------------------------- |
| `output-cell-id` | An element showing a cell's output   | The ID of that cell.                                             |
| `cell-id`        | An element showing a value           | The ID of the cell that defines it. The element can be hidden.   |
| `selector`       | The element with `cell-id`           | The value it shows, such as `summary.revenue`. Never evaluated.  |
| `inputs`         | An element drawn from several values | The `id` of each value's element, separated by spaces, up to 64. |

List every value in `inputs`. If one is missing or appears twice, Lens treats
the element as unavailable. Cell code and dependencies come from the notebook.

## Parts

Name the parts of an output so that Lens can tell whether two requests are about
the same thing:

```html
<figure data-marimo-lens-output="revenue">
  <span data-marimo-lens-part="2012">2012</span>
</figure>
```

| Attribute | Value                                                                   |
| --------- | ----------------------------------------------------------------------- |
| `output`  | Name of one chart or table, when a cell draws several.                  |
| `part`    | Name of a part of it, such as a bar. Repeat it wherever the part shows. |

Two requests on the same names are on the `same-part`, and on different names on
an `other-part`. When only one of them has a name, the relation is `uncertain`.
Without names, Lens compares the values shown.

## Views

Set these on the element that holds the Lens widget, or on `<html>`:

| Attribute | Value                                                                                            |
| --------- | ------------------------------------------------------------------------------------------------ |
| `view`    | A name for this page that stays the same across reloads.                                         |
| `content` | CSS selector for the one element that Lens stays within.                                         |
| `pick`    | CSS selector for targets, in place of the `dom_selector` setting. `*` makes everything a target. |
| `source`  | A name for the notebook, when a page shows several. Set it on each notebook's content too.       |

A page shows one Lens bar. To show one for each notebook, put them in separate
frames. Unmount the widget before you change these attributes.

A selection shows on pages with the same `view` and `source`. Without a `view`,
Lens goes by the page's path.

## Shadow DOM and frames

`dom_selector` matches elements outside shadow roots. Select a web component
through its host element. Lens reads open shadow roots and frames from the same
website inside a target, and cannot see into others.
