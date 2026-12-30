# Build and distribution

The Python distribution contains the public Python package, one bundled browser
module, one stylesheet, and the matching Agent Plugin. The build derives every
distributed resource from repository source and verifies both direct and
source-distribution builds.

[`esbuild`](https://esbuild.github.io/) creates the browser bundle.
[`StyleX`](https://stylexjs.com/) compiles typed component styles into the
bundled stylesheet.
[`Hatchling`](https://hatch.pypa.io/latest/) builds Python archives, and
[`agent-plugins`](https://github.com/peter-gy/agent-plugins) extends that build
with the installed Agent Plugin resources.

## Workspace build graph

```text
packages/protocol/src
  -> packages/image-capture/src
  -> packages/widget/src
  -> packages/marimo-lens/src/marimo_lens/static/widget.js
  -> wheel and source distribution

plugin.json + skills/marimo-lens
  -> agent-plugins build backend
  -> wheel and source distribution
```

The TypeScript packages are private workspace packages. The published product
is the `marimo-lens` Python distribution.

## Workspace packages

| Package                      | Build role                                                                 |
| ---------------------------- | -------------------------------------------------------------------------- |
| `@marimo-lens/protocol`      | Builds shared schema and bounded-text declarations.                        |
| `@marimo-lens/image-capture` | Builds the DOM raster and PNG composition library.                         |
| `@marimo-lens/widget`        | Builds the AnyWidget browser application.                                  |
| `@marimo-lens/brand`         | Draws the logos and the social card as SVG and PNG.                        |
| `@marimo-lens/python`        | Runs esbuild against the widget entry and writes Python package resources. |
| `@marimo-lens/docs`          | Builds the VitePress site and interactive examples.                        |

The docs app declares `@marimo-lens/python` as a workspace build dependency.
Its Vite+ build task in `apps/docs/vite.config.ts` depends on
`@marimo-lens/python#build`. Both `vp run docs:build` and recursive workspace
builds therefore produce browser resources before compiling interactive cells.

The root Vite+ configuration owns workspace formatting, linting, type-aware
checks, and recursive build orchestration. Package manifests own the
dependencies and scripts used by that package.

## Browser bundle

`packages/marimo-lens/build.ts` runs esbuild with:

- `packages/widget/src/widget.tsx` as the entry point.
- ESM output.
- Bundling and minification for normal builds.
- An inline source map in watch mode.
- StyleX extraction with CSS layers.
- `widget.js` and the extracted `widget.css` written to
  `packages/marimo-lens/src/marimo_lens/static/`.

The output directory is removed before a normal bundle build. Watch mode keeps
the esbuild context alive and writes after source changes.

The static directory is generated and ignored by Git. Component styles belong
in adjacent `.styles.ts` modules. Shared tokens and primitives live in
`packages/widget/src/styles/`. `packages/widget/src/widget.css` owns the shadow
host reset and dock panel geometry driven by imperative layout state. Python tests
that construct `Lens` need the generated files present locally.

## Logos and social card

`packages/brand/src/` draws each logo as a React component that takes a `theme`
of `"light"` or `"dark"` and any SVG prop.

```tsx
import { HorizontalLockup, Mark } from "@marimo-lens/brand";

<HorizontalLockup theme="dark" height={32} />;
<Mark width={26} aria-hidden />;
```

The build writes every logo as SVG and PNG to `packages/brand/dist/images/`,
with `SocialCard` as `marimo-lens-og.png`. Import a file as
`@marimo-lens/brand/images/marimo-lens-mark-light.svg`. The docs publish the
folder under `/brand/`. Released READMEs link
`marimo-lens-lockup-horizontal-light.svg` and its dark twin there, so keep both
names.

Change the card's words in `src/images.tsx`. `src/social-card.tsx` draws the
histogram and its selection, and copies the dock's geometry and icons from
`packages/widget/src/dock/`, so update the card when the dock changes.
[Satori](https://github.com/vercel/satori) lays it out in Rubik and PT Sans, and
[resvg](https://github.com/thx/resvg-js) draws the PNGs. Letters in
the logos are Rubik Medium outlines in `src/outlines.ts`, so an SVG needs no
font.

## Python build

`packages/marimo-lens/pyproject.toml` uses the `agent-plugins` Hatchling backend
and a custom Hatch hook.

The custom hook:

- Skips generated-resource validation for editable builds.
- Requires `widget.js` and `widget.css` for wheel and source-distribution builds.
- Keeps Hatch's forced workspace `.gitignore` out of the source distribution.

Hatch packages `src/marimo_lens` into the wheel and includes the generated
static directory as an artifact. The source distribution includes the package
source, build hook, package README, and package manifest. The Agent Plugin
backend adds its resources from the repository root.

## Agent Plugin resources

The authored Agent Plugin contract consists of:

- `plugin.json`
- `skills/marimo-lens/SKILL.md`
- `skills/marimo-lens/agents/openai.yaml`
- `skills/marimo-lens/references/setup.md`
- `skills/marimo-lens/references/selections.md`
- `skills/marimo-lens/references/targets.md`
- `skills/marimo-lens/references/workflow.md`

The package manifest points `[tool.agent-plugins].root` to the repository root.
The build backend packages the plugin tree and records its installed location
in distribution metadata.

`marimo_lens.agent.plugin()` and `marimo_lens.agent.skill()` resolve these installed
resources. Their returned paths must identify the same distribution version as
the imported Python API.

The `marimo.agent.capability` entry point registers
`lens = "marimo_lens._capability"`. That private module exposes the installed
inventory and complete core skill through native module help. Its empty
`__all__` keeps the briefing compact. `marimo_lens.agent` owns the public Python
API and its method documentation.

## `vp run package`

Run:

```sh
vp run package
```

The task performs these steps:

1. Deletes and recreates the ignored root `dist/` artifact directory.
2. Builds the Python browser resources.
3. Builds a wheel and source distribution with uv.
4. Checks both archives with Twine.
5. Builds a second wheel from the source distribution.
6. Installs each wheel in a fresh isolated uv environment.
7. Runs `packages/marimo-lens/tests/smoke_installed.py` against both installations.

The command can access Python package indexes for build and verification
dependencies. It applies the repository uv age gate while allowing the explicit
`agent-plugins` and marimo exceptions configured by the project.

The validated outputs are:

```text
dist/marimo_lens-<version>-py3-none-any.whl
dist/marimo_lens-<version>.tar.gz
dist/from-sdist/marimo_lens-<version>-py3-none-any.whl
```

The direct wheel and rebuilt wheel prove different boundaries. The direct wheel
proves the checkout build. The rebuilt wheel proves that the source distribution
contains the build hook, browser resources, Python source, and Agent Plugin
inputs required to reconstruct an installable wheel.

## Installed verification

`packages/marimo-lens/tests/smoke_installed.py` checks:

- Installed distribution version and `marimo_lens.__version__` parity.
- Required `agent-plugins` metadata.
- The `marimo.agent.capability` entry point and module import.
- marimo code-mode capability discovery.
- Installed Agent Plugin name, versioned path, skill membership, and required
  skill files.
- Capability help paths, complete core skill, and a 10,000-character budget.
- Installed license bytes.
- Public Python types and callables.
- JSON-safe `ActivityHandle` values.
- `Lens` construction, empty context, agent connection, and close.

Python bundle integration tests separately prove that marimo formats `Lens` as
AnyWidget output, an agent-created Lens cell becomes discoverable, and the
generated browser source handles a Lens message.

## Generated paths

| Path                                           | Owner                       | Git status                               |
| ---------------------------------------------- | --------------------------- | ---------------------------------------- |
| `packages/protocol/dist/`                      | Protocol package build      | Ignored                                  |
| `packages/image-capture/dist/`                 | Image-capture package build | Ignored                                  |
| `packages/brand/dist/`                         | Brand package build         | Ignored                                  |
| `apps/docs/public/brand/marimo-lens-*`         | Documentation build         | Ignored                                  |
| `packages/widget/dist/`                        | Widget package build        | Ignored                                  |
| `packages/marimo-lens/src/marimo_lens/static/` | Python browser build        | Ignored                                  |
| `apps/docs/.vitepress/dist/`                   | Documentation build         | Ignored by the root `.gitignore`         |
| `dist/`                                        | Python package task         | Ignored and replaced by `vp run package` |

Generated artifacts are evidence, not editing surfaces. Rebuild them through
their owning command.

## Build commands

| Outcome                                           | Command                            |
| ------------------------------------------------- | ---------------------------------- |
| Build all workspace packages and docs             | `vp run build`                     |
| Build the Python browser resources                | `vp run @marimo-lens/python#build` |
| Watch the Python browser resources                | `vp run @marimo-lens/python#dev`   |
| Draw the logos and the social card                | `vp run @marimo-lens/brand#build`  |
| Build public documentation with browser resources | `vp run docs:build`                |
| Build and validate Python archives                | `vp run package`                   |

## Change checklist

For a bundle, Hatch, package manifest, Agent Plugin, or release-verification
change:

1. Update the source owner and its focused tests.
2. Build the Python browser resources.
3. Run Python bundle and package tests.
4. Run `vp run ready`.
5. Run `vp run package`.
6. Inspect the direct wheel, source distribution, and rebuilt wheel paths.
7. Confirm the worktree contains no generated noise.

Read [Dependencies](dependencies.md) before changing a build dependency and
[Release](release.md) before publishing the validated archives.
