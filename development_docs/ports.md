# Ports

[The core protocols](../packages/marimo-lens/src/marimo_lens/_core/ports.py)
specify what a caller can assume about an adapter. Run its suite in
[tests/contracts](../packages/marimo-lens/tests/contracts/) against each
implementation, including a real host when the provider is marimo.

| Port             | Implementations                                   | Suite        |
| ---------------- | ------------------------------------------------- | ------------ |
| `NotebookStream` | `Follower`, `ScriptedNotebook`                    | `stream.py`  |
| `NotebookReads`  | `KernelReads`, `NotebookFile`, `ScriptedNotebook` | `reads.py`   |
| `Journal`        | `FileJournal`, `MemoryJournal`                    | `journal.py` |
| `IntentSource`   | `GitHistory`                                      | `intent.py`  |
| `AgentMessenger` | `MarimoAgents`, `ScriptedAgents`                  | `agents.py`  |

## `NotebookStream`

The kernel root passes a delivery callback to the follower. It receives
events serially in host order, starting with `Reset` or `Lost`. After
`stop()` returns, delivery has ended.

| Event             | What the consumer learns                                                                           |
| ----------------- | -------------------------------------------------------------------------------------------------- |
| `Reset`           | A complete document at the end of a snapshot or resume. A gap can hide changes and their causes.   |
| `DocumentChanged` | Every cell after a live change, the time and its [cause](request-record.md#who-made-a-change).     |
| `RunCompleted`    | The document with the latest executions and the completion time.                                   |
| `Analyzed`        | Analysis for the same document etag, with unchanged code.                                          |
| `Lost`            | A reason for losing the stream. With `restarted=True`, versions across the break are incomparable. |

### Discover and follow a host

`_adapters/marimo_host/discovery.py` looks for a validated local host
belonging to the kernel process or an ancestor. It matches the real notebook
path in the catalog at `ready`. A bound endpoint supplies the loopback URL
and notebook ID for marimo's pair prompt. The token stays out of that
prompt and the endpoint's representation.

`transport.py` reads marimo's catalog and notebook streams. A cursor lets
the follower resume after the last event. A reset clears it until the next
`ready`. The follower retries broken connections with increasing delays
up to 30 seconds. A notebook 404 invalidates the endpoint and its version
sequence. The follower clears the binding before reporting the restart
so a concurrent read cannot start on the old endpoint.

`Replica` in `stream.py` builds the same document for streaming and
`read_now()`. Neither an initial snapshot nor replay emits intermediate
edits. A malformed required record or a document ordering a missing cell
forces a fresh snapshot. Invalid or mismatched analysis drops graph
evidence. An unknown event still advances the cursor. Withheld cell
source is `None`, distinct from an empty body.

Versions cannot decrease between resets. A direct read can supply a
baseline during a disconnect. It may reach the network, so call it outside
the runtime lock. It returns `None` while following nothing and raises if
it cannot produce a complete document. See [continuity across a gap](request-record.md#following-the-notebook).

## `NotebookReads`

`notebook(cell_ids)` returns detached cell, graph and execution data,
prioritizing the requested cells and their ancestors when space runs
short. `snapshot(output_cell_ids)` also reads controls feeding the named
outputs. `cell_status(cell_id)` checks availability. A runtime read
failure yields `available=False`. Reads leave the notebook unchanged.
[Context and evidence](context-and-evidence.md) describes the consumers.

## `Journal`

`accept()` keeps a batch of lines with the images and code texts they name,
or raises `JournalFull` and keeps none of the batch. Event IDs deduplicate
retries. The journal serializes concurrent writes. `read()` returns the
lines, code texts and health. Repeated reads agree until a write.

`image(digest)` returns retained bytes and `image_path(digest)` a file
when one exists. Either can return `None`. `path` names the file taking
lines, or `None` for memory or a notebook awaiting a file.

`stop()` ends disk writes, including queued writes, and returns the
in-memory journal to use thereafter. It preserves previous lines and
access to retained images. A memory journal returns itself.
[Journal storage](request-record.md#journals) covers recovery and durability.

## `IntentSource`

`items(cells)` returns accounts of who wrote or replaced code, newest
first within each supplied cell. The same cells and `revision()` must
produce the same items. Change the revision whenever a result might
change. An unavailable source returns no items and a null revision.
Keep reads free of mutations. See [Git evidence](context-and-evidence.md#intent-sources).

## `AgentMessenger`

`observe(callback)` reports agents in connection order once known and
on each change. It returns an unsubscribe function. `AgentsUnavailable`
disables messaging independently of notebook following. Address an agent
by ID since names can repeat.

`send(message, to=agent_id)` returns a message ID. An encoded JSON object
over 65,536 bytes raises `ValueError`. Other exceptions signal a failed
send. The call can block for tens of seconds. The kernel root starts a
marimo thread with the mounting context so the [outbox](agent-integration.md#delivery)
can send outside the runtime lock and off the notebook thread.
`test_agents_host.py` uses a real editor and `test_outbox.py` scripts
disconnections and refusals.

## `Clock` and `Analyst`

`Clock` returns an ISO 8601 timestamp with a UTC offset. `Analyst`
provides a stable person for the runtime. The editor and file roots
use Git identity or the operating system login. App visitors get the
name `Analyst`. The headless root supplies a fixed identity and a
deterministic clock.

## `Ids`

`ids(length)` returns fresh lowercase hexadecimal digits. Core code
formats identifiers. Live roots use `random_ids` to avoid collisions
across kernels. Scripted restarts share `SequentialIds` for repeatable
event sequences. Exercise both with `test_ids.py`.

## Add an adapter

Implement the port under `_adapters/<provider>/`. Supply fixtures for
its contract suite, select it in `_compose/`, and update the
[dependency manifest](architecture.md#the-dependency-rule) and provider
table together.
