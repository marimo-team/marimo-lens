"""Read marimo's host event streams as frames.

This is the one module that imports `marimo._cli.pair.client`. marimo keeps
that client for its own command line, so a public Python client replaces this
file and nothing beside it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from marimo._cli.pair.client import EventStream


@dataclass(frozen=True, slots=True)
class Endpoint:
    """A live marimo host and the ID of the notebook to follow there.

    `token` is the host's bearer credential. It stays out of `repr` and
    out of every prompt Lens shows.
    """

    url: str
    token: str = field(repr=False)
    notebook_id: str


class NoHost(Exception):
    """No notebook stream is reachable for the notebook."""


@dataclass(frozen=True, slots=True)
class Frame:
    """One event of a stream.

    `cursor` is where a later connection resumes after this event, or None
    when it needs a fresh snapshot.
    """

    name: str
    data: str
    cursor: str | None


class Frames:
    """An open stream. `close()` from any thread ends a blocked read."""

    def __init__(self, stream: EventStream, cursor: str | None) -> None:
        self._stream = stream
        self._cursor = cursor

    def __iter__(self) -> Iterator[Frame]:
        from marimo._cli.pair.client import iter_sse

        cursor = self._cursor
        for event in iter_sse(self._stream):
            # iter_sse() repeats the last ID on events the host sent without
            # one, so after a reset only the next `ready` starts a cursor.
            if event.name == "reset":
                cursor = None
            elif event.id is not None and (cursor is not None or event.name == "ready"):
                cursor = event.id
            yield Frame(event.name, event.data, cursor)

    def close(self) -> None:
        self._stream.close()


def open_notebook(
    endpoint: Endpoint,
    *,
    identity: str,
    kinds: Iterable[str],
    cursor: str | None = None,
    read_timeout: float,
) -> Frames:
    """Attach Lens to the notebook's stream, resuming from `cursor` when given.

    Raises:
        NoHost: The host no longer knows the notebook.
        Exception: The host refused the connection, or none was made.
    """

    from marimo._cli.pair.client import StaleNotebookError, open_events

    try:
        stream = open_events(
            url=endpoint.url,
            notebook=endpoint.notebook_id,
            token=endpoint.token,
            identity=identity,
            name="Lens",
            kind="lens",
            kinds=",".join(kinds),
            cursor=cursor,
            read_timeout=read_timeout,
        )
    except StaleNotebookError as error:
        raise NoHost(
            f"the marimo server no longer serves the notebook: {error}"
        ) from error
    return Frames(stream, cursor)


def open_catalog(url: str, token: str) -> Frames:
    """Open the host's catalog of projects and notebooks."""

    from marimo._cli.pair.client import open_response

    stream = open_response(
        method="GET",
        url=f"{url}/events?kinds=project,notebook",
        headers={"Authorization": f"Bearer {token}"},
        body=None,
        read_timeout=10,
    )
    return Frames(stream, None)
