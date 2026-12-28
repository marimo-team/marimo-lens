# Selection state

`SelectionState` in [_core/selection/state.py](../packages/marimo-lens/src/marimo_lens/_core/selection/state.py)
holds the open marks, revision, next label, activation order and current
selection ID. Each record pairs a selection with optional image bytes.
Only a person's selection opens a request. Chat requests live directly
in the runtime ledger.

## Create a selection

1. The analyst points at a [target](browser-and-host.md) and the browser
   opens a note editor. It starts image capture while the drawing is local.
   Canceling at this point leaves nothing in the kernel.
2. **Done** submits the note in one `selection.put` with `commit: true`.
   An unfinished capture sets `snapshot.status` to `pending`. A subsequent
   put can supply the image.
3. Python catches up with the notebook before opening the request.
   It validates the candidate state, assigns a label and settles earlier
   edits. The session commits the new state, synchronizes the ledger and
   publishes `_state`. Saving the note records the request and queues
   [delivery](agent-integration.md#delivery).
4. The runtime gives the request an `opening` and a baseline. Subsequent
   edits to the same selection keep both. Runtime labels advance across
   Lens instances and start beyond the labels the record already holds.

## Edit and activate

A selection keeps its ID, label, creation time, target and captured
description. A note edit retains the image. Moving an anchor or changing
the DOM hint marks retained bytes `outdated`. A failed replacement leaves
that evidence available. A missing surface can reattach when the target
renders again.

Activation moves a person's selection to the end of the activation order.
Opening or editing it can activate it. Removing the current one promotes
the most recently activated survivor. Image updates alone leave the
current selection alone. Deletion releases the image and closes a
recorded opening. It never recycles the label.

A rejected transition leaves the aggregate unchanged. Publication can
fail after commit, so the next publication sends the complete state.
[Revision checks](protocol.md#revisions) protect retries. Take the widget
lock before the runtime lock when both are needed.

## Agent marks and comments

Python assigns the author and retains comments, read time and previous
resolution across puts. `Lens.mark()` creates an agent mark with a
pending image and a label from the same sequence. It stays out of the
ledger and activation order. Matching author, target and anchor identify
a duplicate. Add a comment to that mark or remove it before moving it.

Eligible views race to settle a mark's image and placement. The first
image wins. A failed lookup can still receive an image if the target
text appears. An unplaced mark can trigger `LV004` and prevent a reveal
of that cell. **Mark read** sends `selection.acknowledge`, records the
first read time and hides the mark. It stays in `lens.marks` until
removed. `unmark()` refuses a person's selection.

## Resolve

`resolve()` accepts requests, labels and IDs. A detached request stands
for the selection its caller saw. A name stands for the snapshot saved
when its brief was read, excluding PNG bytes. A change to its opening,
note, target, anchor or DOM hint requires reassessment. Independent edits
to another selection and new comments leave it valid.

Validate the batch and its summary before closing any request. The
[journal](request-record.md#journals) must accept the resolutions first.
On `record_full` all requests stay open. A successful batch removes its
selections together, frees their images and publishes the surviving
state. The reply belongs in [`_requests`](protocol.md#_requests).

## Reopen

`selection.reopen` names a recorded selection and its exact opening.
Check the asking document and match the recorded cells to the current
notebook. Restore the ID, label, note, anchor, part identities and
description. Capture a fresh image against the new document. A new
opening has its own timestamp and baseline. A previous reply can supply
`previousResolution`. A late agent message for the old opening cannot
resolve the new one.

## Admission

Check compact state size including opening IDs, per-field bounds,
canonical labels and geometry, and separate image budgets before commit.
The state holds up to 64 marks in 56,000 bytes. Agent writes leave
16,000 bytes for the analyst, allow at most 32 agent marks and append up
to 32 comments per mark. Exercise the [limits](../docs/reference/errors.md)
with multibyte text, replacement images and concurrent mutations.
