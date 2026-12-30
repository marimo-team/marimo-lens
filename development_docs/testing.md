# Testing

Reproduce the behavior at the nearest consumer boundary. For a
selection, check the gesture in a browser, the command and trait in
transport tests, and the resulting request through the public Python
API. Use independent expected values so a broken serializer and its
consumer cannot silently agree.

## Focused checks

Build the browser resources before Python tests. The transport parity
tests also consume the built protocol package.

```sh
vp run @marimo-lens/python#build
vp run @marimo-lens/protocol#build
uv run pytest -q packages/marimo-lens/tests/test_selection_state.py
```

Use the [change routing table](../AGENTS.md#change-routing) to find
companion tests. Run the owning package's `check`, `test` and `build`
tasks. A protocol change also reaches image capture and the widget.

```sh
vp run @marimo-lens/protocol#check
vp run @marimo-lens/image-capture#test
vp run @marimo-lens/widget#build
```

`pnpm exec vp run check:changed --base HEAD` selects checks for changes
in the working tree, including untracked files. Omit `--base` for the
merge base with `origin/main`. Run `node scripts/check-changed.ts --base HEAD --json`
to inspect paths, task outcomes and output.

`vp run lint` includes [Knip](https://knip.dev/) for unused files,
dependencies, exports and unresolved imports. Scope exceptions in
`knip.jsonc` to their workspace. For scripts and the browser fixture's
host client, `vp run @marimo-lens/scripts#effect:check` runs the
[Effect language service](https://github.com/Effect-TS/tsgo).
Check Python with Ruff, ty, Pyrefly and Basedpyright through the
workspace lint and type tasks.

## Python boundaries

Under [the Python tests](../packages/marimo-lens/tests/), choose the
fixture by the distinction the test needs to observe.

| Boundary                             | Fixture and evidence                                                                                                                                                  |
| ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Executed graph versus current source | `FakeNotebook.set()` edits and runs a cell. `type()` edits it alone. Check changed names, stale inputs, missing cells and failing descriptors.                        |
| Public API and transport             | `BrowserLens` in `support/browser.py` sends widget messages and exposes synchronized traits. Check both the public request and the browser result.                    |
| Host stream ordering                 | `test_follower.py` replays [protocol examples](../tests/host-protocol/README.md) on a loopback server. Include interrupted snapshots, resume and reset.               |
| Live editor                          | `test_host.py` and `test_display.py` use `support/host.py` with an isolated `XDG_STATE_HOME`. Discovery needs a host record naming the process the kernel can follow. |
| Adapters                             | Run the [shared contracts](ports.md) on every implementation. `test_core_without_marimo.py` blocks host imports in a fresh interpreter.                               |
| Agent instructions                   | `test_skill.py` runs the examples. `test_agent.py` covers installed help. `test_rule.py` checks each quotation against the rule.                                      |

[Hypothesis](https://hypothesis.readthedocs.io/) generates edits, batches,
wire messages and action sequences. The default profile repeats inputs
for a given test and dependency version. Use the deep profile for longer
sequences. A failure prints a reduced example to reproduce.

```sh
HYPOTHESIS_PROFILE=deep uv run pytest -q packages/marimo-lens/tests/properties
```

## What Lens hands an agent

`test_evaluation.py` replays [scenarios](../packages/marimo-lens/tests/support/scenarios.py)
on a headless Lens with expected producers, earlier requests and reversal
decisions. Use [stored cuts](context-and-evidence.md#brief) to compare
rendering policies against identical evidence.

## What an agent does with it

A trial gives a coding agent a request on a live notebook and checks the outputs
and record it leaves. An agent is a harness running a model. The model is the
LLM, such as Haiku, GPT or Qwen. The harness is the program that runs it, Pi
unless you name another. Trials call a paid model, so they carry the `trial`
marker and run only when you ask for them.

A case gives the first message, what the notebook and the record must hold after
the answer, and optionally what the analyst says next. The agent keeps its
session between messages. A trial stops at the first answer that misses a check.

```sh
cd packages/marimo-lens
uv run pytest -m trial                                      # every case on Haiku
uv run pytest -m trial --model qwen --model deepseek -n 8   # two models, eight trials at once
uv run pytest -m trial --model qwen --harness codex         # Qwen in Codex
uv run pytest -m trial -k undo --repeat 3                   # the undo cases, three times each
uv run pytest -m trial --collect-only -q                    # the trials a command selects
```

Pi runs every model. Codex runs those served over OpenAI's Responses API, and
skips the others.

The run ends with each agent's passes, input tokens and Lens errors. A failed
trial prints the agent's reply and the path of its steps. In CI, start the
**Agent trials** workflow with a model, a harness and a `-k` expression.

[`agents.toml`](../packages/marimo-lens/tests/trials/agents.toml) lists the
models, the providers that serve them, and the harnesses, which the
[AI SDK's adapters](https://ai-sdk.dev/docs/ai-sdk-harnesses) run. Export the API
key of the model's provider, such as `ANTHROPIC_API_KEY` or `WANDB_API_KEY`.
Codex installs itself under `~/.cache/marimo-lens-trials` on first use. On macOS,
`sandbox-exec` confines the agent and the kernel to the trial's folder.
Elsewhere trials run only in CI.

| To change                         | Edit                                                              |
| --------------------------------- | ----------------------------------------------------------------- |
| A model or a provider             | [`agents.toml`](../packages/marimo-lens/tests/trials/agents.toml) |
| A request, and what it expects    | [`cases.toml`](../packages/marimo-lens/tests/trials/cases.toml)   |
| What every answer must hold       | [`cases.py`](../packages/marimo-lens/tests/trials/cases.py)       |
| The notebook, `AGENTS.md`, skills | [`workspace/`](../packages/marimo-lens/tests/trials/workspace/)   |
| A harness                         | [`tests/trial-agent/`](../tests/trial-agent/)                     |

Compare runs from before and after a change to the Skill, the brief, the rule or
the pair prompt. Repeat each case, since one agent can pass and fail it. Read a
failed trial's steps before you change wording, since a check can also be wrong.

## Model checks

The [model inventory](../tests/model-check/README.md) maps bounded TLA+
models to source and regression tests. Update a model with the code it
describes. `vp run test` includes model checks. `test_capture_model.py`
also replays capture witnesses through a Lens.

## Real-browser evidence

Widget and image tests use [jsdom](https://github.com/jsdom/jsdom)
with controlled geometry. Use [Playwright](https://playwright.dev/) for
layout, scrolling, hit testing, focus, cross-origin behavior and pixels.

```sh
vp run test:e2e
```

[The configuration](../apps/e2e/playwright.config.ts) starts local
servers on ports 4817 through 4819. Set `MARIMO_LENS_E2E_PORT` to the
first of three free consecutive ports for another checkout.

| Chromium project              | Coverage                                                                                  |
| ----------------------------- | ----------------------------------------------------------------------------------------- |
| `light`, `narrow-dark`        | Editor with code hidden at desktop width and selected interactions at 390 px in dark mode |
| `editor`                      | Visible code, mounting, settings and failure recovery                                     |
| `app-view`, `app-view-narrow` | `marimo run` navigation, embedded notebooks and dock placement                            |
| `page`                        | Host pages with declared outputs, scoped views, selection images and DOM receipts         |

### Host fixture

Each editor test copies the notebook to isolate its kernel. Keep host
protocol access in `apps/e2e/host/`. The fixture discovers the editor by
origin, matches the file in the catalog and waits for the notebook
stream's `ready`. Check advertised operations before mutating.

Edit with visible source and the replica's current cell etag. On stale
input, inspect `HostRejection.problem`, wait for the replacement cell
and submit the revised edit with a new idempotency key.
`kernel.execute()` returns scratch stdout. `kernel.inspect()` renders an
evaluation cut so inspection leaves work status unchanged.
`kernel.restart()` follows the replacement runtime. Release every
attachment at teardown.

Run `vp run @marimo-lens/e2e#test` for host client tests. They use
Effect's `TestClock` for reconnects and timeouts. The
[compatibility workflow](../.github/workflows/marimo.yml) checks host
examples and interactions against multiple marimo versions.

### Diagnose a failure

Inspect traces and screenshots in `apps/e2e/test-results/` and the
report in `apps/e2e/playwright-report/`. The console guard treats
marimo's disabled-Copilot startup timeout as a diagnostic. Other console
and page errors fail the test. Use `vp run @marimo-lens/e2e#test:e2e:ui`
for an interactive run.

`robustness.spec.ts` covers rejection, interrupted capture, remounts,
cancellation and capacity. `sessions.spec.ts` checks kernel isolation.
For capture races, hold the encoder and verify the resulting image
bytes and request in Python. Check keyboard navigation, reduced motion
and overflow at desktop and narrow widths.

`performance.spec.ts` compares updates in empty and 1,000-row notebooks
against a hidden-Lens frame baseline. Inspect the attached JSON for
frame gaps, script time, interaction latency, retained heap, DOM nodes,
listeners and image URLs. Compare runs on the same hardware.

## Repository gate

`vp run ready` checks the lockfile, formatting, lint, types, tests,
builds, [documentation](documentation.md), [archives](build-and-distribution.md)
and whitespace. The browser task installs Chromium's headless shell. On
Linux, install the system libraries Chromium needs once with
`pnpm --filter @marimo-lens/e2e exec playwright install-deps chromium`.
[Continuous integration](../.github/workflows/ci.yml) selects jobs by
[path](../.github/filters.yml), shares built assets across jobs and runs
browser shards on Linux and Windows. On the main branch, the required
job gates Pages deployment and [previews](release.md#previews).
