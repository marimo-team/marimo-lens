# Build and distribution

The published product is the `marimo-lens` Python distribution. It holds the
Python package, one browser module, one stylesheet, and the Agent Plugin, all
built from repository source. The TypeScript packages are private workspace
packages.

[esbuild](https://esbuild.github.io/) bundles the browser code,
[StyleX](https://stylexjs.com/) compiles typed component styles into the
stylesheet, [Hatchling](https://hatch.pypa.io/latest/) builds the Python
archives, and [`agent-plugins`](https://github.com/peter-gy/agent-plugins)
extends that build with the Agent Plugin.

```text
packages/protocol -> packages/image-capture -> packages/widget
  -> packages/marimo-lens/src/marimo_lens/static/widget.js, widget.css
  -> wheel and source distribution

packages/brand -> packages/widget, apps/docs

plugin.json + skills/marimo-lens -> agent-plugins backend
  -> wheel and source distribution
```

## Build commands

| Outcome                                | Command                            |
| -------------------------------------- | ---------------------------------- |
| Build every workspace package and docs | `vp run build`                     |
| Build the Python browser resources     | `vp run @marimo-lens/python#build` |
| Rebuild them on every source change    | `vp run @marimo-lens/python#dev`   |
| Draw the logos and the social card     | `vp run @marimo-lens/brand#build`  |
| Build the docs with their wheel        | `vp run docs:build`                |
| Build the wheel for the docs           | `vp run @marimo-lens/python#wheel` |
| Build and validate the Python archives | `vp run package`                   |

The root Vite+ configuration owns formatting, linting, type-aware checks, and
recursive builds. `pnpm exec vp lint .` applies
[Cloudflare's Oxlint preset](https://github.com/cloudflare/oxlint-config)
and the widget import boundaries.
Each package manifest owns its dependencies and scripts. The
docs build task in `apps/docs/vite.config.ts` depends on
`@marimo-lens/python#wheel` and `@marimo-lens/brand#build`, so `vp run docs:build`
and recursive builds produce browser resources, the wheel and logos before
compiling interactive cells.

## Browser bundle

`packages/marimo-lens/build.ts` bundles `packages/widget/src/widget.tsx` as one
minified ESM file, extracts StyleX into `widget.css` with CSS layers, and writes
both to `packages/marimo-lens/src/marimo_lens/static/`. A normal build clears
that directory first. Watch mode keeps the esbuild context alive, adds an inline
source map, and rewrites on each change. The directory is ignored by Git.
Python tests that construct `Lens` need it built.

The CI `Browser assets` job prints the size of both files, raw and gzipped, and
adds a notice to the pull request when they differ from the last build on `main`.
`scripts/widget-size.ts` writes the comparison, and pushes to `main` record the
sizes in the Actions cache.

Component styles live in component style modules and shared tokens in
`packages/widget/src/styles/`. `packages/widget/src/widget.css` holds only the
shadow-host reset and the dock geometry that imperative layout drives.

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
`packages/widget/src/dock/lens-dock/`, so update the card when the dock changes.
[Satori](https://github.com/vercel/satori) lays it out in Rubik and PT Sans, and
[resvg](https://github.com/thx/resvg-js) draws the PNGs. Letters in
the logos are Rubik Medium outlines in `src/outlines.ts`, so an SVG needs no
font.

## Python build

`packages/marimo-lens/pyproject.toml` uses the `agent-plugins` Hatchling backend
and the hook in `hatch_build.py`. The hook skips resource checks for editable
builds, requires `widget.js` and `widget.css` for wheels and source
distributions, and keeps Hatch's force-included workspace `.gitignore` out of
the source distribution. The wheel includes the static directory as an
artifact. The source distribution holds the package source, build hook, README,
and manifest.

## Agent Plugin resources

The plugin manifest is `plugin.json`. The skill in `skills/marimo-lens/`
contains `SKILL.md`, `agents/openai.yaml` and the files in `references/`.
`[tool.agent-plugins].root` points at the repository root, and the backend
packages the tree and records its installed location in the distribution
metadata. `marimo_lens.skill()` resolves the installed resources, which must
belong to the same version as the imported API.

The `marimo.agent.capability` entry point registers
`lens = "marimo_lens._capability"`, which exposes the installed core skill
through module help. [Agent integration](agent-integration.md#capability-discovery)
covers its behavior.

## `vp run package`

`vp run package` replaces the ignored root `dist/`, builds the browser resources,
builds a wheel and source distribution with uv, checks both with [Twine](https://twine.readthedocs.io/en/stable/#twine-check), builds
a second wheel from the source distribution, installs each wheel in a fresh
isolated environment, and runs `packages/marimo-lens/tests/smoke_installed.py` against both. It
reaches package indexes, applies the uv age gate, and exempts `agent-plugins`
and marimo as the project configures.

```text
dist/marimo_lens-<version>-py3-none-any.whl
dist/marimo_lens-<version>.tar.gz
dist/marimo-lens-<version>-SHA256SUMS
dist/from-sdist/marimo_lens-<version>-py3-none-any.whl
```

The direct wheel proves the checkout build. The rebuilt wheel proves the source
distribution holds the build hook, browser resources, Python source, and plugin
inputs needed to make an installable wheel.

`packages/marimo-lens/tests/smoke_installed.py` checks the installed version, metadata, capability
entry point and its discovery by code mode, plugin files, capability help
within 10,000 characters, license, public names, and a `Lens` round trip.
`test_bundle_integration.py` separately proves that marimo renders `Lens` as
AnyWidget output, that an agent-created Lens cell is reachable, and that the
built browser code handles a Lens message.

## Generated paths

Rebuild these through their owning command. Git ignores all of them.

| Path                                           | Owner                   |
| ---------------------------------------------- | ----------------------- |
| `packages/*/dist/`                             | Each TypeScript package |
| `packages/marimo-lens/src/marimo_lens/static/` | Python browser build    |
| `apps/docs/public/brand/marimo-lens-*`         | Documentation build     |
| `apps/docs/.vitepress/dist/`                   | Documentation build     |
| `dist/`                                        | `vp run package`        |

## Change checklist

Check the installed result when changing the bundle, build backend or Agent Plugin.

1. Update the source and its focused tests.
2. Build the browser resources and run the bundle and package tests.
3. Run `vp run ready`.
4. Inspect the direct wheel, the source distribution, and the rebuilt wheel.
5. Confirm the worktree has no generated noise.
