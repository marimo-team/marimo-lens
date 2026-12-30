# Set up Lens for a live notebook

Use the notebook's code-mode integration to discover kernels, run
scratchpad calls and edit cells. Read `help(cm)` for the installed host
contract. Use the [core skill](../SKILL.md) for requests and replies.

To read the skill before connecting, run the following in a terminal.
[uvx](https://docs.astral.sh/uv/guides/tools/) can download packages
into an isolated environment. The notebook needs its own installation.

```console
uvx --with marimo-lens agent-plugins read marimo-lens
```

If the kernel runs a different version, get its skill in that kernel.

```python
import marimo_lens

print(marimo_lens.skill().body)
```

## Run Lens through marimo pair

[marimo pair](https://marimo.io/pair) connects a terminal agent to a live
notebook. Use the command that started the session. Check its `--help`
for authentication and first-call requirements. Run `marimo pair list`
and set `NOTEBOOK_ID` to the selected ID before executing the block.

```bash
marimo pair execute --notebook "$NOTEBOOK_ID" --file - <<'PY'
import marimo_lens

lens = marimo_lens.connect()
print(lens.requests)
PY
```

The ID survives reloads and kernel restarts. After a restart, run the cell
that imports marimo before connecting. If the browser identifies a
reader tab, use the editor tab or choose **Take over** to transfer
editing control and keep the kernel.

Read printed text in the JSON result's `stdout`, and the rendered
last expression in `output`. If `success` is false, inspect `stderr` for
the [Lens error code](workflow.md#operation-recovery). On an unknown
outcome, check open requests and history before retrying a mutation.
A successful resolution closes its opening.

Send one execution per notebook at a time. Calls to independent notebooks
can run concurrently. A remote kernel writes temporary files on its own
machine. Use a shared filesystem or return a PNG directly to marimo's
chat.

## Install in a running notebook

When Lens is absent from the active kernel's environment, use its code-mode
package API after reading the installed help.

```python
import marimo._code_mode as cm

async with cm.get_context() as ctx:
    ctx.packages.add("marimo-lens")
```

After installation, check capabilities in a fresh call and load the
kernel's skill. Follow the project's dependency policy for durable
installation. If import fails, check the package diagnostic and
`sys.executable` in the kernel.

## Choose the mounted target scope

Try `connect()` first. If a mount is pending, let it finish. Otherwise
follow the [mounting instructions](../SKILL.md#mounting-and-deeper-reference)
to add a cell. The cell displays the notebook's Lens with the settings
from its files.

Notebook outputs are selectable by default. For a host page, follow
its selector policy. Pick distinct light-DOM roots for additional
regions and let Lens follow interactions into open shadow trees.
For example, to include a report, use this setting in the nearest
`pyproject.toml` or notebook script metadata.

```toml
[tool.marimo-lens]
dom_selector = "#report"
```

Call `marimo_lens.mount()` to apply changes in place. Check that the
dock appears and that the intended [targets](targets.md) are selectable.

Change recording settings only at the analyst's request. **Stop writing**
keeps the record in memory for the rest of this kernel. For a lasting change,
set `record = "session"` in the same table. The notebook's script metadata
takes precedence over `pyproject.toml`.
