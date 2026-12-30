"""The core, the memory adapters, and the headless root run with no host library.

A fresh interpreter blocks every host library at import and loads the
package's modules without its `__init__`, which imports marimo for the
public API. It then runs a request's whole life on the scripted notebook.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import marimo_lens

PACKAGE = pathlib.Path(marimo_lens.__file__).parent

SCRIPT = """
import importlib.abc, json, sys, types

BLOCKED = {"marimo", "anywidget", "traitlets", "psutil", "msgspec", "agent_plugins"}

class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in BLOCKED:
            raise ImportError(f"{name} is blocked")
        return None

sys.meta_path.insert(0, Block())
package = types.ModuleType("marimo_lens")
package.__path__ = [sys.argv[1]]
sys.modules["marimo_lens"] = package

from marimo_lens._compose.headless import headless
from marimo_lens._core.ports import Cause
from marimo_lens._core.request import Author

lens = headless([("load", "sales = [120, 95, -30]"), ("net", "net = sum(sales)")])
request = lens.select("net", "Drop the refunds")
lens.notebook.edit(
    "net",
    "net = sum(sale for sale in sales if sale > 0)",
    cause=Cause(run="run-1"),
)
lens.resolve(
    lens.requests[request.id],
    summary="Refunds are out.",
    author=Author("Claude", color="crimson"),
)
print(json.dumps({
    "loaded": sorted(name.partition(".")[0] for name in sys.modules if name.partition(".")[0] in BLOCKED),
    "history": [(row["id"], row["changes"][0]["status"]) for row in lens.history()],
}))
"""


def test_a_request_resolves_with_marimo_and_every_host_library_blocked() -> None:
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(PACKAGE)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["loaded"] == []
    assert result["history"] == [["selection-1", "present"]]
