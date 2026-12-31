# Protocol

Python and browser views exchange validated messages over the
[AnyWidget](https://anywidget.dev/) custom-message channel. Both ends
require **version 35**. Change the [TypeScript contracts](../packages/protocol/src/contracts/)
and [Python adapter](../packages/marimo-lens/src/marimo_lens/_adapters/anywidget/)
together.

## Envelopes

Every message names its `protocol` and `version`. Ignore unrelated
messages on the widget channel. Reject malformed Lens payloads before
dispatch.

| Protocol               | Fields and direction                                                                                            |
| ---------------------- | --------------------------------------------------------------------------------------------------------------- |
| `marimo-lens.command`  | `type`, `requestId` and `payload`. The browser issues commands except for `output.capture`, which Python sends. |
| `marimo-lens.response` | The same `requestId`, `ok`, `revision` and `payload`. Failures include `error.code` and `error.message`.        |
| `marimo-lens.event`    | `type` and event-specific data. Neither end waits for a reply.                                                  |

The envelope's `requestId` correlates a command with its response. The
`requestId` inside a `standing.set` payload identifies an analyst's
request. Its `opening` identifies one lifetime of that request. For
example, marking the reply to a particular opening read sends this command.

```json
{
  "protocol": "marimo-lens.command",
  "version": 35,
  "type": "request.read",
  "requestId": "command-1",
  "payload": { "opening": "e-4f1c9a2b7d3e6f80" }
}
```

## Traits

Python publishes complete projections. Only `_state` has a selection
revision. A request ID belongs either to a live selection or to the
request list. The browser can build the sheet directly from these two
sources.

### `_state`

[selection.ts](../packages/protocol/src/contracts/selection.ts) defines
`revision`, `nextLabel`, `currentSelectionId` and `selections`. Each
selection contains a target, anchor, description, note, image status and
identity. A person's selection also has an opening. The kernel assigns
authors, comments, read times and previous resolutions. Activation order
and image bytes stay in Python.

A `notebook` target names one cell and optionally text within its output.
A `code` target can carry a line range with its original text. `followLines`
and `follow_lines` share cases for tracking those lines. A `dom` target
names a selector, producing cells and source references. Use the
[document matching rule](browser-and-host.md#documents-iframes-and-shadow-roots)
for live and recorded targets.

### `_requests`

[requests.ts](../packages/protocol/src/contracts/requests.ts) defines an
array ordered by time asked, with unique IDs. Every row carries `id`,
`opening`, `channel`, `openedAt`, `note` within 500 UTF-16 units and
`state`. Selection requests have a `label` and can carry `selection`
with the target, anchor and description needed to reopen. Chat requests
carry neither.

| State     | Additional data                                                                                                          |
| --------- | ------------------------------------------------------------------------------------------------------------------------ |
| `open`    | A live chat or an interrupted selection. The latter has `interrupted: true`, a reopenable selection and optional author. |
| `replied` | `resolvedAt` and optional summary, code evidence, standing, question, `undid`, image metadata and receipt position.      |
| `read`    | Reply fields and `readAt`. Receipt positions belong exclusively to `replied`.                                            |

`receipt` is either `{cellId}`, `{cellId, at: "code"}` or `{target}` for
a DOM target. A reply can appear in the sheet alone. `undid` holds up to
16 references by request ID, with optional label and author. Resolve
a reference against the earlier request's row to find its question.

`code.lost` is `partly` or `all`. When known, `lostBy` gives the time and
kind of loss, `request` with a request reference, `file` or `edit`.
`unknown` and `unreached` each give a count and a reason. A
[question](request-record.md#standing-and-questions) is a separate field.
Image metadata names a digest, dimensions, capture time and `outdated`
flag. Fetch bytes on demand.

Python fits the list within 96,000 bytes. Give live chats (at most 16)
and interrupted selections (up to 100) room first, then unread replies,
then up to 100 read requests. The newest 16 replies awaiting a read can
receive a receipt position. Prefer a DOM target, otherwise the first
pointed cell fed by the change, the first changed cell, then the first
pointed cell in notebook order.

### `_record`

[record.ts](../packages/protocol/src/contracts/record.ts) requires
`{keeps: "notebook", path}` or `{keeps: "session"}`. A notebook path is null before lookup and
while the notebook is unsaved. Otherwise it holds up to 4,096 UTF-16
units, relative to the notebook folder when possible. A
[stop](request-record.md#shared-runtime-state) or rename can change it.

### `_display`

`{schema: "marimo-lens.display/1", lens, editorVisible}` identifies the
widget in marimo's open message. Views of one Lens share `lens` until
close. `editorVisible` is the `editor.visible` setting, for an editor that
mounts the Lens itself. A settings change sends the whole trait again.

### Other traits

- `_selector` supplies the configured DOM selector.
- `_cell_names` maps cell IDs to names. Null means unnamed. A missing
  entry supplies no cell information.
- `_agents` carries messaging availability, connected agents, effective
  recipient, analyst choice, deliveries by request and the pair prompt.
  Deliveries can be `waiting`, `sent` or `failed`. A successful send
  says nothing about whether an agent read the brief.

## Browser commands

[commands.ts](../packages/protocol/src/contracts/commands.ts) defines
the payloads. Every `selection.*` command carries `expectedRevision`.

| Command                                  | Payload and effect                                                                                 |
| ---------------------------------------- | -------------------------------------------------------------------------------------------------- |
| `selection.put`                          | `selection`, `imageAction` and `commit`. Saving the note sets `commit: true` and queues delivery.  |
| `selection.activate`, `selection.delete` | Make `selectionId` current or remove it.                                                           |
| `selection.acknowledge`                  | Mark an agent mark read by `selectionId`.                                                          |
| `selection.reopen`                       | Restore `selectionId` by opening and asking document, including for interrupted selections.        |
| `request.read`                           | Mark the reply to `opening` read.                                                                  |
| `standing.set`                           | Set `standing` on `requestId` and mark its reply read if `opening` still matches the latest reply. |
| `record.stop`                            | Send `{}` to end disk writes for this kernel.                                                      |
| `agent.choose`                           | Pick `agentId` or send null for automatic choice.                                                  |
| `image.get`                              | Fetch a recorded PNG by `sha256`. Verify the digest in the reply.                                  |
| `related.get`                            | Read earlier requests for an open `selectionId`.                                                   |

### Related requests

`related.get` reads the selection's context without starting work. Its
`related` result names the selection, history coverage (`complete`,
`partial` or `unreadable`), up to 16 requests and the count omitted.
Keep the newest matching resolution per request, newest first, for the
same part or the same producer when either lacks a part. Ignore stale
replies if the selection closes or its evidence changes.

## Revisions

Python compares the expected revision under lock. Success advances it
once, except for acknowledging an already read agent mark. The browser
waits for the corresponding trait revision and checks the result. On
`revision_conflict` it can retry at a newer revision if the desired
change is still pending. Before saving an existing note, compare both
the opening and the original note on every attempt. Matching text alone
cannot establish delivery.

A busy kernel can still apply a mutation. Show a wait after two seconds
and keep waiting unless delivery failed or the view closed. When the
revision has advanced past a pending write, reconcile against the model
after the five-second synchronization window. Reads time out after 20
seconds. Python API callers must reassess conflicts themselves.

## Binary buffers

`selection.put` with `imageAction: "replace"` carries one PNG and an
`available` snapshot. `clear` uses `pending` or `failed`. `preserve`
can retain an image as `outdated`. Successful `image.get` and
`output.capture` replies each carry one PNG. Every other message has
zero buffers. Validate counts, dimensions, size and image metadata
before retaining bytes.

## Output capture

A handler sends `output.capture.ready` with a live `viewId` and document
identity. Release or `pagehide` sends `output.capture.unready`. Restoring
a cached page announces the same view again. A page may disappear
silently, so `output.capture.announce` asks handlers to refresh their
readiness. Prefer respondents once any answer. A reply also proves
liveness, even when it reports a capture failure.

Python addresses `output.capture` to one view and one `outputCellId`.
Only that view answers. Correlate request, view, cell, `image:<request-id>`
and buffer. The browser has 15 seconds to rasterize before the kernel's
20-second mailbox deadline. A silent timeout lowers that view's priority
for the next attempt. See [cell images](context-and-evidence.md#cell-output-images)
and the `ViewChoice` model.

## Attention events

[events.ts](../packages/protocol/src/contracts/events.ts) defines
`attention.activity.start` and `attention.activity.stop` with the
opening as `activityId`. A start can omit the address. A stop cancels
the matching queued or visible work. `attention.reveal` carries an ID,
1 to 16 steps and optional duration. `attention.trail.stop` names the
Trail to end.

An address identifies a cell or includes a selection ID, label, target
and revision. Preserve event order while waiting for the revision.
Use the address's target for a reveal even after resolution. Work on a
selection requires its opening to remain live.

## Change the protocol

Update schemas, codec, constructors and handlers on both sides. Exercise
the TypeScript parsers and Python transport parity tests with valid and
invalid envelopes, then test the consumer through the built widget.
Bump the version and fixtures together when a bundle could interpret
the same message differently. Run the [package checks](build-and-distribution.md).
