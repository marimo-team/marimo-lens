---
title: Pair an agent
description: Connect Claude Code, Codex, OpenCode or Antigravity to a notebook so it receives your requests from Lens.
---

# Pair an agent

Pair a coding agent with your notebook, and every selection you send goes
straight to it.

1. Press the list icon beside **Select**, then **Copy agent prompt**.
2. Paste the prompt into your agent.
3. Wait for the list icon's tooltip to name your agent, such as "Claude Code
   connected".

The prompt points the agent at your notebook through
[marimo pair](https://docs.marimo.io/guides/generate_with_ai/marimo_pair/) and
tells it to read the Lens skill, which covers how to read requests and reply.

This works with Claude Code on macOS and Linux, Codex, OpenCode 2.0 and
Antigravity. Run the agent on the same machine as `marimo edit`.

## Pair every agent on a project

marimo's own **Pair an agent** prompt leaves Lens out. Add these lines to your
project's `CLAUDE.md` or `AGENTS.md`, and any paired agent reads the skill first:

```md
Our marimo notebooks use marimo Lens. Before you answer a request,
run this in the notebook's kernel and follow what it prints:
`import marimo_lens; print(marimo_lens.skill().body)`
```

## Use an agent that receives no messages

marimo's AI panel, apps and notebooks in the browser cannot receive requests.
Ask the agent to "address my Lens selection", and it reads the current one:

```python
import marimo_lens

lens = marimo_lens.connect()
print(lens.brief(lens.current))
```

## Check a delivery

The [requests list](./replies#follow-your-requests) shows where each request
went. **Sent** means that marimo delivered it. With no agent connected, requests
wait for the next one. A failed send goes out again when an agent connects or
you save another note.

## Connect behind a proxy

If you open marimo through a proxy or a tailnet name, the agent still needs the
server's local address:

```sh
marimo pair connect --notebook nb-7f3a2c --url http://127.0.0.1:2718
```

**Copy agent prompt** already uses this address. To stop sending requests to an
agent, run `marimo pair detach --notebook nb-7f3a2c`.
