# Development

Set up the uv and pnpm workspaces, build the browser resources, and run the
example notebook before changing Lens behavior.

Read [Architecture](architecture.md) for the ownership model. Use
[Testing](testing.md) to choose the checks required by a change.

## Prerequisites

| Tool                                                 | Project contract                                                                                            |
| ---------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| [Python](https://www.python.org/)                    | `.python-version` selects Python 3.12 for local development. The package supports Python 3.11 through 3.15. |
| [uv](https://docs.astral.sh/uv/)                     | Resolves the Python workspace, runs Python tools, and builds distributions.                                 |
| [Node.js](https://nodejs.org/)                       | The root manifest requires Node.js 26.x.                                                                    |
| [pnpm](https://pnpm.io/)                             | Use the version declared in the root `package.json`.                                                        |
| [Vite+](https://viteplus.dev/guide/run)              | Schedules package tasks and caches their results. Run `pnpm exec vp` when `vp` is outside your `PATH`.      |
| Git and [GitHub CLI](https://cli.github.com/manual/) | Required for the release workflow. Release commands require authenticated repository access.                |

Install both workspaces with `uv sync` and `pnpm install`. CI installs the same
tools through [the setup action](../.github/actions/setup/action.yml) with
`uv sync --locked` and `pnpm install --frozen-lockfile`.

The installs can access package indexes. Dependency age gates and the patched
image dependency are documented in [Dependencies](dependencies.md).

## Build the browser resources

`Lens` loads generated `widget.js` and `widget.css` files when its Python model
is created. Build them before Python tests or the example notebook:

```sh
vp run @marimo-lens/python#build
```

esbuild writes the resources to
`packages/marimo-lens/src/marimo_lens/static/`. The directory is generated and
ignored by Git. Edit the component-local StyleX sources in `packages/widget/src/`.
Keep `packages/widget/src/widget.css` limited to the shadow-host reset and dock
panel geometry, then rebuild the resources.

## Reach first success

Run the example notebook:

```sh
uv run marimo run examples/lens.py --port 28889 --headless
```

Open the printed local URL. The notebook should display the Lens dock. Press
**Select**, then click a point or drag a region on rendered output. The new
selection should appear in the **Open** list with an image status.

If Python reports missing `widget.js` or `widget.css`, rebuild
`@marimo-lens/python` and restart the notebook process.

## Watch mode

Start the browser build in one shell:

```sh
pnpm dev
```

Start the example notebook in another:

```sh
uv run marimo run examples/lens.py --port 28889 --headless
```

esbuild writes `widget.js` and `widget.css` after each source change. AnyWidget
watches both files and reloads the displayed widget.

Restart the notebook when a Python module, package dependency, or environment
change cannot be picked up by the current kernel.

## Contributor loop

1. Identify the owning package and contract in the
   [change routing table](../AGENTS.md#change-routing).
2. Reproduce the current behavior through the nearest public or runtime
   boundary.
3. Make the smallest source change that preserves the ownership rules.
4. Run the owning package check, test, and build commands.
5. Rebuild the Python browser resources before Python integration tests.
6. Verify browser-visible changes in a real browser.
7. Run `vp run ready` before handoff.

## Focused commands

Use package filters while iterating:

```sh
vp run @marimo-lens/protocol#check
vp run @marimo-lens/protocol#test
vp run @marimo-lens/image-capture#test
vp run @marimo-lens/widget#check
vp run @marimo-lens/widget#test
vp run @marimo-lens/widget#build
```

Build the Python browser resources before focused Python tests:

```sh
vp run @marimo-lens/python#build
uv run pytest -q
```

Run `vp run ready` before handoff.

See [Testing](testing.md) for the complete test and CI matrix.

## Documentation and packaging

Serve or build the public site with:

```sh
vp run docs:dev
vp run docs:build
```

Read [Documentation](documentation.md) before changing public pages,
interactive examples, navigation, or brand assets.

Build and validate the Python archives with:

```sh
vp run package
```

This command replaces the ignored root `dist/` directory and can resolve build
and verification dependencies from package indexes. Read
[Build and distribution](build-and-distribution.md) for its artifact and
verification contract.

## Next routes

- Use [Dependencies](dependencies.md) before changing manifests or lockfiles.
- Use [Release](release.md) to prepare or publish a package version.
- Use [Documentation](documentation.md) for VitePress and interactive marimo
  authoring.
- Use [Testing](testing.md) to match a source change to its validation boundary.
