"""Locate the marimo host that runs this process and the notebook it serves.

marimo publishes a host record for each live server. A kernel takes the one
whose process is itself or one of its ancestors, then finds its notebook in
that host's catalog by real file path.
"""

from __future__ import annotations

import os
import pathlib
from contextlib import closing

import msgspec
from marimo._core import protocol

from .transport import Endpoint, NoHost, open_catalog

# Lens reads the catalog through these narrow shapes, so a status or an
# operation a later host adds never hides the notebook.


class _Project(msgspec.Struct, frozen=True):
    id: str
    root: str | None


class _ProjectMessage(msgspec.Struct, frozen=True):
    project: _Project


class _Notebook(msgspec.Struct, frozen=True):
    id: str
    project_id: str
    path: str | None


class _NotebookMessage(msgspec.Struct, frozen=True):
    notebook: _Notebook


def local_host() -> protocol.HostRecord | None:
    """Find the live local server that owns this process, without contacting it."""

    import psutil
    from marimo._server.host.record import discover_hosts

    try:
        lineage = {process.pid for process in psutil.Process().parents()}
        lineage.add(os.getpid())
        return next(
            (record for record in discover_hosts() if record.process.pid in lineage),
            None,
        )
    except (OSError, psutil.Error):
        return None


def find_host(notebook: pathlib.Path) -> Endpoint:
    """Resolve the notebook by real path in its own server's catalog."""

    record = local_host()
    if record is None:
        raise NoHost("no marimo server that runs this kernel publishes a host record")
    notebook_id = _catalog_notebook(
        record.url, record.token, os.path.realpath(notebook)
    )
    if notebook_id is None:
        raise NoHost("the marimo server does not list this notebook file")
    return Endpoint(record.url, record.token, notebook_id)


LENS_PROMPT = """\
This notebook has marimo Lens, which keeps what people asked for here and the \
code that answered them. Before you answer or edit for any request about the \
notebook, read how to work with it, and follow that:
`{marimo} pair execute --notebook {notebook} --code \
'import marimo_lens; print(marimo_lens.skill().body)'`"""


def pair_prompt(endpoint: Endpoint) -> str:
    """marimo's pair prompt for `endpoint`'s notebook, and where to read the Lens skill.

    marimo's own prompt and `marimo pair --help` name no capability, so an
    agent paired with them alone edits before it learns that Lens is there.

    The address is the loopback one marimo publishes in the host record, so
    `marimo pair` finds the notebook and its local credential even when the
    browser reached the editor through a proxy or a tailnet name. The prompt
    names no token: `marimo pair` reads it from the host record.
    """

    from marimo._cli.pair.prompts import render_prompt
    from marimo._server.host import HOST_API_PATH

    url = endpoint.url.rstrip("/").removesuffix(HOST_API_PATH)
    pair = render_prompt(url=url, notebook_id=endpoint.notebook_id).rstrip()
    lens = LENS_PROMPT.format(marimo="uvx marimo@latest", notebook=endpoint.notebook_id)
    return f"{pair}\n\n{lens}\n"


def _catalog_notebook(url: str, token: str, wanted: str) -> str | None:
    roots: dict[str, str | None] = {}
    notebooks: list[_Notebook] = []
    with closing(open_catalog(url, token)) as frames:
        for frame in frames:
            if frame.name == "ready":
                break
            if frame.name == "project":
                project = msgspec.json.decode(frame.data, type=_ProjectMessage).project
                roots[project.id] = project.root
            elif frame.name == "notebook":
                notebooks.append(
                    msgspec.json.decode(frame.data, type=_NotebookMessage).notebook
                )
        else:
            raise NoHost("the marimo server ended its catalog stream before ready")
    for found in notebooks:
        root = roots.get(found.project_id)
        if (
            root is not None
            and found.path is not None
            and os.path.realpath(os.path.join(root, found.path)) == wanted
        ):
            return found.id
    return None
