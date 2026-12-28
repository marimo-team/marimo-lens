"""Name the people, agents, and notebook file the record speaks of.

Each actor carries an identity from one source, and the rule for acting
compares identities, never names: two people who share a login name are two
people when their git emails differ, and one person on two machines is one
person when their git email matches. An actor known only by a name someone
gave, such as the `author` of a chat request, has the `name` source.
Actors from different sources never match, so the rule treats an earlier
request as someone else's when it cannot tell.
"""

from __future__ import annotations

import hashlib

from .bounds import utf16_prefix
from .record.lines import RecordActor

MAX_ACTOR_NAME = 64

FILE = RecordActor(kind="file", source="file", id="notebook", name="the notebook file")


def git_person(email: str, name: str) -> RecordActor:
    """A person by their git author email, which the record keeps only as a digest."""

    digest = hashlib.sha256(email.strip().casefold().encode()).hexdigest()[:16]
    return RecordActor(kind="person", source="git", id=digest, name=_label(name))


def os_person(user: str) -> RecordActor:
    """A person by their operating-system user name."""

    return RecordActor(kind="person", source="os", id=user, name=_label(user))


def named_person(name: str, *, analyst: RecordActor | None = None) -> RecordActor:
    """A person known by the name someone gave, or `analyst` when the name is theirs."""

    if analyst is not None and analyst.name.casefold() == name.strip().casefold():
        return analyst
    return RecordActor(
        kind="person", source="name", id=name.strip().casefold(), name=_label(name)
    )


def agent(name: str, *, agent_id: str | None = None) -> RecordActor:
    """An agent, by the ID marimo addresses it by when Lens knows it, else by its name."""

    if agent_id is not None:
        return RecordActor(kind="agent", source="agent", id=agent_id, name=_label(name))
    return RecordActor(
        kind="agent", source="name", id=name.strip().casefold(), name=_label(name)
    )


def _label(name: str) -> str:
    return utf16_prefix(name.strip() or "Someone", MAX_ACTOR_NAME)
