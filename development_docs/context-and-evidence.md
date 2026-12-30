# Context and evidence

`_facade.py` exposes the reads shared by a live Lens and a file Lens.
Choose the read by what the caller needs to know.

| Read                | Consumer and boundary                                                                    |
| ------------------- | ---------------------------------------------------------------------------------------- |
| `requests`, `marks` | Detached open requests or all open marks, including agent marks                          |
| `brief()`           | An agent starting work on a live request, or a reader inspecting a file                  |
| `evaluation.cut()`  | A caller saving the facts behind a brief for replay                                      |
| `dataflow()`        | A reader tracing upstream cells and outside readers, up to 16,000 characters             |
| `history()`         | A reader checking [recorded changes](request-record.md#record-status) and their reach    |
| `text()`            | A reader needing code and control values outside notebook tools, up to 64,000 characters |

## Reads

`OpenRequests` in `_core/context/build.py` combines the current selection
state with chat requests and ledger order. The newest chat is current
when it opened after the active selection or there is no active selection.
Use that order even when timestamps tie. A selection request carries a
mark, including image bytes for `available` and `outdated` snapshots.
Cell etags come from the opening baseline.

The session gathers a request, notebook snapshot, matching history,
marks, checks and other open requests together. External evidence reads
run outside the runtime lock against the captured cells. They can finish
after focus changes. Keep their results attached to the original request.

## Runtime snapshot

`_adapters/marimo_kernel/reads.py` and `snapshot.py` isolate marimo's
graph and descriptors. A followed document can contain edits that the
kernel has never compiled. Prefer the host's analysis when the document
etag matches and the analysis covers every cell. Missing parent references
invalidate parent lists while retaining definitions and references.

When analysis is unavailable, use compiled names only for matching
code. Reuse kernel parents only if differences anywhere in the notebook
cannot change bindings. An edit defining a name can change another
cell's parents. Track `names_known` and `parents_known` separately.
Walk cycles once. The bounded snapshot prioritizes requested cells and
their upstream closure, then other cells in notebook order.

`WithheldCell` represents a source the host withheld. Never substitute
kernel code. An incomplete snapshot cannot establish that a missing
cell was deleted. An unreadable runtime yields an unavailable snapshot
with a bounded reason.

For execution evidence, `_adapters/marimo_host/results.py` follows
the latest completed executions and compares the variable revisions
they read with current bindings and updates. Changed inputs can make
downstream results stale. Missing evidence and cycles can leave freshness
unknown. A current graph alone cannot prove that an output has rerun.

## Brief

[`marimo_lens.evaluation`](../packages/marimo-lens/src/marimo_lens/evaluation.py)
exposes `cut(lens, request=None)`, `Cut`, `BriefSection`, `Policy` and
`render_brief()`. With no current request, the default cut is `None`.
Reading a cut, a file brief or a dataflow leaves work status unchanged.
Only the live brief and opening a chat start [work](agent-integration.md#attention).

`gather()` in `_core/context/cut.py` returns JSON-safe data. Traced
cells have state. Other named cells can be outside readers, possible
in-place mutators, DOM sources, or cells referenced by earlier changes,
marks and external evidence. For a step, `parents: []` means known roots
and `parents: null` stops the walk at unknown inputs. Skip outside
readers of imports-only cells to avoid listing most of the notebook.
`coverage` reports whether the earlier request history was complete,
partial or unreadable. `reader` selects live, file or command-line
instructions for fetching more.

Rendering uses the cut alone. `Policy.sections` orders the sections and
`budget` defaults to 4,000 characters. Reserve room for the title,
note and follow-up calls. Fit whole sections by priority, starting
with the trace, earlier requests and rule. When the rule follows the
earlier requests, fit them together. Include an omission notice if it
fits. Even a budget too small for the header still bounds the result.

Add sections in `_core/context/sections/` and update the registry,
`BriefSection` and rendering priority. Replay the saved cuts in
[tests/briefs](../packages/marimo-lens/tests/briefs/) with
`test_brief_sections.py`. Verify that a JSON round trip under the same
policy reproduces the brief and that another policy can reuse the cut.

## Intent sources

`GitHistory` in `_adapters/git/history.py` maps notebook function bodies
to [Git blame](https://git-scm.com/docs/git-blame) ranges. With a clean
file, `git log -L` can also find commits whose lines have since been
replaced. A `Lens-Request:` trailer links a commit to a request.
Prioritize the requested cells when history traversal is bounded.

Cache an [intent source](ports.md#intentsource) by revision and inputs.
A failing source leaves the record usable. `history(target, evidence=True)`
interleaves evidence rows with recorded events. `dataflow()` skips
external lookups.

## Standalone text

`_core/context/text.py` renders relevant controls, requests, targets and
source. Reserve room for producing cells before allocating space to
ancestors. Report truncation and unknown graph edges. Image bytes and
record history remain separate.

`_adapters/marimo_kernel/controls.py` reads relevant controls. Show
native scalar values or sequences with complete metadata. Redact
passwords and keep composite values opaque. Include widget identity
without synchronized state. Descriptor access can run notebook code.
Catch failures and distinguish an incomplete inventory from an empty
one. Exercise serialization limits in `_core/notebook/controls.py`.

## Selection images

`planSelectionCapture()` in `@marimo-lens/image-capture` chooses an
overview, crop and optional detail for large or scrolled content.
Notebook captures stay within the output. A small page target can
include a declared context or a surrounding block up to a clipping
boundary. Translate the anchor into capture coordinates for drawing
only. Exclude Lens UI and draw the selection and label. `capturedAt`
records the start of capture. See [image retention](selection-state.md#edit-and-activate).

## Cell-output images

`cell_image()` requests a fresh output with marks and a ruler showing
fractions of the full output. Each Lens has one `OutputCaptureSlot`.
The first call starts [capture](protocol.md#output-capture) and raises
`capture_pending`. marimo delivers the browser's answer between kernel
calls. Retry with the same cell and view. Another pending cell gives
`capture_busy`. Reading a terminal result releases the slot, so PNG
bytes are consumed once.

## Notebook files

`_compose/files.py` adapts `NotebookFile` to the same reads. marimo
loads cells with positional IDs. The file reader supplies source lines
and accepts saved execution state only when marimo's session cache
matches cell code hashes and script metadata. Check disabled cells
independently. File reads have no live controls.

`files.resolve()` opens the request against the before file and reloads
the after file using marimo's cell similarity matching before resolution.
Exercise both paths in `test_files.py`, including edits that move cells,
stale session files and withheld evidence on the live side.
