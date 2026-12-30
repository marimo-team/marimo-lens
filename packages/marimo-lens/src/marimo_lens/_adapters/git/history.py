"""Read why a notebook's cells hold their code from the commits that wrote it.

`GitHistory` runs `git blame` on the notebook file, finds each cell's code
in the file, and returns one `IntentItem` for each run of a cell's lines one
commit wrote: its author, time, subject, and hash. Lines no commit holds yet
give none. While the file matches its last commit, `git log -L` follows
each of the first `MAX_FOLLOWED_CELLS` cells back, and a commit that
changed the cell but wrote none of its lines now gives a `replaced` item. A
`Lens-Request:` trailer in a commit message names the request it served. A
notebook outside a git repository, or a machine without git, gives no items.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime

from ..._core.identity import git_person
from ..._core.ports import CellCode, IntentItem

GIT_TIMEOUT_SECONDS = 5
UNCOMMITTED = "0" * 40
MAX_FOLLOWED_CELLS = 4
MAX_FOLLOWED_COMMITS = 16
TRAILER = "Lens-Request"
_DECORATOR = re.compile(r"^@app\.(cell|function|class_definition)\b")
# One commit per line: hash, author, email, time, subject, and trailer values.
_FORMAT = f"%H%x00%an%x00%ae%x00%at%x00%s%x00%(trailers:key={TRAILER},valueonly,separator=%x2C)"


@dataclass(frozen=True, slots=True)
class _Blame:
    commit: str
    author: str
    email: str
    time: str
    summary: str


class GitHistory:
    """The commits that wrote a notebook file's cells, as an `IntentSource`.

    `notebook` returns the notebook file, or None while it has no name.
    """

    name = "git"

    def __init__(self, notebook: Callable[[], pathlib.Path | None]) -> None:
        self._notebook = notebook

    def revision(self) -> str | None:
        """The notebook file's state with the repository's `HEAD`, or None outside one.

        Every move of `HEAD` appends to its reflog, so the reflog's size
        and time stand in for the commit, and a brief spawns no git while
        both hold. A repository that keeps no reflog asks git for `HEAD`.
        """

        path = self._notebook()
        if path is None or not path.is_file():
            return None
        found = _git_dir(path.parent)
        if found is None:
            return None
        head = _stamp(found / "HEAD")
        moved = _stamp(found / "logs" / "HEAD")
        if head is None:
            return None
        if moved is None:
            moved = _git(path, "rev-parse", "HEAD")
            if moved is None:
                return None
        return f"{head}:{moved.strip()}:{_stamp(path)}"

    def items(self, cells: Sequence[CellCode]) -> Sequence[IntentItem]:
        path = self._notebook()
        if path is None or not path.is_file():
            return []
        blamed = _blame(path)
        if not blamed:
            return []
        lines = [text for text, _blame in blamed]
        # `git log -L` reads the committed file, so its line numbers hold only
        # while the file on disk matches it.
        clean = all(blame.commit != UNCOMMITTED for _text, blame in blamed)
        located = [
            (cell, start, len(_code_lines(cell.code)))
            for cell in cells
            if (start := _locate(cell.code, lines)) is not None
        ]
        followed = located[:MAX_FOLLOWED_CELLS] if clean else []
        # Each `git log -L` waits on its own process, so they run together.
        with ThreadPoolExecutor(max_workers=MAX_FOLLOWED_CELLS) as pool:
            logs = dict(
                zip(
                    (cell.id for cell, _start, _count in followed),
                    pool.map(
                        lambda found: _log(path, found[1] + 1, found[1] + found[2]),
                        followed,
                    ),
                    strict=True,
                )
            )
        found: list[IntentItem] = []
        for cell, start, count in located:
            spans: dict[str, list[list[int]]] = {}
            for offset in range(count):
                blame = blamed[start + offset][1]
                if blame.commit == UNCOMMITTED:
                    continue
                runs = spans.setdefault(blame.commit, [])
                if runs and runs[-1][1] == offset:
                    runs[-1][1] = offset + 1
                else:
                    runs.append([offset + 1, offset + 1])
            log = logs.get(cell.id, {})
            for commit, runs in spans.items():
                blame = next(b for _text, b in blamed if b.commit == commit)
                whole = len(runs) == 1 and runs[0] == [1, count]
                found.extend(
                    IntentItem(
                        source="git",
                        cell_id=cell.id,
                        actor=git_person(blame.email, blame.author),
                        at=blame.time,
                        text=blame.summary,
                        reference=commit[:12],
                        lines=None if whole else (first, last),
                        request=log[commit][1] if commit in log else None,
                    )
                    for first, last in runs
                )
            found.extend(
                IntentItem(
                    source="git",
                    cell_id=cell.id,
                    actor=git_person(blame.email, blame.author),
                    at=blame.time,
                    text=blame.summary,
                    reference=commit[:12],
                    kind="replaced",
                    request=request,
                )
                for commit, (blame, request) in log.items()
                if commit not in spans
            )
        return sorted(found, key=lambda item: (item.cell_id, item.at), reverse=True)


def _git_dir(folder: pathlib.Path) -> pathlib.Path | None:
    """The git directory of the repository holding `folder`, found as git finds it.

    A worktree's `.git` is a file that names its git directory.
    """

    for parent in (folder, *folder.parents):
        marker = parent / ".git"
        if marker.is_dir():
            return marker
        if marker.is_file():
            try:
                text = marker.read_text(encoding="utf-8")
            except OSError:
                return None
            if text.startswith("gitdir:"):
                return (parent / text.removeprefix("gitdir:").strip()).resolve()
            return None
    return None


def _stamp(path: pathlib.Path) -> str | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def _git(path: pathlib.Path, *arguments: str) -> str | None:
    """Run git beside `path` and return what it printed, or None when it failed."""

    try:
        done = subprocess.run(
            ["git", *arguments],
            cwd=path.parent,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _log(
    path: pathlib.Path, first: int, last: int
) -> dict[str, tuple[_Blame, str | None]]:
    """The commits that changed lines `first` to `last`, newest first, with their trailer."""

    printed = _git(
        path,
        "log",
        f"-L{first},{last}:{path.name}",
        "-s",
        f"--format={_FORMAT}",
        f"-n{MAX_FOLLOWED_COMMITS}",
    )
    found: dict[str, tuple[_Blame, str | None]] = {}
    for line in (printed or "").splitlines():
        parts = line.split("\x00")
        if len(parts) != 6:
            continue
        commit, author, email, time, summary, trailer = parts
        when = datetime.fromtimestamp(int(time or "0"), tz=UTC).isoformat()
        found[commit] = (
            _Blame(commit, author, email, when, summary),
            trailer.split(",")[0].strip() or None,
        )
    return found


def _blame(path: pathlib.Path) -> list[tuple[str, _Blame]]:
    """Each line of the file with the commit that last wrote it."""

    printed = _git(path, "blame", "--line-porcelain", "--", path.name)
    if printed is None:
        return []
    found: list[tuple[str, _Blame]] = []
    fields: dict[str, str] = {}
    commit = ""
    for line in _code_lines(printed):
        if line.startswith("\t"):
            when = datetime.fromtimestamp(int(fields.get("author-time", "0")), tz=UTC)
            found.append(
                (
                    line[1:],
                    _Blame(
                        commit=commit,
                        author=fields.get("author", ""),
                        email=fields.get("author-mail", "").strip("<>"),
                        time=when.isoformat(),
                        summary=fields.get("summary", ""),
                    ),
                )
            )
            fields = {}
        elif not fields and " " in line and len(line.split(" ", 1)[0]) == 40:
            commit = line.split(" ", 1)[0]
            fields["commit"] = commit
        else:
            key, _, value = line.partition(" ")
            fields[key] = value
    return found


def _locate(code: str, lines: Sequence[str]) -> int | None:
    """The index of the file line where `code` starts as one cell's code."""

    wanted = [line.rstrip() for line in _code_lines(code)]
    if not code:
        return None
    for start, indented in _cell_starts(lines):
        found = lines[start : start + len(wanted)]
        shown = [_dedent(line) if indented else line.rstrip() for line in found]
        if shown == wanted:
            return start
    return None


def _code_lines(text: str) -> list[str]:
    """Split where Python and git end a line, which `str.splitlines()` does not."""

    return text.removesuffix("\n").split("\n")


def _cell_starts(lines: Sequence[str]) -> Iterator[tuple[int, bool]]:
    """Where each cell's code starts in a marimo file, and whether it is indented.

    An `@app.cell` holds its code as the body of a function, after the
    `def` line or lines. An `@app.function` or `@app.class_definition` is
    its own code, unindented, from the line after the decorator.
    """

    for index, line in enumerate(lines):
        match = _DECORATOR.match(line)
        if match is None:
            continue
        if match.group(1) != "cell":
            yield index + 1, False
            continue
        body = index + 1
        while body < len(lines) and not lines[body].rstrip().endswith(":"):
            body += 1
        yield body + 1, True


def _dedent(line: str) -> str:
    return (line.removeprefix("    ")).rstrip()
