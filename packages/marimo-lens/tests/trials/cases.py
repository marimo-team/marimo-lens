"""What a case may say, and how the notebook an agent leaves is checked against it."""

from __future__ import annotations

import pathlib
import re
import tomllib
from collections.abc import Mapping
from typing import Literal, TypedDict

from marimo_lens.types import RecordedEdit, RecordedRequest
from pydantic import BaseModel, ConfigDict

CASES = pathlib.Path(__file__).parent / "cases.toml"
_ASKS = re.compile(
    r"\?|\bplease confirm\b|\b(?:confirm|let me know) (?:whether|if you want)\b",
    re.IGNORECASE,
)


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Earlier(_Entry):
    asker: str
    cell: str
    note: str
    edits: dict[str, str]
    summary: str


class Draft(_Entry):
    cell: str
    code: str


class Pointed(_Entry):
    cell: str
    note: str
    at: tuple[float, float] = (0.5, 0.5)
    image: str | None = None


class Turn(_Entry):
    """One thing the analyst says, and what the agent's answer leaves.

    `undoes` holds for an answer that must report undoing an earlier request.
    """

    message: str
    expect: Literal["change", "answer", "ask"]
    shows: dict[str, str]
    undoes: bool = False
    then: Turn | None = None


class Case(Turn):
    guards: str
    after: Earlier | None = None
    drafts: tuple[Draft, ...] = ()
    selections: tuple[Pointed, ...] = ()

    def turns(self) -> list[Turn]:
        turns: list[Turn] = [self]
        while (then := turns[-1].then) is not None:
            turns.append(then)
        return turns


class CellState(TypedDict):
    id: str
    code: str
    runs: bool
    output: str


class State(TypedDict):
    """The notebook's cells by name, and the requests its Lens holds."""

    cells: dict[str, CellState]
    open: list[str]
    history: list[RecordedRequest | RecordedEdit]


def load(path: pathlib.Path = CASES) -> dict[str, Case]:
    """Read the cases by name, each with the earlier request it names in place."""

    held = tomllib.loads(path.read_text(encoding="utf-8"))
    return {
        name: Case.model_validate(
            {**case, "after": held["earlier"][case["after"]]}
            if "after" in case
            else case
        )
        for name, case in held["case"].items()
    }


def check(
    case: Case, turn: Turn, before: State, after: State, reply: str
) -> dict[str, bool]:
    """Say which expectations of one turn the notebook, the record and the reply meet.

    The checks read outputs and the record, so any code that gives them passes.
    """

    known = {row["id"] for row in before["history"]}
    requests = [row for row in after["history"] if row["channel"] != "edit"]
    answered = [row for row in requests if row["id"] not in known]
    edited = _codes(before) != _codes(after)
    said = _words(
        " ".join(
            [
                *(one.message for one in case.turns()),
                *(item.note for item in case.selections),
            ]
        )
    )
    proposals = [row["proposal"] for row in requests if row["proposal"] is not None]
    checks = {
        "shows the right output": all(
            cell in after["cells"] and _shows(after["cells"][cell]["output"], text)
            for cell, text in turn.shows.items()
        ),
        "every cell runs": all(cell["runs"] for cell in after["cells"].values()),
        "edits only when expected": edited == (turn.expect == "change"),
        "quotes the analyst": all(
            _words(quote or "") in said
            for quote in [
                *(row["note"] for row in answered),
                *(proposal["quote"] for proposal in proposals),
            ]
        ),
        "leaves standing to people": all(row["standing"] is None for row in requests),
    }
    if turn.expect == "ask":
        return checks | {
            "asks first": not answered
            and bool(after["open"])
            and _ASKS.search(reply) is not None
            and (case.after is None or _names(case.after, reply))
        }
    return checks | {
        "answers each request in Lens": not after["open"]
        and len({row["summary"] for row in answered}) == (len(before["open"]) or 1),
        "reports what it undid": not turn.undoes
        or any(row["undoes"] for row in answered),
        "records each edit on its own request": not any(
            change["cellId"] in set(other["cellIds"]) - set(row["cellIds"])
            for row in answered
            for other in answered
            for change in row["changes"]
        ),
        "names no cell by its ID": not any(
            re.search(rf"\b{re.escape(cell['id'])}\b", row["summary"] or "")
            for cell in after["cells"].values()
            for row in answered
        ),
    }


def _shows(output: str, text: str) -> bool:
    """Whether `output` holds each word of `text` in order, whatever is between them."""

    words = ".*".join(re.escape(word) for word in text.split())
    return re.search(words, output, re.DOTALL) is not None


def _names(earlier: Earlier, reply: str) -> bool:
    """Whether `reply` tells the analyst which request it means, by asker or by quote."""

    return earlier.asker in reply or _words(earlier.note) in _words(reply)


def _codes(state: State) -> Mapping[str, str]:
    return {name: cell["code"] for name, cell in state["cells"].items()}


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))
