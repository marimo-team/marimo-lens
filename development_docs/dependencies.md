# Dependencies

The repository is one [uv](https://docs.astral.sh/uv/) workspace and one
[pnpm](https://pnpm.io/) workspace. Root manifests own shared policy, and each
package manifest owns the dependencies it imports and the scripts it runs. Add
a dependency to the narrowest package that consumes it.

| Surface                                            | Owner                                              |
| -------------------------------------------------- | -------------------------------------------------- |
| Python workspace and shared development tools      | Root `pyproject.toml`                              |
| Published requirements and build backend           | `packages/marimo-lens/pyproject.toml`              |
| JavaScript catalog, patches, trust, and age policy | `pnpm-workspace.yaml`                              |
| Shared JavaScript tools                            | Root `package.json`                                |
| Package dependencies                               | App, package, and `scripts/package.json` manifests |
| Resolved environments                              | `uv.lock` and `pnpm-lock.yaml`                     |

## Python policy

The root uv configuration excludes releases newer than 3 days and exempts
`agent-plugins`, marimo, and ty. Lens tracks the current capability and
runtime contracts of `agent-plugins` and marimo, and type checks with ty 1.
The published package supports Python 3.11 through 3.15 and declares lower
bounds only. `uv.lock` pins development versions.

| Requirement              | Why                                                                                  |
| ------------------------ | ------------------------------------------------------------------------------------ |
| `agent-plugins>=0.2.4`   | Packaged resources and Python briefings, and the build backend                       |
| `anywidget>=0.9`         | Widget model and transport                                                           |
| `traitlets>=5`           | Synchronized traits                                                                  |
| `marimo>=0.26.1`         | Runtime, capability discovery, the notebook stream Lens follows, and agent messaging |
| `pydantic>=2.11`         | Transport validation                                                                 |
| `typing-extensions>=4.4` | `TypedDict` shapes pydantic validates before Python 3.12                             |
| `hatchling>=1.26.3`      | Build backend with the package's license metadata                                    |

Use `uv sync --locked` for the exact environment. Add example and test
dependencies individually when they need more than the runtime requirements.

For a Python dependency, update `uv.lock` once, inspect the resolved packages
and indexes, run the importing package's tests and type checks, then
`vp run ready`. If the
age gate blocks the version you need, report the package and version. An
exception needs an explicit review decision.

## pnpm policy

`pnpm-workspace.yaml` holds shared versions in the catalog. Manifests use
`catalog:` for shared external dependencies and `workspace:*` for internal
edges, and `catalogMode: prefer` resolves matches from the catalog. Its
`vite` override gives every package the Vite that Vite+ ships, VitePress
included, which needs VitePress 2 for Vite 8. Keep a dependency local when only
one package uses it. The package extension for `vitepress-plugin-llms@1.15.0`
supplies the Vite dependency its plugin types import.

Check the workspace policy before changing the lockfile.

- `minimumReleaseAge: 20160`, so a release waits 14 days,
- `verifyDepsBeforeRun: install`,
- `blockExoticSubdeps: true`, rejecting non-registry sources,
- `trustPolicy: no-downgrade` with versioned exceptions,
- age exceptions for `@marimo-team/*` and the pinned StyleX compiler packages,
- build permission for `@manzt/uv` and `esbuild` in `allowBuilds`.

The lint preset and its rule packages have version-specific age exceptions for
`@cloudflare/oxlint-config@0.2.0`, `@nkzw/oxlint-config@4.1.0`, and
`@nkzw/eslint-plugin@3.0.0` so pnpm can resolve them during the 14-day window.
Vite+ 1.7.0 pins its type-aware lint backend to `tsrs@7.1.0-beta.tsrs2`. That
release lacks the provenance of earlier versions, so its exact version has a
`trustPolicyExclude` entry.

When pnpm blocks an install, report the package, version, and policy. Ask
before widening `allowBuilds`, trust or age exceptions, or patch scope, and do
not weaken policy as part of a feature change.

The widget imports `@stylexjs/stylex`. The widget package and the Python bundle
both use `@stylexjs/unplugin`, so Vite+ and esbuild emit the same atomic rules.

For a JavaScript dependency, reuse the catalog when it is shared, check
maintenance, license, contents, install scripts, and release age, and update
the manifest and `pnpm-lock.yaml` together. Run the owning package's check,
test, and build, then `vp run lint`, `vp run test`, and `vp run build`, and
`vp run package` when it reaches the bundle.

## Patched `html-to-image`

`@marimo-lens/image-capture` depends on exact `html-to-image@1.11.13`, patched
by `patches/html-to-image@1.11.13.patch`.
[Browser and host](browser-and-host.md#rasterization-and-the-html-to-image-patch)
lists the required behavior. Use these checks for a dependency update.

1. Read the exact upstream source and release notes for every patched module.
2. Drop hunks upstream now provides and rebase the rest onto the new version.
3. Update the `patchedDependencies` key and catalog version together, then
   install under the frozen policy.
4. Run `packages/image-capture/tests/evidence/html-to-image-patch.test.ts` and
   the other image-capture tests.
5. In a real browser, capture normal, scrolled, same-origin iframe, open shadow
   root, and cross-origin output, and cancel a capture.
6. Rebuild the browser resources and run `vp run ready`.

## Lockfiles

`uv.lock` and `pnpm-lock.yaml` are committed. Use locked or frozen installs in
development and CI. A dependency change holds the manifest change, the reviewed
lockfile change, the code and tests that use it, build or package evidence when
it ships, and a reason for any new exception or patch. Review `pnpm-lock.yaml`
for sources, integrity values, peer changes, patch resolution, and unexpected
growth, and avoid unrelated lockfile refreshes.
