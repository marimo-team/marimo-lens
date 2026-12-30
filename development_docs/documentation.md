# Documentation

Public documentation lives in `docs/`. The [VitePress](https://vitepress.dev/)
app in `apps/docs/` builds it, with interactive marimo cells and public assets,
into the site published on GitHub Pages. Maintainer documentation lives in
`development_docs/`, is read in the repository, and stays out of the site.

## Source and navigation

The root README serves GitHub readers and the package README serves PyPI
readers. They hold the same text, except that GitHub plays the demo video and
PyPI shows a still image, so edit both together. Their links are absolute, since
PyPI has no repository to resolve them in.
Keep workflow policy in the [agent skill](../skills/marimo-lens/SKILL.md).

[The site configuration](../apps/docs/.vitepress/config.mts) derives
navigation and the sidebar from three groups. Give each public page one job
and add it to the group that fits.

| Group     | A page here                                        |
| --------- | -------------------------------------------------- |
| Start     | Gets a new reader to a first reply and explains it |
| Guides    | Walks through one task, named after that task      |
| Reference | Lists the complete contract of one interface       |

Show an example or a live cell first and explain it after. State a fact on the
page that owns it and link there from others. Keep headings short, without
numbers, and code lines within 66 characters so they fit the column.
Put defaults, limits and errors beside the affected operation. Keep
[request shapes](../docs/reference/requests.md) and
[record storage](../docs/reference/record.md) in their reference pages.

## Python API

Edit the public docstring and signature in Python. The site runs
[the API generator](../apps/docs/api.py) with the workspace environment
and includes its cached Markdown in [the API page](../docs/api.md).
Add new entries to the generator's groups. Use Markdown examples,
`Args:` for parameters and a single line per `Raises:` entry so marimo
can display the same documentation. Check the rendered signature,
links and examples in the build and run `test_docstrings.py` and
`test_docs_examples.py`. The docs build cache tracks both the generator
and the Python source.

## Interactive marimo cells

[`@marimo-team/mdx-marimo`](https://github.com/marimo-team/mdx-marimo)
compiles `python marimo` fences in Markdown. Use the existing
[selection examples](../docs/selections.md) to check syntax.

The marimo cells on a page share a reactive graph. `output=false` runs a setup cell
without output, and `echo=true` shows a cell's source. `marimo-config` declares the page's dependencies once. The
plugin emits a `marimo-mdx-island` per visible result, which
`apps/docs/.vitepress/theme/index.ts` registers, and `custom.css` maps
VitePress tokens into island variables.

An interactive example states its behavior in a sentence, starts from concrete
data, labels its controls, shows a result that changes for the stated reason,
and ends with a static summary that survives in the generated Markdown. Keep
demo variables private, and depend on no cell from another page or unstated
local file.

The compiler pre-renders cells with the workspace `marimo-lens`, run through uv
from the repository root, so a dependency change can affect the docs build with
no Markdown change. In the browser, the islands runtime loads
[Pyodide](https://pyodide.org/) and installs each page's dependencies.
`marimo-lens` comes from the site itself, as the wheel built from the same
checkout as the pages. Other dependencies come from Pyodide and PyPI.

Pages declare plain `"marimo-lens"` in double quotes.
[`site-wheel.ts`](../apps/docs/.vitepress/site-wheel.ts) publishes the wheel
under `wheels/<digest>/` and points the requirement of each compiled page at
that path. The digest comes from the wheel's bytes, so a changed wheel gets a
new URL while its file name keeps the version that
[micropip](https://micropip.pyodide.org/) checks.
[`island.ts`](../apps/docs/.vitepress/theme/island.ts) adds the origin the page
is open at, which lets one build run on GitHub Pages and on localhost.

`vp run docs:dev` and `vp run docs:build` both build the wheel first. The build
fails when `packages/marimo-lens/dist/` holds no wheel or several, or when a
page uses `marimo-lens` in a live cell and its requirement has another form.
After a Python or widget change under the dev server, run
`vp run @marimo-lens/python#wheel` and reload the page.

## Assets and theme

Public assets live in `apps/docs/public/`, referenced with base-path-safe URLs.
The build copies the [logos and social card](build-and-distribution.md#logos-and-social-card)
and [the sample notebook](../examples/quickstart.py) of
[Getting started](../docs/getting-started.md) there. Fonts come from Fontsource. Theme code lives in `apps/docs/.vitepress/theme/`. Keep readable
contrast, keyboard focus, narrow layouts, reduced motion, and alternative text,
and make interactive affordances work without hover.

## Build channels

| Goal                               | Command                                   |
| ---------------------------------- | ----------------------------------------- |
| Serve with live reload             | `vp run docs:dev`                         |
| Share the server on your tailnet   | `vp run docs:dev --tailscale`             |
| Build the site                     | `vp run docs:build`                       |
| Build under a repository base path | `BASE_PATH=marimo-lens vp run docs:build` |
| Preview a build                    | `vp run @marimo-lens/docs#preview`        |

`vp run docs:dev` builds the logos and the wheel and serves the site at `/`.
[Portless](https://portless.sh/) prints `https://docs.marimo-lens.localhost/`
in the main checkout and adds the branch as a subdomain in linked worktrees.
It may ask for administrator access on first use to trust its certificate
and bind port 443. Set `PORTLESS_UNPRIVILEGED=1` to serve plain HTTP without it.
With `--tailscale`, Portless prints an HTTPS address on a free port and removes
it when the server stops. Preview a base-path build with the same `BASE_PATH`.

The docs build task in `apps/docs/vite.config.ts` depends on the Python wheel and
forwards `BASE_PATH`. Its cache key includes both. The config
normalizes `BASE_PATH` into the VitePress base. Pages gets the base from
`actions/configure-pages`, and pull requests build under `/marimo-lens`. Output
lands in `apps/docs/.vitepress/dist/`.

## Generated text views

`vitepress-plugin-llms` writes `llms.txt`, `llms-full.txt`, one Markdown view
per page, and `hashmap.json` beside the HTML. Edit `docs/` and rebuild. Wrap
browser-only demo plumbing, including page-level `marimo-config`, in
`<llm-exclude>`, and add a short `<llm-only>` description when the Markdown view
would otherwise lose an example's action or result. The theme renders
`llm-exclude` with `display: contents` and hides `llm-only` from browsers.

## Validate the site

For a public page, check the build and the rendered result together.

1. Run `vp run docs:build` and confirm every changed page and its Markdown view exist
   in `apps/docs/.vitepress/dist/`.
2. Check relative links and heading fragments.
3. Check navigation, sidebar labels, edit links, and search.
4. Inspect the route at desktop and narrow widths, in light and dark themes.
5. Exercise interactive examples, keyboard focus, alternative text, reduced
   motion, and the console.
6. Read `llms.txt`, `llms-full.txt`, and the page's Markdown view.
7. Build with a nonempty `BASE_PATH` after route or asset changes. The CI
   docs job checks a few routes and asset links, then runs
   `apps/docs/.vitepress/verify-wheel.ts` to compare the wheel each live page
   installs with the one the job built. To run it on a local build, pass the
   build's base as `BASE_PATH=/marimo-lens`.
8. Run `vp run lint` and `git diff --check`.

For a maintainer-page change, check every relative link and fragment, confirm
paths, commands, and ownership claims against the source, and run `vp run format:check`,
which checks formatting in `development_docs/`.
