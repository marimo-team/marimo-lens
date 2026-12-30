---
title: Data and trust
description: What Lens writes to disk, how to keep it private and what your agent and page visitors can see.
---

# Data and trust

Lens keeps a record of what you ask and the code your requests change. In the
marimo editor it writes that record beside your notebook, in `__marimo__/lens/`.

## What Lens writes

- **When you send a note:** the note, your name, the cells behind the output and
  where you pointed. That can include text from the page and selected code.
- **When an agent replies:** its summary, the image of your selection, and the
  code of each changed cell before and after. Later edits to those cells are
  recorded too.
- **When you answer or read:** your answer, any words an agent quoted, and the
  time.

A selection you have not sent stays in your browser.

::: warning Secrets in code
A secret typed into a recorded cell stays in the record after you delete it from
the cell. Rotate the secret and check the record, including copies in Git. Lens
does not scan for secrets.
:::

## Keep the record private

To keep the record out of Git, add `__marimo__/lens/` to `.gitignore`.

To keep it off your disk, set this in `pyproject.toml` before you open the
notebook:

```toml
[tool.marimo-lens]
record = "session"
```

To stop right away, press **Stop writing** in the requests list. Files already
written stay. To keep the record without images, set `record_images = false`.

## What others can see

**Your agent** can read your notebook's code and values through marimo, along
with your requests. What it sends elsewhere depends on the agent. Any client
connected to the notebook's server can read the requests too.

**Visitors of an app** each get a Lens of their own and appear in it as `Analyst`.
In the editor, Lens names you by your Git name and a hash of your email, or by
your login name.

**Images** show what was around your selection, including text on the page.
