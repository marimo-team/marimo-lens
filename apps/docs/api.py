"""Build the Python API reference from the same docstrings marimo shows."""

from __future__ import annotations

import inspect
import re
from textwrap import dedent

import marimo_lens
from marimo_lens import Lens, evaluation, files

PREFIXES: dict[object, str] = {
    Lens: "Lens.",
    files: "files.",
    evaluation: "evaluation.",
}
# Characters that fit a line of code on the page.
WIDTH = 66
SECTIONS = re.compile(r"^(Args|Attributes|Examples|Raises|Returns):$", re.MULTILINE)


def signature(name: str, value: object) -> str:
    if not callable(value) or value in (
        Lens,
        marimo_lens.Mark,
        marimo_lens.Request,
        marimo_lens.LensError,
    ):
        return ""
    sig = inspect.signature(value)
    parameters = [p for p in sig.parameters.values() if p.name != "self"]
    if isinstance(value, type):
        sig = sig.replace(return_annotation=inspect.Signature.empty)
    sig = sig.replace(parameters=parameters)
    text = f"{name}{sig}"
    if len(text) > WIDTH and parameters:
        *arguments, returned = _lines(sig)
        text = "\n".join([f"{name}(", *arguments, returned])
    for hint in [*(p.annotation for p in parameters), sig.return_annotation]:
        if isinstance(hint, str):
            text = text.replace(repr(hint), hint)
    return text


def _lines(sig: inspect.Signature) -> list[str]:
    """One line per parameter, then the closing line with the return type."""

    lines: list[str] = []
    for parameter in sig.parameters.values():
        if parameter.kind is parameter.KEYWORD_ONLY and not any(
            line.startswith("    *") for line in lines
        ):
            lines.append("    *,")
        lines.append(f"    {parameter},")
    returns = str(sig.replace(parameters=[])).removeprefix("()")
    return [*lines, f"){returns}"]


def entry(owner: object, name: str) -> None:
    prefix = PREFIXES.get(owner, "")
    value = inspect.getattr_static(owner, name)
    print(f"### `{prefix}{name}`\n")
    if shown := signature(f"{prefix.lower()}{name}", value):
        print(f"```py\n{shown}\n```\n")
    doc = inspect.getdoc(value)
    if not doc:
        raise ValueError(f"Missing docstring for {prefix}{name}")
    chunks = SECTIONS.split(doc)
    print(chunks[0].strip(), end="\n\n")
    for title, body in zip(chunks[1::2], chunks[2::2], strict=True):
        content = dedent(body).strip()
        if title in ("Args", "Attributes", "Raises"):
            print(f"**{'Parameters' if title == 'Args' else title}**\n")
            content = re.sub(
                r"^([^\s:][^:\n]*): ", r"- `\1` ", content, flags=re.MULTILINE
            )
        print(content, end="\n\n")


def group(title: str, owner: object, *names: str) -> None:
    print(f"## {title}\n")
    for name in names:
        entry(owner, name)


if __name__ == "__main__":
    group(
        "Mount and connect",
        marimo_lens,
        "mount",
        "mounted",
        "automatic_lens",
        "connect",
        "add_lens_cell",
        "skill",
    )
    group("Requests and marks", marimo_lens, "Request", "Mark", "Author", "LensError")
    group("Lens", Lens, "requests", "current", "marks", "record", "dom_selector")
    group("Read a request", Lens, "brief", "dataflow", "history", "text", "check")
    group(
        "Work on a request",
        Lens,
        "open_request",
        "cell_image",
        "mark",
        "comment",
        "unmark",
        "reveal",
        "resolve",
        "propose_standing",
        "close",
    )
    group("Notebook files", files, "read", "Selection", "ChatRequest", "resolve")
    group("Evaluation", evaluation, "cut", "Policy", "render_brief")
