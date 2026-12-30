# Contributing

Thanks for helping improve marimo-lens. Focused changes with clear verification
are the easiest to review.

## Before you start

- Read [README.md](./README.md) for the product shape.
- Read [Architecture](./development_docs/architecture.md) before changing an
  ownership boundary. [AGENTS.md](./AGENTS.md) lists its rules and routes each
  kind of change to its source and tests.
- Report suspected vulnerabilities through the
  [security policy](./SECURITY.md), not a public issue.

## Set up

Use Python 3.12 from `.python-version`. The root `package.json` requires Node.js
26.15.1 or a later 26 release and declares the pnpm version. Install Python packages with
[uv](https://docs.astral.sh/uv/) and JavaScript packages with [pnpm](https://pnpm.io/).

```sh
uv sync
pnpm install
vp run @marimo-lens/python#build
```

`vp` is the [Vite+](https://viteplus.dev/) command line that `pnpm install`
adds to the workspace. Run it as `pnpm exec vp` when `vp` is not on your
`PATH`.

The browser build creates the widget resources loaded by the Python package.
Run it before Python tests or the example notebook.

Start the example notebook:

```sh
uv run marimo run examples/lens.py --port 28889 --headless
```

Open the printed URL and confirm that the Lens dock appears. Press **Select**,
then mark a point or region in a rendered output.

## Verify changes

Run the checks owned by the package you changed while iterating.
[Testing](./development_docs/testing.md) lists focused commands and the
evidence each kind of change needs.

[Vite+](https://viteplus.dev/guide/run) runs the workspace tasks. Use the
`vp` executable on your PATH, or prefix the command with `pnpm exec` to use
the installed workspace version.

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
| Run the full local gate            | `vp run ready`                           |

The full gate includes both the installed-wheel checks and the docs build.
Inspect rendered documentation at desktop and narrow widths.

## Documentation changes

Public documentation in `docs/` explains Lens to users. Maintainer
documentation in `development_docs/` explains implementation ownership and
contributor workflows. Read [Documentation](./development_docs/documentation.md)
before changing either.

## Contributor License Agreement

First-time contributors are asked to sign the
[marimo Contributor License Agreement](https://marimo.io/cla). A bot will
prompt you on your first pull request.

## Pull requests

- Keep each change focused.
- Add tests for changed behavior through the nearest public or runtime
  boundary.
- Update documentation when behavior, compatibility, or contributor workflows
  change.
- Report any skipped verification command and the reason.
- Remove comments or prose that only restate the code or heading.

## Releases

See [Releases](RELEASING.md) for the release PR workflow.
