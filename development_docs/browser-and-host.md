# Browser and host

A target identifies a notebook cell or page element. Its surface is the
element that currently renders it. A selection can outlive its surface,
so resolve the element again after a rerender. Keep document access in
[the widget's notebook adapter](../packages/widget/src/notebook/) and
send validated [target data](protocol.md#_state) to Python.

## View ownership

`LensViewOwner` in `app/lens-view-owner.tsx` elects one interaction owner
per document. A document registry under a global symbol lets separate
[AnyWidget](https://anywidget.dev/) module instances agree. The Lens
whose host comes first in document order wins, including across open
shadow roots. Among views sharing its `_display.lens`, the first
registered owns the dock, portals, capture handler and attention.

Duplicate views remain quiet. A conflicting Lens logs a warning.
Recompute on registration and one microtask after release so siblings
unmounting together cannot briefly take ownership. Bind view and source
keys when ownership changes. A host needing independent docks can give
each its own iframe document.

## Notebook surfaces

The first host determines the document's `NotebookSurface`.
`marimoSurface` knows the app pane, documentation islands, output roots,
editors and notebook controls. `pageSurface` uses the visual viewport.
Both read [declared output and input attributes](../docs/reference/attributes.md).
Exclude an output containing the Lens host.

An element rendering a cell output identifies that output even when it
has other metadata. A notebook mark can use the cell container when
there is no output. For a code target, `marimo-surface.ts` validates the
[CodeMirror](https://codemirror.net/docs/ref/) editor view to read code
and line heights, including lines outside the visible editor. A press
selects the cell's code. A drag selects whole lines. Refresh their
geometry as the editor changes. The gutter label takes presses while
the marker leaves the editor usable.

### Text targets and frames

`output-text.ts` looks for the innermost visible element showing every
word, ignoring case and order. It favors exact matches and skips
containers of several records. Ambiguous or missing text leaves the
mark unavailable. A sort or rerun can restore it. Its image still
captures the whole output.

A point's DOM hint describes the element beneath it. A region uses a
containing element. A table heading or nearby repeated item can clarify
short text. `selection/anchor-frame.ts` keeps an element path and bounds
for placing the anchor within the output. Stored text can recover an
element whose path now shows another row.

## DOM targets

`selection-target.ts` combines notebook, declared and configured
candidates. Choose visible light-DOM roots outside Lens UI. An authored
ID can survive replacement. A generated locator belongs to the element
in a document-owned weak map. Copying markup cannot recreate that binding.

Require each declared input to resolve directly and uniquely. Rebuild
the target before reattachment and before committing a capture. Compare
the matched element's selector, producing cells and symbolic value
selectors. A changed value can stay attached. A different selector
from the same cell changes the target. Treat sources as evidence.
Never execute the symbolic selector.

The captured description can include a label, detail, render source
and media. These explain the target independently of identity. See
[Custom targets](../docs/custom-targets.md) for authoring.

## Documents, iframes, and shadow roots

Read the document and window from the widget host's `ownerDocument`.
`targetBelongsToDocument()` and Python's `document_shows()` share
[identity cases](../packages/widget/src/notebook/document-identity.cases.json)
for selection, reopen, attention, receipt placement and capture.

- A target with no document requires just the keys it names.
- A document-bound target requires matching view and source keys,
  including absent keys. An explicit view key can survive reload.
- Without a view key, a DOM selector needs the same pathname. A target
  naming just a source key also needs that path outside the creating
  page load. Query and fragment changes leave the pathname alone.

Follow pointer paths into open shadow roots and same-origin frames.
Coordinate touch and pointer locks across those trees. A cross-origin
iframe remains opaque. When selection is armed, the enclosing target can
receive the gesture, but Lens cannot inspect the frame or capture its
pixels. Closed shadow roots also hide their contents.

## Layout and content

`NotebookDomAdapter` delegates observation to `NotebookLayout`, which
batches layout and content notifications by frame. On scroll, reread
geometry. On relevant subtree changes, resolve
the affected surfaces through `useTargetTable()`. Markers, sheet rows
and capture share those results. Batch text matches per output.
Rebuild the tree of output roots, scopes and interactive documents
when their membership changes. Streaming rows should not force a full
document scan.

Attach a marker to a nested scroll frame only if its content holds the
whole anchor. Clip against the output and frames. Keep a partly visible
region visible. Use the pane bounds for dock placement, overlays and
attention framing. Moving into fullscreen limits selection to that
output. On exit restore the host to the pane.

## Selection interaction

The dock or Option/Alt+L arms one selection. Preserve text input when
the shortcut types a character. Keyboard navigation can select a
centered point. Touch input distinguishes tapping, holding to draw and
scrolling. Adopt the crosshair stylesheet in the affected trees to
avoid triggering page observers on every pointer move.

The reducer owns unsent drawings and drafts by selection ID. Preserve
text on a refusal and show the reason beside it. Confirm discarding
nonempty drafts. A successful [note save](selection-state.md#create-a-selection)
ends the draft. Announce results through the live region. The dock can
show what to tell the agent or a delayed kernel response.

## Requests

`dock/request-sheet/sheet-rows.ts` keys each row by ID across state
changes. **Now** holds open requests, replies waiting to be read and
requests with a question. It also shows unread agent marks the browser
could place or capture. Put replies and questions first, then order by
time asked within each group. **Earlier** lists read requests without
a question, newest read first. Uncertain code alone leaves a read row
in Earlier. Page the list and move focus beside a departing row.

Keep the analyst's answer attached to the request that asks the question,
including when another reply links to it. Show the same
[answer choices](request-record.md#standing-and-questions) in the row
and receipt. The footer reflects [record storage](protocol.md#_record).

Use the shared StyleX tokens and shadow-root portal for controls. Keep
the sheet, image panel and tooltips within the viewport. Check focus
restoration, keyboard movement, touch actions and reduced motion when
changing transitions.

## Target attention

`transient/target-attention.ts` retains the newest working opening for
up to five minutes. Its row can show **Working** even for a chat with
no cell. A reveal controls the page until it ends. Resume pending work
only if it remains active. Match stops by ID.

An addressed reveal uses the target captured in the event. This lets a
reveal and resolution arrive together. Ignore targets belonging to
another document. A temporarily unavailable surface can show a dock
notice and reattach. Keep visible work in place and frame a reveal once.

## Receipts

`receipts/notebook-receipts/` groups replies by place and uses portals
to render the oldest reply first. A cell receipt sits outside the
output's scroll box. A code receipt follows the visible editor or falls
back to the output. Mark receipt hosts as Lens UI so they stay out of
hit testing, capture and target discovery.

`receipts/target-placement.ts` follows a DOM target or climbs at most
four levels to a parent where a block can follow safely. Respect the
content root, source, render region and document boundary. Leave a
correctly placed host untouched to avoid triggering another placement
pass. Refresh the registry after each pass. The sheet can focus a
visible card or show the reply and actions itself.

## Rasterization and the `html-to-image` patch

`@marimo-lens/image-capture` uses [html-to-image](https://github.com/bubkoo/html-to-image).
The [patch](../patches/html-to-image@1.11.13.patch) keeps constructors
and resources in the node's own realm. It clones same-origin frames
once, resolves nested resources against their own base URLs, and
preserves open shadow content and scroll geometry. Keep cancellation
and decode failures observable even for hidden documents that cannot
wait for animation frames. Follow the [update procedure](dependencies.md#patched-html-to-image)
and verify [browser evidence](testing.md#real-browser-evidence).
