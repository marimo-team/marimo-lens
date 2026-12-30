# Development

Set up both workspaces, build the browser resources, and run the example
notebook before changing Lens behavior.

## Prerequisites

| Tool                                                 | Contract                                                                    |
| ---------------------------------------------------- | --------------------------------------------------------------------------- |
| [Python](https://www.python.org/)                    | `.python-version` selects 3.12. The package supports 3.11 through 3.15.     |
| [uv](https://docs.astral.sh/uv/)                     | Resolves the Python workspace, runs Python tools, and builds distributions. |
| [Node.js](https://nodejs.org/)                       | The root `package.json` requires Node.js 26.15.1 or a later 26 release.     |
| [pnpm](https://pnpm.io/)                             | Use the version declared in the root `package.json`.                        |
| Git and [GitHub CLI](https://cli.github.com/manual/) | The release workflow needs authenticated repository access.                 |

[Vite+](https://viteplus.dev/guide/run) schedules package tasks and caches their results.
Run `pnpm exec vp` for the workspace executable when `vp` is outside your PATH.

Install dependencies with `pnpm install` and `uv sync`. Run
[package checks](testing.md#focused-checks) from the workspace root.

CI uses `pnpm install --frozen-lockfile` and `uv sync --locked`. The installs
reach the package indexes under the age gates in [Dependencies](dependencies.md).

## First success

Build `widget.js` and `widget.css` before running Python tests or the
example. Importing `marimo_lens` reads both files.

```sh
vp run @marimo-lens/python#build
uv run marimo run examples/lens.py --port 28889 --headless
```

Open the printed URL. Press **Select**, click a point or drag a region
on an output, enter a note and choose **Done**. Check the request and
image status in **Requests**. Rebuild and restart the notebook if Python
reports a missing widget resource.

## Watch mode

Run `vp run @marimo-lens/python#dev` in one shell and the example notebook with
`uv run marimo edit examples/lens.py` in another. esbuild rewrites both files
on each source change. Restart the kernel to load them, or a Python change. For
a widget change that shows without a restart, use the
[widget playground](#widget-playground).

## Widget playground

Run `vp run @marimo-lens/widget#playground` and open
<http://localhost:5199/>. The **Every state of a request** scenario
uses the protocol examples. **Agent interplay** advances with **Next**.
Check the dock, markers, replies and questions in both themes.

`PageLens` in `packages/widget/playground/` implements `LensProtocol`
inside the page. Define a scenario in `scenarios.ts` with initial
traits and any steps that change them. Widget edits reload in place.
Follow up with [browser tests](testing.md#real-browser-evidence)
against Python for behavior that crosses the widget channel.

## Scenario runner

The headless root runs a scripted notebook and memory journal and
prints the resulting record lines.

```sh
uv run python -m marimo_lens.dev list
uv run python -m marimo_lens.dev scenario agent-interplay
uv run python -m marimo_lens.dev scenario attribution
uv run python -m marimo_lens.dev scenario git-brief --brief
uv run python -m marimo_lens.dev scenario agent-messaging
```

`attribution` shows which edits count for a briefed request while another
waits and the file changes. `agent-messaging` runs the outbox over
`ScriptedAgents` and prints each
`marimo-lens.request` envelope an agent received to stderr.

`--brief` adds the brief for an open request. `--traits FILE` writes
the projected traits. Open the playground with
`?traits=<absolute path of FILE>` to inspect them in the widget.
See [Testing](testing.md) for the checks to run before handoff.
