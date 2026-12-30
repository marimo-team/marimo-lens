"""Find who is at the keyboard: by their git identity, else by their login.

The git author email identifies a person across machines and logins, so a
shared login such as a hosted server's `jovyan` still tells two people
apart. The record keeps a digest of the email, never the email itself. A
machine without git, or a folder whose git config names no email, falls back
to the operating-system user.
"""

from __future__ import annotations

import getpass
import pathlib
import subprocess

from ..._core.identity import git_person, os_person
from ..._core.record.lines import RecordActor

GIT_TIMEOUT_SECONDS = 2


def analyst(folder: pathlib.Path | None = None) -> RecordActor:
    """The person who runs the kernel, by git identity in `folder` or by login."""

    email = _git_config("user.email", folder)
    if email:
        return git_person(email, _git_config("user.name", folder) or _login())
    return os_person(_login())


def _login() -> str:
    try:
        return getpass.getuser()
    # Before Python 3.13, a missing name raises whatever the lookup raised, such
    # as ImportError on Windows, which has no `pwd` module.
    except (ImportError, OSError, KeyError, TypeError, ValueError):
        return "Analyst"


def _git_config(key: str, folder: pathlib.Path | None) -> str | None:
    try:
        done = subprocess.run(
            ["git", "config", "--get", key],
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = done.stdout.strip()
    return value if done.returncode == 0 and value else None
