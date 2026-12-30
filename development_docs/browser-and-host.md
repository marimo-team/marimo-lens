# Browser and host

The widget locates notebook outputs and configured DOM roots as targets owned
by one browser document. It uses the same resolved surface for selection, availability, and layout
observation. Image capture can include a bounded surrounding region for a small
DOM target.

Python receives validated target records. All
[Document Object Model](https://developer.mozilla.org/en-US/docs/Web/API/Document_Object_Model)
queries, geometry reads, portals, focus, scrolling, and rasterization remain in
the browser packages.

## Notebook output roots

`packages/widget/src/notebook/output-root.ts` maps supported rendered
hosts to exact graph cell IDs.

The current rules recognize:

- Elements with IDs in the `output-<cell-id>` form.
- Elements with `data-marimo-lens-output-cell-id`.
- marimo documentation islands with their cell identity.

`output-root.ts` turns those rules into canonical output lookup and enumeration.
It also tracks the output containing a Lens host so the widget does not make its
own output selectable.

marimo renders no output root for a cell without output. `output-root.ts` then
resolves the document's `cell-<cell-id>` container as that cell's notebook
surface. A cell
with any output root keeps the output as its only surface. The target identity
stays the same, so a stored selection moves between the container and the
output when the output appears or clears. Its normalized anchor is reapplied to
the new surface. Target labels use the cell ID because the container's own
labels name editor controls.

A notebook target records exactly one producing cell ID, the browser-document
identity, and the document pathname.

## View-local picking scopes

`data-marimo-lens-scope` enables broad picking inside an authored subtree. Its
selector groups a clicked descendant into a region, with the nearest rendered
block as fallback. The DOM hint still describes the clicked element. Regions
marked with `data-marimo-lens-target` or `data-marimo-lens-inputs` have equal
priority, with the region nearest the clicked element winning. Both outrank hosts marked
only with `data-marimo-lens-cell-id`. Source targets and native notebook outputs
outrank broad picking. The existing resolver, source validation, document
identity, and bounded evidence own both paths. Broad discovery skips native
output and Lens UI subtrees.

## Configured DOM roots

Light-DOM roots with `data-marimo-lens-target`, `data-marimo-lens-cell-id`,
or `data-marimo-lens-inputs` are selectable by default, as are direct parents of
hidden source elements with `data-marimo-lens-cell-id`. These declarations are owned by
the document and reuse the same target resolver, provenance checks, and lifecycle.
`Lens(dom_selector=...)` adds light-DOM roots that match one CSS selector. A
selector can use normal CSS grouping to identify several roots. The host
integration owns the selector and the meaning of every matched region.

A configured root:

- Must be an `HTMLElement` in the document light DOM.
- Must be visible and distinct from Lens UI or a Lens host.
- Uses a unique authored ID or a generated element-lifetime locator.
- Reads producing cells from declared `data-marimo-lens-cell-id` source elements.
- Reads `data-marimo-lens-selector` as a descriptive value selector, which Lens
  keeps verbatim and never evaluates.
- Resolves `data-marimo-lens-inputs` as a bounded list of unique source element IDs
  in the same document. An explicit region owns its complete input set;
  otherwise Lens collects contained source elements, treating each source as
  opaque. Missing, duplicate, unbound, or chained references are unavailable.
- Skips regions with an `aria-busy="true"` ancestor or on the region itself.
- Stores inferred IDs as a sorted unique set.

Configured roots outrank nested notebook outputs. This makes the host-authored
region the target when a larger application view contains several notebook
renderers.

The exact selector is a locator, not public host policy. Reattachment also
checks that the element still matches the configured selector and has the same
producing cell IDs.

Reattachment requires the same producing cells and symbolic selectors. A value
update stays attached; a different selector from the same cell makes the target
unavailable. The target is revalidated before captured image bytes are committed.

Each `target.sources` entry has `cellId` and `selector`. `selector: null` identifies
a cell output or generic cell-only metadata. Sources are evidence, not permission
to read or mutate the kernel. The transport preserves them in selections,
context, `selection.resolved` events, and History. Document ownership scopes the target, and Python inspects
current notebook graph context separately from the captured image.

Stable element IDs support remountable targets. Unkeyed elements receive an
element-lifetime locator, so replacing or reordering an unrelated sibling cannot
silently redirect a selection.

## Target-picking indicator

`@marimo-lens/protocol` defines `TargetInfo` (`label`, optional `detail`,
`renderSource`, and `media`) and its attribute names. The notebook adapter reads consumer text, source-host references,
and native fallbacks. The selection overlay renders a compact, non-interactive
label attached to the active target, clamped to the viewport. The live indicator exists in the armed workflow. Selection creation snapshots
the same description into the protocol for Python state, `selection.resolved`
events, History, and context.

Consumers such as Studio publish the attributes. Lens's presentation has no
framework or Studio-specific knowledge. The existing layout observer refreshes
labels after metadata changes, scrolling, and resize. Keyboard navigation uses
the same label model for announcements. Selection identity is independent of
consumer display text.

Selection descriptions stay separate from target identity. Hover text combines
the captured detail, render-source reference, and media part with
`target.sources`.
The document locator stays in agent context. The source signature controls reattachment.

## Target resolution

`selection-target.ts` combines notebook and configured target candidates and
derives configured DOM targets and their stable selectors. It uses the event
composed path for pointer targeting and walks across open shadow hosts for
element targeting.

`target-surface.ts` defines the located `TargetSurface`, which contains:

- A validated target record.
- Its current `HTMLElement`.
- A stable serialized key for browser reconciliation.

`document-identity.ts` owns the document rule. A stored target belongs to a
document only when both its opaque document ID and pathname match. The pathname comes from `document.location.pathname`. Query and
fragment changes do not create a new stored path. Replacing the browser document
creates a new opaque ID even when the pathname remains the same.

A target can remain stored while no surface is found. The UI reports that the
target is unavailable and reattaches it when the matching surface returns.

## Documents, iframes, and shadow roots

The widget derives its document and window from the AnyWidget host element's
`ownerDocument`. It never assumes the ambient top-level `window` or `document`.

Gesture targeting observes:

- The owning document.
- Same-origin iframe documents inside active target trees.
- Open shadow roots reachable inside target trees.

The observer refreshes when relevant attributes, children, frames, or open
shadow trees change. During a selection gesture it coordinates pointer and
touch-action locks across the active surfaces.

Closed shadow roots are outside Lens inspection. Cross-origin iframe documents
remain opaque browser boundaries. While selection mode is active, an
inaccessible frame becomes a pointer boundary so its enclosing target can still
receive the gesture. The frame cannot supply DOM or raster content and can make
selection-image capture fail.

## `NotebookDomAdapter`

`NotebookDomAdapter` owns browser operations that depend on a particular
document:

- Canonical output and target lookup.
- Document and window access.
- Portal creation.
- Focus restoration.
- Viewport and nested scroll calculations.
- Layout and output-tree observation.
- Target activity and reveal positioning.
- Paint scheduling for capture.

One shared layout subscription coordinates document scroll, nested scroll,
window resize, output resize, target resize, and output-tree changes. Anchored
surfaces use that subscription for placement and viewport clamping.
The adapter tracks content revisions per target so markers can reuse hit-test
attachments during unrelated updates. Scrolling still reprojects each anchor,
and target content or size changes refresh its attachment. Availability snapshots
remain stable while the available selection IDs are unchanged.

The target map and the scan for iframes and shadow roots rebuild only when a
mutation can change them: an added or removed subtree that holds an output, a
target, a scope, an outputless cell, a custom target, an iframe, or an open
shadow root. Editor keystrokes and streamed output rows only schedule a layout
pass, so their cost stays independent of page size. Whole-tree scans walk
elements with a `TreeWalker` through `descendantElements()` in
`notebook/open-tree.ts`.

Keep target discovery in `notebook/selection-target.ts`, canonical output
discovery in `notebook/output-root*.ts`, and document operations in
`notebook-dom.ts`. A feature should not bypass these paths with an unrelated
query or ambient global.

## UI style isolation

The active UI lives in an open shadow root under Marimo's `#App` pane, or under
the owning document body outside Marimo.
Typed StyleX modules own component styles, variants, media queries, and theme
tokens. The extracted stylesheet resets inherited typography and sets the color
scheme. Lens consumes Marimo's Slate palette, `--yellow-11` for undone changes,
and `--link` for links, with local light and dark defaults. `LensViewOwner` observes theme changes on the body and document element
and shares the theme with the portal and error boundary.
Document-level keyboard handling reads composed event paths, and focus restoration
uses the explicitly registered UI root and follows its active element.
`createLensSurface()` owns the host, shared document styles,
and disposal. The portal registers that root with `NotebookDomAdapter`, which
mounts the host.
`LensDock` owns one positioned panel for the Requests sheet or a transient
notice. `RequestSheet` shows open selections and open chat requests under
**Open**, and History under **History**. When `_history` is null, it renders
the Open tab alone, and the dock's accessible names leave out the History
count, as in `Requests, 1 open`. `widget.css` contains the host reset and
panel geometry driven by `useDockPosition`. The Requests sheet owns scrolling
for its notice and lists.

In a Marimo editor, the adapter resolves the `#App` pane through the AnyWidget
host's composed ancestor tree and mounts the portal host inside it, as Marimo
does for editor tooltips. `#App` is a `z-index: 1` stacking context, so dialogs,
menus, toasts, and positioned chrome paint above Lens. Inside it, the host
defaults to `z-index: 60`: above notebook and cell affordances, which reach
`z-index: 30`, and persistent pane controls at `z-index: 50`, and below pane
alerts, editor tooltips, and the floating outline. The adapter also clips the
Lens root inside the host to the visible pane, which keeps Lens out of sidebars,
the developer panel, and the footer that `#App` overlaps. The clip is computed
from pane bounds alone, so it holds before the shadow stylesheet lays out the
host. Anchored surfaces, labels, the dock, reveal visibility, and attention
framing use the same pane bounds.

Lens UI for a target outside `#App`, such as `mo.sidebar` content, is clipped or
covered by that chrome. When an output enters fullscreen, the adapter moves the
existing Lens host into that output in the browser top layer and uses its visible
bounds. Only targets inside the fullscreen surface are available for selection
and attention. Point and region selections, notes, and selection images retain
the original cell target. On exit, the host returns to the pane and its clipping
resumes. Marimo's PNG export skips the `print:hidden` host,
and a print rule in the host stylesheet hides Lens.

Outside Marimo, the portal stays under the document body, uses the visual
viewport, and defaults to `z-index: 35`. An embedding page can set
`--marimo-lens-z-index` when its overlay scale uses different bands; the
explicit value applies inside and outside a Marimo pane. Lens components use
local z-index values inside the host stacking context.

The note editor is a non-modal dialog, because the browser top layer would paint
it above Marimo dialogs. Escape closes it from Lens UI and stays with notebook
controls elsewhere.

`useDockPosition` observes the visible intersection of the portal host with
its embedding page. This keeps the dock inside VS Code's notebook pane, whose
output webview can be much taller than the pane. The host stays unclipped
because Chrome includes a target's own `clip-path` in the intersection
rectangle. The observer reports every 0.1% change in the visible fraction, so
the dock follows a page that scrolls a partly visible notebook. A translation
that keeps the visible fraction constant crosses no threshold, so the viewport
adapter re-observes on VS Code's `view-scroll` messages and on window resizes.

## Browser view ownership

One Python `Lens` model can have several AnyWidget browser views. The first Lens
view registered in a document owns selection interaction, portals, global
styles, output capture, and transient presentation. Later views in that document
render nothing.

Each view reads the Lens's synchronized `_lens_id`. A later view of the owning
Lens stays quiet, which lets a host preview render the notebook's Lens again. A
later view of another Lens logs one console warning that names
`marimo_lens.agent.connect()`.

The registry is stored on the owning `Document` through a global symbol. This
lets separate AnyWidget module instances coordinate. The Lens whose host comes
first in document order owns the document, comparing hosts across open shadow
roots, so a Lens whose cell reruns reclaims the dock. Among that Lens's views,
the first registered owns. When the owner view tears down, ownership is
published again. Another document has an
independent registry and owner.

Browser readiness follows the interaction owner. The owner mounts the output
capture handler and sends ready or unready events as that handler connects or
releases. Views that do not own the document mount no capture handler. Python
considers the Lens mounted in the current marimo runtime while at least one
document's interaction owner remains ready.

## Selection interaction

Selection is a one-shot workflow. The dock can arm it through its button or the
`Option/Alt+L` shortcut. Pointer input creates a point for a click and a
normalized rectangle for a drag. Keyboard input can move between target roots
and create a centered point.

The browser reducer owns temporary gesture, note-edit, list, focus, announcement,
and mutation presentation state. Revisioned selection actions own requests to
Python and reconcile the resulting synchronized state.

Escape closes the most local active interaction first. Note editing, list
presentation, and armed selection therefore release in a predictable order.

## Target attention

Activity and reveal share one `TargetAttentionController`.

- A selection address finds its trusted target from synchronized state on
  every layout change.
- A cell address targets the rendered cell when present and falls back to its
  canonical output.
- Activity keeps the current scroll position for a visible target.
- Activity frames an offscreen or near-top target and can correct the frame
  after target growth.
- An unsuccessful frame settles to a quiet dock notice.
- Reveal replaces the current presentation, scrolls once, holds for the
  supplied duration, and exits.
- Labels appear above the target at its top-right edge and have accessible
  announcement equivalents.

An owning document ignores attention for another document. A temporarily
unavailable target produces a bounded notice in its own document and can
reattach when the surface returns.

Selection-addressed events wait until synchronized state reaches their address
revision. The browser preserves event order across coalesced model updates and
can use a later state revision while the same immutable selection target remains
open. Resolution events follow the same document boundary. Once `_state`
reaches the event's revision, each document presents a receipt containing the
resolved targets it owns, read from the event's own `target` fields. Clicking
the receipt opens History when the Lens shows History. Otherwise the receipt
reads `Dismiss receipt for S1` and the click dismisses it.

## Rasterization and the `html-to-image` patch

`@marimo-lens/image-capture` uses
[`html-to-image@1.11.13`](https://github.com/bubkoo/html-to-image) to clone and rasterize
DOM content. The repository applies
`patches/html-to-image@1.11.13.patch` through `pnpm-workspace.yaml`.

The patch is part of the capture contract. It preserves:

- DOM constructor checks in the node's owning realm.
- Owner-document element, canvas, style, image, and serializer creation.
- Same-origin iframe body cloning exactly once.
- Relative resource resolution against each iframe document's base URL.
- Nested same-origin iframe resources.
- Open-shadow content.
- Live scroll viewport geometry.
- Hidden-document capture that cannot wait on suspended animation frames.
- Cross-realm cancellation and decode failures.

Before changing the `html-to-image` version or patch:

1. Read the upstream source for every patched module.
2. Rebase the patch against the selected exact version.
3. Run the dedicated patch tests in
   `packages/image-capture/tests/evidence/html-to-image-patch.test.ts`.
4. Run the remaining image-capture tests.
5. Rebuild the Python widget resources.
6. Capture normal output, scrolled output, same-origin iframe output, open
   shadow content, and a cross-origin failure in a real browser.
7. Run `vp run package` to prove the patched dependency reaches the distribution
   build.

Do not remove the patch because jsdom tests pass against one ambient document.
The owner-realm and iframe cases are the compatibility contract.

## Host adapter seams

| Capability                                | Seam                                                                 |
| ----------------------------------------- | -------------------------------------------------------------------- |
| marimo graph and cell status              | `packages/marimo-lens/src/marimo_lens/_marimo/snapshot.py`           |
| Native marimo control state               | `packages/marimo-lens/src/marimo_lens/_marimo/controls.py`           |
| Widget-aware Python disposal              | `Lens._bind_comm_close()` in `_widget/lens.py`                       |
| AnyWidget model and messages              | `packages/widget/src/anywidget/`                                     |
| Output-root rules                         | `packages/widget/src/notebook/output-root.ts`                        |
| Document operations and target navigation | `packages/widget/src/notebook/notebook-dom.ts`                       |
| Target construction and reattachment      | `packages/widget/src/notebook/selection-target.ts`                   |
| Document and open-tree interaction        | `packages/widget/src/notebook/interaction-documents.ts`              |
| Target attention                          | `packages/widget/src/transient/target-attention.ts`                  |
| DOM rasterization                         | `packages/image-capture/src/evidence/` and the `html-to-image` patch |
| Browser-to-Python selection requests      | `packages/widget/src/anywidget/client.ts`                            |

Adopt a new native marimo or AnyWidget capability by replacing the narrow seam
that owns it. Preserve target identity, selection state, protocol, and public
Python behavior unless the product contract changes too.

## Browser validation

Widget and image-capture unit tests run in
[jsdom](https://github.com/jsdom/jsdom). They prove state, contracts,
and DOM algorithms, but they do not prove raster pixels, browser layout,
scrolling, responsive placement, or pointer behavior.

Use the real-browser matrix in [Testing](testing.md#real-browser-evidence) after
changing any file covered by this page.
