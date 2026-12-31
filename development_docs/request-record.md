# Request record

When S1 asks to exclude refunds, Lens records the note and the opening.
The agent's reply records the code changes against that opening's
baseline. If another edit puts refunds back, Lens can show where the
change was lost and ask whether S1 is still wanted. Only a person can
answer. Reading a reply leaves that decision open.

## Following the notebook

`LensRuntime.take()` in [_core/services/runtime.py](../packages/marimo-lens/src/marimo_lens/_core/services/runtime.py)
compares each accepted [stream document](ports.md#notebookstream) with
the preceding one. An opening holds the document available when it
started. A resolution uses the difference against that baseline. If Lens
cannot follow a document, it records the reason and cannot attribute
code changes to the request.

Before opening or resolving a request, `catch_up()` reads the host
outside the runtime lock. A kernel edit can reach the host before its
echo reaches Lens. Give the connected stream up to two seconds to
deliver the read's version with its cause. Otherwise take the direct
observation if the connection still permits it.

`_core/services/continuity.py` orders observations within a stream. A
direct read during a disconnect can supply a baseline. An older reset
from the same stream cannot displace that read. A restart breaks version
ordering. Only a reset restores live attribution.

The net difference across a gap becomes a separate edit with no actor,
run or serving requests. A gap may overwrite a cell an open request
already changed. Preserve the preceding change once with the requests
it served, then exclude the gap's version from their future changes.
This prevents a request from claiming edits made while disconnected.

### Who made a change

`_cause()` in `_adapters/marimo_host/stream.py` interprets host events.
`RequestLedger.serving()` in `_core/record/requests.py` decides which
open requests count the change.

| Live observation                                                     | Cause                | Requests served                                          |
| -------------------------------------------------------------------- | -------------------- | -------------------------------------------------------- |
| A host request ID is present                                         | Neither run nor file | All open requests                                        |
| No request ID and the document is already saved                      | `from_file=True`     | None                                                     |
| No request ID, unsaved document and an identifiable running code run | `run`                | Briefed openings that trace the cell, as described below |
| Other live change                                                    | Neither run nor file | All open requests                                        |

A code run's change to a cell counts for each briefed opening whose
`OpenRequest.traced` holds the cell. `traced_cells()` in
`_core/context/cut.py` collects the request's cells, those upstream and
those that change their objects when an agent reads the brief. It returns
None when the request names no cell or marimo cannot tell a cell's parents,
and such an opening counts every change. When no briefed opening holds the
cell, such as a cell the run added, all of them count the change. While no
brief was read, all open requests do.

`OpenRequest.briefed` stores the last snapshot an agent briefed.
`open_request()` counts as a read. This snapshot also guards resolution
by name. A browser timer ending cannot change attribution. Closing the
opening ends it.

Two agents that edit a cell upstream of both their requests each get both
edits. An editor change can count for all open requests, and restoring exactly
the saved code can look like a file edit. When an excluded edit touches
a cell the request already changed, a single before and after cannot
separate them. The request keeps that cell. More precise attribution
would require marimo to associate host requests with their attachments
and publish the responsible client identity on document changes,
including changes made inside code runs.

### Edits the record needs

For changes that serve no request, group edits by cause. Keep a cell's
first body and final body. Typing that restores the original drops out.
If a different cause touches a waiting cell, settle its prior changes
first. Run completion, opening or resolving a request and teardown also
settle edits. Autosave alone would split typing into many lines. An
abrupt kernel exit can lose pending edits.

`RecordStore.edit()` keeps changes only to cells holding recorded changes
or cells that received their code in the same group. `HeldChanges`
uses live IDs within the writing kernel. Across kernels it looks for
unambiguous code or matching statements. Empty cells cannot identify
their predecessors. The status engine checks moves before the writer
discards the unrelated code.

Removing a request preserves uncovered edits as an edit line with its
ID in `serving` and closes its recorded opening. When another resolution
has covered a cell, `LensRuntime.cover()` keeps it out of a redundant
edit. At runtime end, preserve outstanding edits and leave the openings
interrupted so another kernel can offer to reopen selections.

## Line schemas

In [_core/record/](../packages/marimo-lens/src/marimo_lens/_core/record/),
`lines.py` validates each line, `build.py` constructs it and `read.py`
groups the results. Each schema has the form `marimo-lens.opened/2`.
Event IDs, `e-` plus 16 hexadecimal digits, distinguish writes. The first
valid copy of an event wins after retries or a merge. Unknown schemas
and invalid records count as skipped lines.

| Event      | What it preserves                                                                                                    |
| ---------- | -------------------------------------------------------------------------------------------------------------------- |
| `opened`   | Request ID, opening, channel, note, author, time, cells and selection evidence when applicable                       |
| `resolved` | Opening, requester, resolver, summary, trace, baseline coverage, changes, concurrent requests and reported reversals |
| `closed`   | An opening that ended without a reply                                                                                |
| `read`     | Who read a reply or an agent mark and when                                                                           |
| `proposal` | An agent's proposed standing and quotation                                                                           |
| `standing` | A person's answer and the standings it supersedes                                                                    |
| `edit`     | Changes outside resolutions, start and end times, serving request IDs, optional run and file actor                   |
| `delivery` | The outcome of one send for one opening                                                                              |

An updated note or position can write another opened line for the same
opening. Use the latest description. Reopening creates a new opening
under the original request ID. A `read` line for a reply references the
resolution event, so it cannot consume the next reply. A mark read
keeps the label, note, author and cells because the mark itself ends
with the session.

The trace names the cells, target, anchor, output, part, description and
optional image metadata. Keep code addresses for matching, and retain
code text for changed cells. Repeated baseline bodies and equivalent
statement sets flag ambiguous cross-kernel matches. Report incomplete
coverage for bounded or missing inputs. The record never embeds PNGs.

### Lines from 0.2

Lens 0.2 wrote one `marimo-lens.record/1` line per resolution, with the
code of its cells inline. `_adapters/files/record_1.py` converts each one
to a `resolved` line in memory and leaves the file as written. Event IDs
are a digest of the line's kernel, request and time, so every read gives
the same ones. 0.2 stored no requester, resolver or read, so `verdict()`
protects the change as someone else's and the reply counts as unread.

### Delivery lines

An [outbox send](agent-integration.md#delivery) keeps the recipient's
marimo ID, the opening carried and either the host message ID or the
error. A batch shares a message ID. Use the opening supplied by the
sender even if a newer one exists when the call returns.

### Actors

`_core/identity.py` builds actors. Compare kind, identity source and ID.
A display name alone cannot join identities across sources. Git identities
use a digest of the normalized email. Other sources include the operating
system login, a supplied name and the connected agent ID. A chat request
belongs to the analyst, the person whose identity the kernel runs under,
unless `open_request(requester=...)` names someone else. An edit's
actor is the notebook file or absent. The recipient of a message and the
agent named by `resolve(author=...)` answer different questions.

## Standing and questions

`standing.py` keeps every person's answer. A new one supersedes all the
current heads, the standings its author saw. The [request row](protocol.md#_requests)
carries at most one question, in this priority order.

1. `disagreement` reports two to eight heads recorded independently, as
   on separate branches. A new answer can supersede them together.
2. `answer` reports the latest unanswered proposal with its value,
   quotation, agent and time. Matching the proposal preserves its ID
   and quote on the standing line.
3. `undone` asks about lost code when no person has answered since
   the loss. When the loss time is unknown, an existing answer suffices.
   Look up the loss in `code.lostBy` when available.

`standing.set` takes `confirmed`, `withdrawn` or null. Null answers
without assigning a standing. An answer marks the reply read. Lens refuses the answer if a newer opening has replied.
A reply naming an earlier request in `undid` can show that earlier
request's question. Answer it with the earlier request's ID and opening.

### The rule for acting

`rule.py` supplies `RULE` to the brief and agent message. `verdict()`
advises on one change. `settle()` checks the proposed resolution against
protected changes and reports refusals to `check()` and `resolve()`.
A protected reversal needs explicit agreement. Mentioning S1 links
requests without granting permission. `undoes=` reports that agreement
and stores the earlier request and cell. An uncertain edit gets `LR010`
with both texts for judgment. An unasked reversal gets `LR008`.

## Shared runtime state

A runtime retains one store across Lens remounts. The editor uses
`FileJournal` for `record = "notebook"`. Other modes and
`record = "session"` use `MemoryJournal`. A file reader gets read-only
access. `record_images = false` excludes selection PNGs from new records.

`record.stop` and changing the setting to `"session"` call
`LensRuntime.stop_writing()`. Enter without the runtime lock. Take the
writer lock first so an in-flight write can finish, then take the runtime
lock and swap journals. The memory journal inherits the read, pending
lines and access to existing images. No queued line can subsequently
reach disk. Restoring notebook recording requires a new kernel.

## Journals

The runtime queues opened, closed, delivery and edit lines under lock.
When the outermost locked block exits, a writer can read, filter and
append outside that lock, then notify watchers. Resolutions require
synchronous acceptance before any request in the batch closes.
[Journal acceptance](ports.md#journal) can succeed in memory while a
file write waits.

### `FileJournal`

For `sales.py`, `_adapters/files/record_file.py` manages these files under
`__marimo__/lens/`.

| File                      | Contents                                               |
| ------------------------- | ------------------------------------------------------ |
| `sales.py.jsonl`          | Requests, replies, reads, standing and proposals       |
| `sales.py.activity.jsonl` | Edits and deliveries                                   |
| `sales.py.codes.jsonl`    | Code texts keyed by content address                    |
| `images/<sha256>.png`     | Annotated selection images                             |
| `.gitattributes`          | `*.jsonl merge=union -text` when Lens creates the file |

Write images and code before referring lines. Validate image digests on
read. A missing image leaves its resolution readable. Refuse symbolic
links and require an exclusive lock for appending. Recheck file identity
under lock so a rename cannot redirect the write. A newline commits a
line. Readers skip an unterminated tail. Writers finish a complete final
object or discard a torn one before appending.

Each file's `Tail` tracks device, inode, offset and the last committed
line. A replacement, truncation or changed checkpoint triggers a fresh
read. The checkpoint checks the last 64 KiB of the line, so an earlier
rewrite can escape detection. A first read beyond 16 MiB takes the
newest 16 MiB and reports partial coverage.

On rename, move each file under lock, copying images and missing lines
before emptying the old file. A failed move retains the old path and
retries. After an ambiguous failure, reread under lock to avoid duplicate
events. Pending writes have room for 256 lines within 64 MiB beyond
the batch being accepted. Exhaustion raises `JournalFull`. A live Lens
reports `record_full` and keeps requests open. A file resolution must
report a failed write to the caller because it cannot rely on a future
session retry.

A memory journal evicts whole older batches when its new lines exceed
1,024 entries or 64 MiB. Shared images and code texts count once. The
journal keeps the newest batch and reports evictions in its health.

## Record status

`_core/record/status/` joins a journal read to a notebook snapshot.
`rows.py` caches that work for history, briefs, checks and the sheet.
Resolve image paths at read time because files can disappear independently
of the notebook.

- `chain.py` follows each changed cell through resolutions, edits,
  unexplained differences and current code. Compare bodies, then
  statements, names and IDs across kernels. Ties can leave the match
  unknown. An incomplete snapshot cannot prove deletion.
- `judge.py` compares normalized statements. A present change retains
  additions and keeps removals absent. Compare prose by sentence,
  reorderings by sequence and comment changes by comments. Distinguish
  removed and rewritten code from edits whose meaning remains unknown.
  Preserve both texts for the latter. Put semantics-preserving
  normalization in `_core/notebook/normal.py`.
- `reach.py` checks whether a present change can affect the requested
  result. Reassignment can shadow a value. Disconnected cells can
  detach the change, and in-place mutation can make its effect unknown.
  A history query's `reach` describes the relationship to the queried
  cells, independently of that effect.

Run `test_record_status.py`, `test_change_edits.py` and
`test_change_effects.py` for matching, attribution and reach. Verify
[diagnostics](../docs/reference/checks.md) both through live `check()`
and the file command. File checks have no open marks to inspect.
