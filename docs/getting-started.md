---
title: Getting started
description: Open a sample notebook, pair a coding agent, point at a bar on its chart and review the change.
---

# Getting started

Point at a bar in a sample notebook and have your coding agent recolor it. You
need [uv](https://docs.astral.sh/uv/) and a coding agent such as Claude Code,
Codex or OpenCode.

## Open the sample notebook

```sh
curl -O https://marimo-team.github.io/marimo-lens/quickstart.py
uvx marimo edit --sandbox quickstart.py
```

Press the run button at the bottom right to run every cell. The Lens button
appears above it.

You can also open the notebook in
[molab](https://molab.marimo.io/notebooks/nb_MimGXwYTcvjfb1sdUdaTyn), marimo's
hosted notebooks.

::: tip Use Lens in your own notebook
Run `uv add marimo-lens` in your project. Lens appears in every notebook that
imports marimo.
:::

## Pair your agent

Press the Lens button, then the list icon beside **Select**, then **Copy agent
prompt**. Paste the prompt into your agent. Once the agent connects, the list
icon's tooltip shows its name.

To use marimo's AI panel, open **AI** in the left sidebar, pick a model and
choose **Full access** under **Notebook access**.

## Point at the chart

Press **Select** and click the February bar. Write this note and press **Done**:

> Make this bar orange and keep the other bars green

Your paired agent receives the request. In marimo's AI panel, ask it to "address
my Lens selection".

## Review the change

The agent edits the chart's cell and brings the new chart into view. Open the
receipt below the chart to read its summary, then press **Mark read**.

<llm-exclude>

<video class="lens-video" aria-label="A February bar is selected with a note, the agent recolors it orange, and Lens brings the updated chart into view" controls muted playsinline poster="./assets/first-change-poster.jpg" preload="metadata" src="./assets/first-change.mp4" width="3840" height="2088"></video>

</llm-exclude>

Read [How Lens works](./how-lens-works) to see what your agent received, or
[Troubleshooting](./troubleshooting) if a step went differently.
