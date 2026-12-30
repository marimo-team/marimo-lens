"""Read Lens context and records of notebook files: the `marimo-lens` command."""

from __future__ import annotations

import argparse
import io
import json
import pathlib
import sys
from collections.abc import Sequence
from typing import Any

from . import evaluation
from ._compose.files import FileLens, Selection, check_notebook, notebook_session
from ._core.errors import LensError
from ._core.record.status.rows import MAX_HISTORY_ROWS
from ._core.record.status.wording import edit_title, shown_reach
from ._core.schema.selection import anchor_at
from ._core.types import CutReader


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # A pipe on Windows takes the code page, which cannot hold every note.
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="marimo-lens")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser(
        "check",
        help="Check each notebook's Lens record against the notebook file.",
        description=(
            "Run the LR rules on each notebook's Lens record. Exit with 1 when "
            "a warning is found and 2 when a notebook cannot be loaded."
        ),
    )
    check.add_argument("notebooks", nargs="+", type=pathlib.Path)
    check.add_argument("--json", action="store_true", help="Print JSON Lines.")
    _add_context_command(commands)
    arguments = parser.parse_args(argv)
    if arguments.command == "context":
        return _context(parser, arguments)

    status = 0
    for notebook in arguments.notebooks:
        try:
            diagnostics = check_notebook(notebook)
        except ValueError as error:
            print(f"{notebook}: {error}", file=sys.stderr)
            status = 2
            continue
        for diagnostic in diagnostics:
            if arguments.json:
                print(json.dumps({"file": str(notebook), **diagnostic}))
            else:
                print(
                    f"{notebook}: {diagnostic['code']} {diagnostic['name']} "
                    f"[{diagnostic['severity']}] {diagnostic['message']}"
                )
            if diagnostic["severity"] == "warning" and status == 0:
                status = 1
    return status


def _add_context_command(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    context = commands.add_parser(
        "context",
        help="Print the Lens context for a selection on a notebook file.",
        description=(
            "Load the notebook as a new kernel would, without running it, and "
            "print the context a Lens gives an agent for the selection: the "
            "brief, the standalone text, the recorded history of the selected "
            "cells, or the cut the brief renders as JSON. Exit with 2 when the notebook "
            "cannot be loaded or a selection is invalid."
        ),
    )
    context.add_argument("notebook", type=pathlib.Path)
    selection = context.add_argument_group(
        "selection", "Describe the selection the analyst made on a cell's output."
    )
    selection.add_argument(
        "--cell", required=True, help="The selected cell's name or ID."
    )
    selection.add_argument("--note", default="", help="The analyst's note.")
    selection.add_argument(
        "--at",
        type=_at,
        help=(
            "X,Y for a point or X,Y,WIDTH,HEIGHT for a region, in fractions of "
            "the output. Omit it to mark the whole output."
        ),
    )
    selection.add_argument(
        "--dom-hint",
        type=_json_object,
        metavar="JSON",
        help='The element under the mark, such as \'{"tag": "rect", "ariaLabel": "Central"}\'.',
    )
    selection.add_argument(
        "--image", type=pathlib.Path, metavar="PNG", help="The PNG the analyst saw."
    )
    context.add_argument(
        "--record",
        type=pathlib.Path,
        metavar="PATH",
        help="Read this record file instead of the one beside the notebook.",
    )
    context.add_argument(
        "--all",
        action="store_true",
        help=(
            "With --format history, list the recorded requests and edits on "
            f"every cell of the notebook, at most the newest {MAX_HISTORY_ROWS}."
        ),
    )
    context.add_argument(
        "--format",
        choices=("brief", "dataflow", "history", "text", "json"),
        default="brief",
        help=(
            "brief (the default), dataflow for every cell upstream with its "
            "lines, history for the earlier requests in full, at most the "
            f"newest {MAX_HISTORY_ROWS}, text for the "
            "code of every relevant cell, or json for the cut: the facts the "
            "brief renders, as data."
        ),
    )


def _context(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> int:
    if arguments.all and arguments.format != "history":
        parser.error(
            "--all lists every recorded request, so use it with --format history."
        )

    notebook: pathlib.Path = arguments.notebook
    if arguments.record is not None and not arguments.record.is_file():
        print(
            f"{arguments.record}: No record file here. Leave out --record to read "
            "the one beside the notebook.",
            file=sys.stderr,
        )
        return 2
    try:
        session = notebook_session(
            notebook,
            Selection(
                cell=arguments.cell,
                note=arguments.note,
                at=arguments.at,
                dom_hint=arguments.dom_hint,
                image=arguments.image,
            ),
            record=arguments.record,
        )
        lens = FileLens(
            session,
            reader=CutReader(
                kind="cli",
                image=None
                if arguments.image is None
                else str(arguments.image.absolute()),
            ),
        )
        output = _render(lens, arguments.format, everything=arguments.all)
    except (ValueError, OSError, LensError) as error:
        print(f"{notebook}: {error}", file=sys.stderr)
        return 2
    if output:
        print(output)
    return 0


def _render(lens: FileLens, form: str, *, everything: bool = False) -> str:
    if form == "brief":
        return lens.brief()
    if form == "dataflow":
        return lens.dataflow()
    if form == "text":
        return lens.text()
    if form == "history":
        every = lens.history()
        if everything:
            return _history_text(every, every, scope="in this notebook")
        rows = lens.history(lens.current)
        text = _history_text(rows, [*every, *rows], scope="on these cells or upstream")
        listed = {_row_key(row) for row in rows}
        others = sum(1 for row in every if _row_key(row) not in listed)
        if others:
            # A full read may leave older rows out, so the count is a floor.
            full = len(every) == MAX_HISTORY_ROWS
            text += (
                f"\n\n{'At least ' if full else ''}{others} other recorded "
                + ("request changed" if others == 1 else "requests changed")
                + " only cells outside these cells and their upstream. "
                "`--format history --all` lists "
                + (
                    f"the newest {MAX_HISTORY_ROWS}."
                    if full
                    else "every recorded request."
                )
            )
        return text
    return json.dumps(evaluation.cut(lens), indent=2, ensure_ascii=False)


def _row_title(row: Any) -> str:
    if row["channel"] == "edit":
        return edit_title(row["at"], row["serving"])
    return row["label"] or row["id"]


def _row_key(row: Any) -> tuple[str, str]:
    """One row of history. A request resolved twice has a row per resolution."""

    return row["id"], row["at"] if row["channel"] == "edit" else row["opening"]


def _history_text(rows: Sequence[Any], known: Sequence[Any], *, scope: str) -> str:
    """The recorded requests and edits, oldest first, each with its changes.

    A request shows its actors, standing, note, and summary. An edit shows when
    it happened and the requests that stayed unresolved around it. `known`
    are the rows that title the request or edit a change names in
    `changedBy`, which may lie outside `rows`.
    """

    if not rows:
        return f"No earlier requests {scope}."
    labels = {row["id"]: _row_title(row) for row in known}
    blocks = []
    for row in rows:
        title = _row_title(row)
        if row["channel"] == "edit":
            lines = [f"## {row['id']} ({title})", "No request, no known author."]
        else:
            lines = _request_lines(row, title)
        if not row["changes"]:
            lines.append("- Changed no cells.")
        for change in row["changes"]:
            where = (
                f"`{change['cellId']}`"
                if change["cellId"]
                else "a cell Lens cannot locate"
            )
            if change["name"]:
                where += f" ({change['name']})"
            if reach := shown_reach(change):
                where += f", {reach}"
            by = change["changedBy"]
            by = f" by {labels.get(by, by)}" if by else ""
            effect = change["effect"]
            effect = f", {effect}" if effect not in (None, "reaches") else ""
            lines.append(f"- {change['status']} on {where}{by}{effect}")
            for statement in change["statements"]:
                now = statement["now"]
                if statement["movedTo"]:
                    now += " to " + ", ".join(f"`{c}`" for c in statement["movedTo"])
                if statement["editedTo"] is not None:
                    now += f" to `{statement['editedTo']}`"
                lines.append(
                    f"  - {statement['change']}, now {now}: `{statement['code']}`"
                )
        blocks.append("\n".join(lines))
    if len(rows) == MAX_HISTORY_ROWS:
        blocks.append(
            f"History lists the newest {MAX_HISTORY_ROWS} recorded requests and edits."
        )
    return "\n\n".join(blocks)


def _request_lines(row: Any, title: str) -> list[str]:
    resolved = row["resolvedAt"][:16].replace("T", " ")
    lines = [f"## {title} ({row['channel']}, {resolved})"]
    lines.append(
        "Asked by: "
        + (row["author"]["name"] if row["author"] else "not recorded")
        + ". Resolved by: "
        + (row["resolvedBy"]["name"] if row["resolvedBy"] else "not recorded")
        + "."
    )
    standing = row["standing"]
    lines.append(
        "Standing: unset."
        if standing is None
        else f"Standing: {standing['value']} by {standing['author']['name']}, "
        f"{standing['setAt'][:16].replace('T', ' ')}."
        + (
            f" They said: {json.dumps(standing['quote'], ensure_ascii=False)}"
            if standing["quote"]
            else ""
        )
    )
    proposal = row["proposal"]
    if proposal is not None:
        lines.append(
            f"Proposed standing: {proposal['value']} by "
            f"{proposal['by']['name']}, unconfirmed. Quoted: "
            + json.dumps(proposal["quote"], ensure_ascii=False)
        )
    if row["note"]:
        lines.append(f"Note: {row['note']}")
    if row["summary"]:
        lines.append(f"Summary: {row['summary']}")
    return lines


def _at(value: str) -> tuple[float, ...]:
    try:
        place = tuple(float(part) for part in value.split(","))
        anchor_at(place)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "use X,Y for a point or X,Y,WIDTH,HEIGHT for a region inside the "
            "output, each a fraction of it from 0 to 1, such as 0.4,0.3"
        ) from None
    return place


def _json_object(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError(f"not JSON: {error}") from None
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError("must be a JSON object")
    return parsed


if __name__ == "__main__":
    sys.exit(main())
