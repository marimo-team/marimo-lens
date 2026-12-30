<p align="center">
  <a href="https://marimo-team.github.io/marimo-lens/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://marimo-team.github.io/marimo-lens/brand/marimo-lens-lockup-horizontal-dark.svg">
      <img alt="marimo-lens" src="https://marimo-team.github.io/marimo-lens/brand/marimo-lens-lockup-horizontal-light.svg" width="440">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://pypi.org/project/marimo-lens/"><img alt="PyPI" src="https://img.shields.io/pypi/v/marimo-lens.svg"></a>
  <a href="https://github.com/marimo-team/marimo-lens/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/marimo-team/marimo-lens/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://pypi.org/project/marimo-lens/"><img alt="Python versions" src="https://img.shields.io/pypi/pyversions/marimo-lens.svg"></a>
  <a href="https://spdx.org/licenses/Apache-2.0.html"><img alt="License: Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-blue.svg"></a>
</p>

**Let your agent see what you see.**

Lens lets you attach a note to any result in your [marimo](https://marimo.io/)
notebook and gives your agent access to the code, dependencies and earlier
requests for that result.

[![A region of a chart selected with a note for the agent](https://marimo-team.github.io/marimo-lens/lens-demo-poster.jpg)](https://marimo-team.github.io/marimo-lens/)

- **Point at your output.** Click a bar, drag over table rows or pick lines of
  code, and write what you want.
- **Skip the explaining.** You don't have to describe the plot or look up cell
  names. Lens gives your agent your note, an image of your selection, and the
  cells that computed the result with their upstream dependencies.
- **Keep track of earlier requests.** Lens records who requested each code
  change. Your agent is instructed to ask you before reverting a change that a
  colleague requested.
- **Review replies in the notebook.** Your agent's summary of its changes appears
  below the output you selected.

## Get started

Lens needs Python 3.11 through 3.15 and marimo 0.26.1 or newer. Add it to your
project with [uv](https://docs.astral.sh/uv/) and open a notebook:

```sh
uv add marimo-lens
uv run marimo edit notebook.py
```

1. Run the cell that imports marimo, then press the Lens button at the bottom
   right.
2. Press the list icon beside **Select**, then **Copy agent prompt**, and paste
   the prompt into your coding agent.
3. Press **Select**, click an output, write a note and press **Done**.

[Getting started](https://marimo-team.github.io/marimo-lens/getting-started) walks through
a first change in a sample notebook, which you can also open in
[molab](https://molab.marimo.io/notebooks/nb_MimGXwYTcvjfb1sdUdaTyn), marimo's
hosted notebooks.

In the marimo editor, Lens writes your requests and the code they change to
`__marimo__/lens/` beside the notebook. Read
[Data and trust](https://marimo-team.github.io/marimo-lens/data-and-trust) before you
share that folder.

## For agents

Run this in the notebook's kernel to read the current request:

```python
import marimo_lens

lens = marimo_lens.connect()
print(lens.brief(lens.current))
```

`print(marimo_lens.skill().body)` prints the full instructions. To read them from
a terminal, run `uvx --with marimo-lens agent-plugins read marimo-lens`.

## Documentation

- [How Lens works](https://marimo-team.github.io/marimo-lens/how-lens-works)
- [Select outputs](https://marimo-team.github.io/marimo-lens/selections)
- [Review replies](https://marimo-team.github.io/marimo-lens/replies)
- [Pair an agent](https://marimo-team.github.io/marimo-lens/agent-connection)
- [Python API](https://marimo-team.github.io/marimo-lens/api)

## Contributing

Read the
[contributing guide](https://github.com/marimo-team/marimo-lens/blob/main/CONTRIBUTING.md)
to set up the repository, or
[report a bug](https://github.com/marimo-team/marimo-lens/issues).

Inspired by [Agentation](https://github.com/benjitaylor/agentation).
