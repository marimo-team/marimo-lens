# Author selectable output regions

Give an HTML or widget region a name, its units or grouping and a
reference to its rendering code. These attributes describe what the
analyst selected when the page changes after capture.

| Attribute                                               | Meaning                                                                                                            |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `data-marimo-lens-label`                                | Human-readable name, up to 256 UTF-16 units.                                                                       |
| `data-marimo-lens-detail`                               | Context accompanying the name, such as measure, units, grouping, or filter, up to 512 UTF-16 units.                |
| `data-marimo-lens-render-source`                        | JSON with a real project `path` and optional `symbol`, `line`, and `column` locating the rendering code.           |
| `data-marimo-lens-media`                                | JSON naming the file a target shows part of, with `path`, optional `page`, and optional `start` and `end` seconds. |
| `data-marimo-lens-context`                              | Preferred image-context container for a configured DOM target.                                                     |
| `data-marimo-lens-cell-id`, `data-marimo-lens-selector` | A resolved producing cell ID and optional symbolic value selector. Lens does not execute the selector.             |
| `data-marimo-lens-inputs`                               | Space-separated IDs of source elements declaring the region's complete notebook inputs.                            |

Render the region with `mo.Html` or an anywidget. Substitute the real
path and symbol for the rendering reference.

```html
<section
  id="regional-revenue"
  data-marimo-lens-label="Revenue by region"
  data-marimo-lens-detail="Monthly totals in USD by region"
  data-marimo-lens-render-source='{"path":"widgets/revenue.js","symbol":"render"}'
  data-marimo-lens-context
>
  <h3>Revenue by region</h3>
  <p>West, June: $114,000</p>
</section>
```

Labels inside ordinary notebook output can describe the whole output. To make
this region independently selectable, include `#regional-revenue` in the
[configured selector](setup.md#choose-the-mounted-target-scope) and keep its ID unique and stable across renders. For an
anywidget, put these attributes on a light-DOM wrapper. Rendering references
must be on the selected root, even when its content lives in a shadow tree.

Use the host's resolved cell IDs and source records for notebook provenance.
Native notebook targets already identify their producing cell. Custom labels
and file references do not establish notebook inputs. Omit unresolved source
attributes, since invalid input references make a configured target unavailable.

Check the target indicator and `request.mark.description` on a new
selection. The recorded description survives reopening. Metadata edits
affect future selections. See the [custom targets guide](https://marimo-team.github.io/marimo-lens/custom-targets)
for examples and precedence rules.
