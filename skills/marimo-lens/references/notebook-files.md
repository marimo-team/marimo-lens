# Read Lens requests from a notebook file

Use the notebook file and its record when there is no live kernel.
Reading a file brief leaves work status unchanged.

```console
marimo-lens context analysis.py --cell revenue_chart --note "Central looks off"
```

`--cell` takes the cell's name or ID and `--note` the analyst's words. Add
`--at X,Y` only for a point the analyst marked, in fractions of the output,
and `--image PNG` for the view they saw. Without a mark the selection covers
the whole output.

Read the file lines named in the brief, then choose a format for the
remaining question.

- `--format dataflow` traces upstream definitions, references and
  outside readers.
- `--format history` lists relevant recorded requests and changes.
  Inspect standing separately from code status. Use `--all` to include
  other cells.
- `--format text` includes relevant source within the text budget.

Cell states can come from a matching saved session. After source or
metadata changes, verify against a fresh run before making runtime
claims. `marimo export session analysis.py` executes the notebook and
saves a session. Run it only for trusted code you may execute.

Use `files.read()` for the same read-only workflow in Python.

```python
from marimo_lens import files

lens = files.read(
    "analysis.py",
    files.Selection(cell="revenue_chart", note="Central looks off"),
)
print(lens.brief())
print(lens.history(lens.current))
```
