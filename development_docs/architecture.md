# Architecture

A person can point at an output or ask in chat. Python keeps the request
open until an agent replies or the person removes it. The browser shows the
reply in Requests and, where it can, in a receipt beside the result.
The [record](request-record.md) connects the request to code changes so
the next agent can see what happened.

## Trace a selection

1. The [widget](browser-and-host.md) finds a notebook cell or configured
   page element under the pointer. It stores a point or rectangle relative
   to that target and captures an annotated image. The drawing stays local
   until the analyst saves the note.
2. Python admits the [selection](selection-state.md), assigns a label and
   opens the request against the notebook document it has followed so far.
   The widget gets the open mark through `_state`. The outbox can send its
   opening to a connected agent.
3. The [agent](agent-integration.md) reads a detached `Request` and its
   [brief](context-and-evidence.md). Reading marks the opening as in
   progress. marimo runs the agent's edits and Lens follows the document
   changes.
4. `resolve()` records the reply before closing the opening. The mark
   leaves `_state`. The request appears in `_requests` as `replied` and
   becomes `read` when the analyst reads it. Reopening keeps the request ID
   and creates a new opening.

## Ownership rules

![The core owns the ports that adapters implement. Composition roots choose the adapters.](diagrams/lens-built.svg)

In [marimo_lens](../packages/marimo-lens/src/marimo_lens/), `_core/` owns
models, services and [ports](ports.md). `LensRuntime` holds the followed
document, open request ledger, label sequence, outbox and record store.
`LensSession` applies changes under the runtime lock. `SessionReads` gathers
the notebook and request context. `Recording` checks reversals and writes
replies before requests close. `Updates` publishes committed state to the
browser and queues requests for agents. `_facade.py` exposes the reads that
live and file clients share.

| Composition root       | Inputs and consumers                                                                           |
| ---------------------- | ---------------------------------------------------------------------------------------------- |
| `_compose/kernel.py`   | marimo kernel reads, editor stream and agents where available, widget, file or memory journal  |
| `_compose/files.py`    | Saved notebook and file journal for `files.read()`, `files.resolve()` and the command line     |
| `_compose/headless.py` | Scripted notebook and memory journal for tests and [scenarios](development.md#scenario-runner) |

The browser owns gestures, document access, image composition, receipt
placement, the dock and temporary attention. The widget consumes
`@marimo-lens/image-capture` and `@marimo-lens/protocol`. Image capture
uses protocol types. Use package-qualified imports across those boundaries.
The [Python build](build-and-distribution.md) packages the widget. The
documentation app consumes the build separately.

## The dependency rule

Put a decision that depends only on Lens data in the core. Pass external
information through a port. Implement each provider in `_adapters/` and
choose it in a composition root. Core modules cannot reach a host library,
network, process or filesystem.

[The import manifest](../packages/marimo-lens/tests/test_dependency_rule.py)
checks missing and unused edges. Document the reason for each exception,
such as `connect()` reading kernel scope. The test also isolates pure
decisions like standing, status and brief rendering from clocks, threads,
randomness and services. `test_core_without_marimo.py` exercises the
headless lifecycle with host imports blocked.

[The root Vite+ configuration](../vite.config.ts) enforces import direction
within `packages/widget/src/`. Host queries belong in `notebook/` and
transport in `anywidget/`. Components and tests live together. Use
`testing/` for common fixtures. Change both sides of the
[protocol](protocol.md) and run the boundary tests when data crosses
between browser and Python.
