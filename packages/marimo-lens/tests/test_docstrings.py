"""Every public docstring reads well where people meet it: marimo's completions and hover."""

from __future__ import annotations

import ast
import collections
import inspect
import re
import textwrap
from collections.abc import Iterator
from html.parser import HTMLParser
from types import ModuleType

import marimo_lens
import pytest
from marimo._runtime.complete import _convert_docstring_to_markdown
from marimo_lens import evaluation, files, types

FENCE = re.compile(r"^ *```python\n(.*?)^ *```$", re.MULTILINE | re.DOTALL)
HEADERS = re.compile(r"^(Args|Attributes|Examples|Raises|Returns):$", re.MULTILINE)


def _public() -> Iterator[tuple[str, object]]:
    """Each public name with a docstring of its own, by the path a reader types."""

    yield "marimo_lens", marimo_lens
    yield "evaluation", evaluation
    for module, prefix in (
        (marimo_lens, "marimo_lens"),
        (evaluation, "evaluation"),
        (files, "files"),
        (types, "types"),
    ):
        for name in module.__all__:
            value = getattr(module, name)
            if isinstance(value, ModuleType):
                yield name, value
            elif _ours(value):
                yield f"{prefix}.{name}", value
                if isinstance(value, type):
                    yield from _members(f"{prefix}.{name}", value)


def _ours(value: object) -> bool:
    return getattr(value, "__module__", "").startswith("marimo_lens")


def _members(prefix: str, cls: type) -> Iterator[tuple[str, object]]:
    for name in dir(cls):
        value = inspect.getattr_static(cls, name)
        if name.startswith("_"):
            continue
        if (
            isinstance(value, property)
            and _ours(value.fget)
            or inspect.isfunction(value)
            and _ours(value)
        ):
            yield f"{prefix}.{name}", value


PUBLIC = dict(_public())


class _Page(HTMLParser):
    """The text a reader sees, apart from what shows as code, and the tables."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.prose: list[str] = []
        self.blocks: list[str] = []
        self.rows: list[list[str]] = []
        self.text: list[str] = []
        self._open: list[str] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag in ("br", "img", "hr"):
            return
        self._open.append(tag)
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.rows[-1].append("")
        elif tag == "pre":
            self.blocks.append("")

    def handle_endtag(self, tag: str) -> None:
        while self._open and self._open.pop() != tag:
            pass
        self.text.append(" ")

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if "pre" in self._open:
            self.blocks[-1] += data
            return
        if {"td", "th"} & set(self._open):
            self.rows[-1][-1] += data
        if "code" not in self._open:
            self.prose.append(data)


def _read(value: object) -> tuple[str, _Page]:
    doc = inspect.getdoc(value)
    assert doc, "A public name has a docstring."
    hints = {
        name: str(parameter.annotation)
        for name, parameter in _parameters(value).items()
    }
    return doc, _Page(_convert_docstring_to_markdown(doc, hints))


def _parameters(value: object) -> dict[str, inspect.Parameter]:
    """What a caller passes: nothing for a property, a module, or a class Lens makes."""

    if not inspect.isfunction(value) and value not in CONSTRUCTED:
        return {}
    assert callable(value)
    parameters = dict(inspect.signature(value).parameters)
    parameters.pop("self", None)
    return parameters


# The classes a caller constructs. Lens makes every other public class.
CONSTRUCTED = (
    marimo_lens.Author,
    evaluation.Policy,
    files.ChatRequest,
    files.Selection,
)


@pytest.mark.parametrize("name", PUBLIC)
def test_a_public_docstring_shows_no_raw_markup(name: str) -> None:
    _, page = _read(PUBLIC[name])

    prose = "".join(page.prose)
    for raw in ("`", "::", "**", "Args:", "Arguments:", "Attributes:", "Raises:"):
        assert raw not in prose
    assert "system-message" not in prose


@pytest.mark.parametrize("name", PUBLIC)
def test_a_public_docstring_shows_every_word(name: str) -> None:
    doc, page = _read(PUBLIC[name])

    written = collections.Counter(re.findall(r"\w+", HEADERS.sub("", doc)))
    # The fence names its language, which the page shows as colors.
    written["python"] -= len(FENCE.findall(inspect.cleandoc(doc)))
    shown = collections.Counter(re.findall(r"\w+", "".join(page.text)))
    assert +(written - shown) == collections.Counter()


@pytest.mark.parametrize(
    "name", [name for name, value in PUBLIC.items() if _parameters(value)]
)
def test_a_public_call_lists_its_parameters_with_their_types(name: str) -> None:
    _, page = _read(PUBLIC[name])

    head = page.rows.index(["Parameter", "Type", "Description"])
    expected = [
        f"*{parameter.name}"
        if parameter.kind is parameter.VAR_POSITIONAL
        else parameter.name
        for parameter in _parameters(PUBLIC[name]).values()
    ]
    rows = page.rows[head + 1 : head + 1 + len(expected)]
    assert [row[0] for row in rows] == expected
    assert all(row[1] and row[2] for row in rows)


@pytest.mark.parametrize(
    "name",
    [name for name, value in PUBLIC.items() if "```" in (inspect.getdoc(value) or "")],
)
def test_a_public_example_shows_as_the_code_it_is(name: str) -> None:
    doc, page = _read(PUBLIC[name])

    examples = [textwrap.dedent(block).strip() for block in FENCE.findall(doc)]
    assert [block.strip() for block in page.blocks] == examples
    for example in examples:
        ast.parse(f"async def example():\n{textwrap.indent(example, '    ')}")
