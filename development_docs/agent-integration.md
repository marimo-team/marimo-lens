# Agent integration

`marimo_lens.connect()` looks up the Lens in the running notebook. It
raises `lens_unavailable` if none is mounted. Code mode owns kernel calls,
cell edits and execution. Lens supplies the analyst's request, the
evidence behind it and a way to show the result.

## Capability discovery

[The Python package](../packages/marimo-lens/pyproject.toml) registers
`lens = "marimo_lens._capability"` in the `marimo.agent.capability`
[entry point group](https://packaging.python.org/en/latest/specifications/entry-points/).
marimo lists the capability in `help(cm)`. The module reads its docstring
lazily from the installed [skill](../skills/marimo-lens/SKILL.md). Its
empty `__all__` and custom `__dir__` keep member enumeration from reading
the resource repeatedly.

Keep the core instructions within the host's 10,000-character help limit,
including the summary and path. Move occasional tasks to references loaded
through `marimo_lens.skill().file(...)`. Run `test_agent.py` for discovery
and rendering and `test_skill.py` for the examples. Check the
[installed resources](build-and-distribution.md#agent-plugin-resources)
in both wheels.

## Mounting

`_compose/registry.py` keys a weak map by the root marimo UI registry.
An embedded app shares the parent's scope. Under the mount lock each scope
has one `Held` with a `LensRuntime`, the mounted Lens and the cells
showing it. `mounted()` reads the registry without mounting. `mount()`
creates the Lens if needed, applies settings and returns the widget for
display. Construction goes through `_compose/mount.py`.

`_compose/deprecated.py` and `agent.py` hold the names from 0.2 until
0.4.0. `Held.over()` lays the arguments of `Lens(...)` over the settings on
every mount until marimo edits or deletes the calling cell. Arguments given
in code mode last until the runtime ends.

`automatic_lens()` runs after a cell imports marimo in a live editor.
`edit_session()` checks edit mode and evidence of a server, either
connection metadata or a local host record. Exports can also run in
edit mode, so testing that flag alone would enable editor behavior during
export.

- `autoload` controls automatic creation. An existing Lens still receives
  changed settings.
- `editor.visible` controls the import cell's display. Another cell
  already showing the Lens takes precedence. The setup cell can mount it
  but marimo hides that cell's output.
- `Held.show_in()` tracks notebook cells that can show the Lens.
  Calls in code mode and embedded apps add no display claim.
  `watch_cell()` releases a claim when marimo disposes the cell after
  an edit or deletion. A plain rerun retains it.

### Settings

`_adapters/files/settings.py` reads `[tool.marimo-lens]` from the nearest
`pyproject.toml` and then the notebook's [inline script metadata](https://peps.python.org/pep-0723/).
The cache compares modification time, size and inode, including missing
paths where a nearer project file could appear. `_core/settings.py`
validates each layer against the defaults. Every mounting cell uses the
root notebook's files.

Reconfiguration takes the Lens lock. A policy change affects the next
brief. A selector change updates `_selector` on live views. A session
record [stays in memory](request-record.md#shared-runtime-state) until
the kernel restarts.

### Lifetime

marimo normally ties widget communication channels and virtual module
files to the creating cell. `keep_comms()` in
`_adapters/marimo_kernel/lifecycle.py` detaches the widget and layout
channels and the module file from cell disposal. Otherwise rerunning a
hidden import cell could break a view displayed elsewhere.

`Lens.close()` releases those resources and unwinds the session's
watchers, capture slot and Trail. At runtime teardown `Held.end()` calls
`LensRuntime.end()` first. That writes pending edits while preserving
interrupted openings, then closes the Lens. The scope finalizer can run
at process exit in an editor because the follower and outbox threads
retain marimo's context.

## Host clients

A [host page](../docs/hosts.md) follows widget open and close
messages and recognizes Lens by [`_display`](protocol.md#_display), even
when no notebook cell shows it. `test_display.py` exercises this path on a
real editor. The host controls who receives the widget. All views share
settings and command authority. Lens attributes each person's commands
to the kernel's analyst. View and source keys identify a rendering and
its notebook source. Treat both as data.

## `add_lens_cell()`

`_agent.py` recognizes a managed cell by the first line
`# marimo-lens: agent-managed Lens cell`. Several matches raise
`lens_cell_exists`. With Lens mounted, the call returns the managed
cell ID, a displaying cell ID or `None`. Otherwise it queues the existing
managed cell unless queued, running or disabled. If absent, it queues a
hidden-code cell that imports `mount` privately and calls it. The
context applies edits on exit. Connect in a fresh kernel call.

## Delivery

`_core/services/outbox.py` groups saves within 1.5 seconds. It chooses
the analyst's recipient or the sole connected agent, and waits when it
cannot choose. A `marimo-lens.request` message fits up to eight requests
and 32,768 encoded bytes. It quotes bounded notes and cell names. The
[message example](../skills/marimo-lens/references/workflow.md#requests-lens-sends)
shows how the agent retrieves the full brief by opening.

An agent that connects while the record holds changes and no request waits
for it gets one `marimo-lens.introduction`. marimo's pair prompt names no
capability, so an agent asked in chat edits before it learns that Lens is
there. The message reaches it after its first kernel call, which can be after
an edit. `pair_prompt()` adds the same pointer to the prompt the dock copies,
where the agent reads it first. An empty record sends nothing, since no edit
can undo a request then.

A failed send waits for a connection change, choice or commit. A
successful send stays sent for that opening. Reopening permits another
delivery. Record the [outcome](request-record.md#delivery-lines) against
the opening sent even if the request reopened during the call.

## Attention

Reading a live brief or opening a chat starts work. The ledger retains
the request snapshot for resolution and [change attribution](request-record.md#who-made-a-change).
A failed display message leaves the read valid. The browser's timer
limits the indicator independently of the ledger.

`reveal()` addresses a graph cell, a selection request or a mark. A chat
needs a cell for presentation. Pass a selection itself even when its
target has several producing cells. Python checks the route, then sends
[attention events](protocol.md#attention-events). The browser owns Trail
navigation. A lifecycle watch on the referenced cells can end a Trail on
rerun or deletion. Its ID protects newer presentations from a late stop.

An agent can reveal and resolve in one call. The saved address lets the
[browser](browser-and-host.md#target-attention) finish presenting after
the selection leaves open state.
