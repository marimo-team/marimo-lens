"""Read and resolve Lens requests on notebook files, with no kernel or browser.

`read()` returns a `FileLens` with the reads of a live `Lens`. `resolve()`
resolves one request between two saved states of a notebook and writes it to
the notebook's record.

Examples:
    ```python
    from marimo_lens import files

    lens = files.read("sales.py", files.Selection(cell="net", note="Too low?"))
    print(lens.brief())
    ```
"""

from ._compose.files import ChatRequest, FileLens, Selection, read, resolve

__all__ = ["ChatRequest", "FileLens", "Selection", "read", "resolve"]
