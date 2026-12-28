# AGENTS.md

Guidance for coding agents working in this uv, pnpm, and Vite+ monorepo.
`marimo-lens` takes requests through notebook selections, configured DOM
targets and chat. It gives agents a brief and graph context for each request.

## Build, test, and lint commands

Use the Node and pnpm versions declared in `package.json`.

| Purpose                            | Command                                  |
| ---------------------------------- | ---------------------------------------- |
| Install dependencies               | `pnpm install` and `uv sync`             |
| Format source                      | `vp run format`                          |
| Lint and check types               | `vp run lint` and `vp run typecheck`     |
| Run package tests                  | `vp run test`                            |
| Build workspace packages and docs  | `vp run build`                           |
| Test notebook interactions         | `vp run test:e2e`                        |
| Serve or build documentation       | `vp run docs:dev` or `vp run docs:build` |
| Build and verify release artifacts | `vp run package`                         |
| Check changed packages             | `pnpm exec vp run check:changed`         |
| Run the full local gate            | `vp run ready`                           |

`vp run test` builds the widget resources and the protocol bundle before running pytest.

## Architecture rules

- Python owns open selections, selection-image bytes, the followed host
  document and request baselines, the record, the request list, the brief,
  dataflow, revision checks and the public API. `_compose/kernel.py`
  composes the session for a kernel and `_compose/files.py` for a notebook
  file. `_facade.py` holds the reads `Lens` and `FileLens` share.
- Dependencies point inward. `_core/` holds the models, the services, and
  the ports in `_core/ports.py`, and imports no host library, network,
  process, or file system. Each adapter in `_adapters/<provider>/` implements
  ports for one provider. The composition roots in `_compose/` pick
  adapters, and `packages/marimo-lens/tests/test_dependency_rule.py` holds
  the manifest of allowed imports between areas, with the reason for each
  edge outside the inward rule, such as `connect()` reading the kernel's
  scope. A new edge is an
  architectural decision: name it in the manifest with its reason, never to
  turn a red test green.
- To add an adapter: implement the port in its own `_adapters/` folder, run
  the port's suite from `tests/contracts/` against it, pick it in a
  composition root, and name its area in the manifest.
  [Ports](development_docs/ports.md) lists every port's contract.
- Only `_cause()` in `_adapters/marimo_host/stream.py` interprets host
  events. Its `Cause` identifies a code run, the notebook file or neither.
  Only `RequestLedger.serving()` decides which open requests a change serves.
- The browser owns gestures, selection-image composition, notebook DOM access,
  the dock, receipts below outputs, and the transient working state and
  reveals.
- Dependencies point from composition toward primitives: the Python build
  consumes the widget, the widget consumes `@marimo-lens/image-capture`,
  `@marimo-lens/protocol` and `@marimo-lens/brand`, image capture consumes
  protocol, and the docs consume brand. Keep
  cross-package TypeScript imports package-qualified.
- marimo access in Python stays in `_adapters/marimo_host/`,
  `_adapters/marimo_kernel/`, and `_adapters/marimo_agents/`. The widget's `NotebookDomAdapter` delegates host
  DOM queries to `marimoSurface` or `pageSurface` in
  `packages/widget/src/notebook/`. Host protocol access for Playwright lives
  in `apps/e2e/host/`.
- esbuild bundles the widget into one ESM file and one stylesheet, and Hatch
  packages both into the wheel and source distribution.

Read [Architecture](development_docs/architecture.md) before changing an
ownership boundary.

## Change routing

Unqualified Python paths in this table live in
`packages/marimo-lens/src/marimo_lens/`.

| Change                                           | Primary source                                                                                                                                                                 | Required companions                                                                                                                                                                                          |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Public Python API                                | `__init__.py`, `_agent.py`, `files.py`, `types.py`, `evaluation.py`, `_compose/kernel.py`, `_facade.py`, `_core/`, `_compose/files.py`                                         | Package README, API docs, and Python boundary tests                                                                                                                                                          |
| Selection lifecycle or sheet                     | `_core/selection/`, `_core/record/`, `_adapters/anywidget/protocol/`, `packages/protocol/`, widget selection, requests and dock                                                | Python and browser contract tests, `Request` projection, built assets                                                                                                                                        |
| Brief and graph context                          | `_core/notebook/`, `_adapters/marimo_kernel/`, `_core/context/`                                                                                                                | Context, control, and runtime tests and the requests reference                                                                                                                                               |
| Brief sections, rule, status, standing, or skill | `_core/context/sections/`, `_core/context/brief.py`, `_core/context/cut.py`, `_core/record/rule.py`, `_core/record/status/`, `_core/record/standing.py`, `skills/marimo-lens/` | `test_brief_sections.py` with `tests/briefs/`, `test_rule.py`, `test_record_status.py`, `test_change_edits.py`, `test_change_effects.py`, `test_standing.py`, `test_skill.py`, and `test_dependency_rule.py` |
| Request record and status                        | `_core/record/`, `_core/services/`, `_adapters/files/`, `_adapters/memory/`, `_core/checks.py`, `__main__.py`                                                                  | Record choice, record, journal, and check tests                                                                                                                                                              |
| Following the notebook                           | `_adapters/marimo_host/`, `_core/notebook/document.py`, `_core/services/runtime.py`                                                                                            | Host tests against a real `marimo edit` server, edit tests, request-record doc                                                                                                                               |
| Agent capture or feedback                        | `_adapters/anywidget/capture.py`, `_adapters/anywidget/protocol/`, widget anywidget and transient modules                                                                      | Transport, image, agent, and browser checks, and built assets                                                                                                                                                |
| Agent connection, mounting, or skill             | `_agent.py`, `_compose/registry.py`, `_compose/mount.py`, `_capability.py`, `skills/marimo-lens/`                                                                              | Agent and skill tests, the skill's references, and `vp run package`                                                                                                                                          |
| Browser interaction                              | `packages/widget/src/` folders, `packages/widget/playground/`                                                                                                                  | Owning package checks, tests, build, the playground, and real-browser evidence                                                                                                                               |
| Ports, adapters, or attribution                  | `_core/ports.py`, `_core/record/requests.py`, `_adapters/`, `_compose/`, `dev.py`                                                                                              | Contract suites, the dependency manifest, `development_docs/ports.md`                                                                                                                                        |
| Notebook host surfaces                           | `packages/widget/src/notebook/`                                                                                                                                                | Surface contracts, the selector boundary test, and the Studio page in `embedded.spec.ts`                                                                                                                     |
| Lens in a host page                              | `_adapters/anywidget/widget.py`, `docs/hosts.md`                                                                                                                               | `test_display.py` against a real `marimo edit` server, the Studio page in `embedded.spec.ts`, and `development_docs/agent-integration.md`                                                                    |
| Browser fixture runtime                          | `apps/e2e/host/`, Playwright config, notebook fixture                                                                                                                          | Host client tests, Chromium projects, and `development_docs/testing.md`                                                                                                                                      |
| Logos, favicon, social card                      | `packages/brand/src/`                                                                                                                                                          | Brand tests, docs build, and the images in `packages/brand/dist/images/` on a light and a dark ground                                                                                                        |
| PNG composition                                  | `packages/image-capture/`                                                                                                                                                      | Image-capture tests and real-browser capture                                                                                                                                                                 |
| Documentation                                    | `docs/` and `apps/docs/`                                                                                                                                                       | `test_docs_examples.py`, docs build, links, generated text views, desktop and narrow browser checks                                                                                                          |
| Bundling, packaging, or release                  | Vite, Hatch, workspace manifests, `vite.config.ts`, and `scripts/`                                                                                                             | Built assets, `vp run package`, archive checks, and contributor docs                                                                                                                                         |

## Conventions

- Workspace policy belongs in root manifests. Package dependencies and scripts
  belong in the package that consumes them.
- Test through public APIs, transport envelopes, trait state, image bytes,
  browser state, and built artifacts. Avoid private-helper assertions and CSS
  literal checks.
- Use marimo theme tokens, PT Sans for controls, Fira Mono for stable IDs, and
  `#0880EA` for selection emphasis. Reserve red for destructive and error
  states. Prefer borders to shadows and avoid gradients or hover-driven
  geometry changes.
- Python docstrings are Markdown that marimo renders. Name arguments under
  `Args:`, put code under `Examples:`, and keep each `Raises:` entry on one
  line, since marimo drops the next.
- Edit source and rebuild generated paths: `packages/*/dist/`,
  `packages/marimo-lens/src/marimo_lens/static/`, and `dist/`.

## Key invariants

- A target is the selectable unit: one notebook cell, through its output or
  its cell container when it has none, or one DOM root with a
  document-scoped selector and inferred producing cells. An element that shows
  a cell's output, in the notebook or a host page, is that output whatever
  else it carries. Browser-made targets
  keep their document ID and path. One rule says which documents show a target,
  live or recorded: `document_shows()` in Python and
  `targetBelongsToDocument()` in the widget, held to one table of cases. A
  notebook target made in Python, as for
  an agent's mark, names no document and shows wherever its cell renders,
  unless `mark(view=...)` gives it the document of one ready view. A mark
  at a place needs `view` while several open documents show the Lens. A
  point or region narrows attention inside the target.
- Every selection has a kernel-owned author and comments. Person-authored
  selections are requests. Agent marks from `Lens.mark()` ask nothing, stay
  out of requests, the ledger, the record's resolutions, and activation, and
  settle their image once. Marking one read appends a `read/2` line.
  Limit agent marks to 32 and leave 16,000 state bytes for the analyst.
- A marimo runtime holds at most one Lens, shared with embedded apps.
  Call `mount()` without arguments to create it or apply settings in place.
  `mounted()` returns the Lens or None. `connect()` returns it or raises.
  Its widget comms outlive individual cells and close with the runtime.
  `Held` in `_compose/registry.py` tracks which cells show the Lens until
  marimo edits or deletes them.
- `_adapters/files/settings.py` reads the nearest `pyproject.toml` and
  the notebook's script metadata. `_core/settings.py` applies them over
  the defaults in that order. In a live editor, `automatic_lens()` checks
  `autoload` before mounting and `editor.visible` before showing the Lens
  in one import cell.
- The record keeps a selection once the analyst saves its note, and an edit
  outside a request only for a cell that holds a recorded change or that its
  code moved into. No other code reaches the record, in memory or on disk.
- Open selections live in the Lens instance. A selection the analyst draws
  stays in its view until Done, whose one put creates it with its note, so no
  request exists without the note that was sent. Reading a request's brief
  starts the work on it until that opening closes: `OpenRequest.briefed` decides
  what a name stands for in `resolve()`, which requests a code run's changes
  count for, and the working state the page shows. The working state and
  reveals are transient.
- Every Lens keeps a record, and its runtime holds one store for it from start
  to end. `record = "notebook"` writes it beside the notebook in a live editor
  session, and `"session"` keeps it in memory, as every other run mode does.
  `LensRuntime.stop_writing()` goes from the first to the second and never back:
  a line not on disk by then stays off disk, and nothing Lens showed is lost.
  Resolve records the reply before closing the opening.
- `_state` holds live selections and agent marks. `_requests` holds open
  chats, interrupted selections and requests in state `replied` or `read`.
  Each request ID appears once. The page can show a receipt for a reply
  until the analyst reads it. Reopening a selection assigns a fresh
  opening and starts a new image capture.
- Status (`present`, `removed`, `rewritten`, `unknown`) describes code.
  Standing (`confirmed`, `withdrawn`, or unset) comes from a person.
  An agent can quote the person in `propose_standing()`. A request can
  ask one question about a disagreement, proposal or loss, in that order.
  `standing.set` answers it and marks the reply read. `request.read`
  alone leaves standing unchanged.
- The marimo graph supplies context. `marimo_lens.evaluation` exposes
  `cut()`, `render_brief()` and `Policy` for comparing briefs. Reading a
  cut or a file brief starts no work. The dataflow and standalone text
  have their own bounds.
- PNG bytes stay outside trait state, the brief, local storage, and
  standalone text. Cell-output capture is a one-use agent transfer.
- Selection mutations are revision checked. A label or an ID passed to
  `resolve()` stands for the request as its brief was last read. Python and
  TypeScript transport schemas remain aligned at protocol version 35.
- A call takes a request by the `Request`, its label, or its ID. In an argument
  that also takes a cell, a string is a cell ID. `history()` also takes the
  label or ID of a request, which a cell of that ID wins over.

## Validation

Run the owning package's check, test, and build while iterating.
`pnpm exec vp run check:changed` selects package checks from the Git diff. Run `vp run ready` before handoff. When a change touches code a model in `tests/model-check/` names, update the model with it, as its README describes.

After changing wording an agent reads, such as the skill, brief, rule or pair prompt, compare [agent trials](development_docs/testing.md#what-an-agent-does-with-it) from before and after.

## Reference

- [Python API](docs/api.md) includes the reference that
  [the generator](apps/docs/api.py) builds from public docstrings.
  The package README is the PyPI entry point.
- [Architecture](development_docs/architecture.md) owns state, package,
  transport, and host boundaries.
- [Maintainer documentation](development_docs/README.md) routes setup, checks,
  packaging, dependencies, documentation, and release.
