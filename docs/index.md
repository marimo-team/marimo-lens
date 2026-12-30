---
layout: home
title: "marimo-lens: Point at notebook outputs for your coding agent"
titleTemplate: false

hero:
  text: 'Let your agent see <span class="lens-hero-focus">what you see<span class="lens-hero-selection-box" aria-hidden="true"></span></span>.'
  tagline: Lens lets you attach a note to any result in your marimo notebook and gives your agent access to the code, dependencies and earlier requests for that result.
  image:
    light: /brand/marimo-lens-lockup-vertical-light.svg
    dark: /brand/marimo-lens-lockup-vertical-dark.svg
    alt: marimo-lens
  actions:
    - theme: brand
      text: Get started
      link: ./getting-started
    - theme: alt
      text: How Lens works
      link: ./how-lens-works
---

<llm-only>

# marimo-lens

Lens lets you attach a note to any result in your [marimo](https://marimo.io/)
notebook and gives your agent access to the code, dependencies and earlier
requests for that result.

</llm-only>

<llm-exclude>

<video class="lens-video" aria-label="An analyst drags over a spike in a chart and asks for an explanation. The agent adds a chart and a gallery that explain it." controls muted playsinline poster="/lens-demo-poster.jpg" preload="metadata" src="/lens-demo-min.mp4" width="3592" height="2160"></video>

</llm-exclude>

<div class="lens-highlights">

**Point at your output.** Click a bar, drag over table rows or pick lines of code,
and write what you want. [Select outputs](./selections)

**Skip the explaining.** You don't have to describe the plot or look up cell
names. Lens gives your agent your note, an image of your selection, and the cells
that computed the result with their upstream dependencies.
[How Lens works](./how-lens-works)

**Keep track of earlier requests.** Lens records who requested each code change.
Your agent is instructed to ask you before reverting a change that a colleague
requested. [Earlier requests](./how-lens-works#earlier-requests)

**Review replies in the notebook.** Your agent's summary of its changes appears
below the output you selected. [Review replies](./replies)

</div>
