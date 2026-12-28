# Maintainer documentation

Read [Architecture](architecture.md) before changing ownership.
For user-facing behavior, use the [public documentation](../docs/).

## Choose a route

| Task                                                           | Read first                                            | Continue with                                       |
| -------------------------------------------------------------- | ----------------------------------------------------- | --------------------------------------------------- |
| Set up the repository and run Lens                             | [Development](development.md)                         | [Testing](testing.md)                               |
| Change targets, selections, marks, revisions, or reopen        | [Selection state](selection-state.md)                 | [Protocol](protocol.md)                             |
| Change graph context, controls, the brief, text, or images     | [Context and evidence](context-and-evidence.md)       | [Testing](testing.md)                               |
| Change request states, status, standing or checks              | [Request record](request-record.md)                   | [Selection state](selection-state.md)               |
| Change output discovery, DOM targets, iframes, or shadow roots | [Browser and host](browser-and-host.md)               | [Context and evidence](context-and-evidence.md)     |
| Change agent connection, the working state, reveal, or Trails  | [Agent integration](agent-integration.md)             | [Protocol](protocol.md)                             |
| Change agent messaging or edit attribution                     | [Request record](request-record.md#who-made-a-change) | [Ports](ports.md#agentmessenger)                    |
| Change browser messages or synchronized traits                 | [Protocol](protocol.md)                               | [Selection state](selection-state.md)               |
| Add an adapter, change a port, or move a module between areas  | [Ports](ports.md)                                     | [Architecture](architecture.md#the-dependency-rule) |
| Change bundling, Hatch, or packaged resources                  | [Build and distribution](build-and-distribution.md)   | [Testing](testing.md)                               |
| Change public or internal documentation                        | [Documentation](documentation.md)                     | [Development](development.md)                       |
| Add or update a dependency                                     | [Dependencies](dependencies.md)                       | [Testing](testing.md)                               |
| Prepare and publish a version                                  | [Release](release.md)                                 | [Build and distribution](build-and-distribution.md) |

## Public contract owners

| Contract                       | Canonical page                                                    |
| ------------------------------ | ----------------------------------------------------------------- |
| Python API                     | [`docs/api.md`](../docs/api.md)                                   |
| `Request`, `Mark`, and shapes  | [`docs/reference/requests.md`](../docs/reference/requests.md)     |
| `LensError` codes and limits   | [`docs/reference/errors.md`](../docs/reference/errors.md)         |
| Checks                         | [`docs/reference/checks.md`](../docs/reference/checks.md)         |
| `marimo-lens` commands         | [`docs/reference/cli.md`](../docs/reference/cli.md)               |
| Target attributes              | [`docs/reference/attributes.md`](../docs/reference/attributes.md) |
| Request record and its storage | [`docs/reference/record.md`](../docs/reference/record.md)         |
| Agent workflow policy          | [`skills/marimo-lens/SKILL.md`](../skills/marimo-lens/SKILL.md)   |
