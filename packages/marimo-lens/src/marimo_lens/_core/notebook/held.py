"""List what one statement holds, to compare it with a statement in its place."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from .normal import normalized

_WORD = re.compile(r"\w+")
_BOOLEAN = (ast.BitAnd, ast.BitOr)
_DISPLAYS = (ast.Dict, ast.Set, ast.List, ast.Tuple, ast.Constant)


@dataclass(frozen=True, slots=True)
class Held:
    """What one statement holds, without the statements nested in it.

    `kind` is the statement's type, `binds` the names it binds, and
    `value` the normal form of what an assignment assigns. `words` holds
    each name, attribute, keyword, number, and word of text it reads, with the
    names its attribute chains start from. `operations` holds each comparison
    and arithmetic operation as its two sides and its operator. `parts` holds the
    normal form of each expression that stands on its own, `negated` those
    under a `not` or `~`, and `widened` those beside an `or` or `|`.
    `calls` holds the names it calls, as `f` in `f(x)` and `obj.f(x)`.
    """

    kind: str
    binds: frozenset[str]
    value: str | None
    words: Mapping[str, frozenset[str | None]]
    operations: frozenset[tuple[str, str, str]]
    parts: frozenset[str]
    negated: frozenset[str]
    widened: frozenset[str]
    calls: frozenset[str]


def held(node: ast.AST, binds: frozenset[str]) -> Held:
    """Return what `node`, a statement without its nested ones, holds."""

    nodes = [*ast.walk(node)]
    words: dict[str, frozenset[str | None]] = {}
    for start, word in _words(nodes):
        words[word] = words.get(word, frozenset()) | {start}
    parts = [*_standing(node)]
    return Held(
        kind=type(node).__name__,
        binds=binds,
        value=(
            normalized(node.value)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value
            else None
        ),
        words=MappingProxyType(words),
        operations=frozenset(_operations(nodes)),
        parts=frozenset(normalized(part) for part in parts),
        negated=frozenset(
            normalized(under)
            for part in parts
            if isinstance(part, ast.UnaryOp)
            and isinstance(part.op, (ast.Not, ast.Invert))
            for under in _operands(part.operand)
        ),
        widened=frozenset(
            normalized(under)
            for part in parts
            if isinstance(part, (ast.BoolOp, ast.BinOp))
            and isinstance(part.op, (ast.Or, ast.BitOr))
            for under in _operands(part)
        ),
        calls=frozenset(_calls(nodes)),
    )


def _calls(nodes: Sequence[ast.AST]) -> Iterator[str]:
    for part in nodes:
        if isinstance(part, ast.Call):
            if isinstance(part.func, ast.Name):
                yield part.func.id
            elif isinstance(part.func, ast.Attribute):
                yield part.func.attr


def _words(nodes: Sequence[ast.AST]) -> Iterator[tuple[str | None, str]]:
    """Yield what a statement's `nodes` read, without the parameters and loop variables it names itself."""

    own = {part.arg for part in nodes if isinstance(part, ast.arg)} | {
        name.id
        for part in nodes
        if isinstance(part, ast.comprehension)
        for name in ast.walk(part.target)
        if isinstance(name, ast.Name)
    }
    for part in nodes:
        if isinstance(part, ast.Name):
            if isinstance(part.ctx, ast.Load) and part.id not in own:
                yield part.id, part.id
        elif isinstance(part, ast.Attribute):
            yield _start(part), f".{part.attr}"
        elif isinstance(part, ast.Constant):
            words = _WORD.findall(part.value) if isinstance(part.value, str) else ()
            yield from ((None, f"'{word}") for word in words)
            if not words:
                yield None, repr(part.value)
        elif isinstance(part, ast.keyword):
            yield None, f"{part.arg}="
        elif isinstance(part, ast.alias):
            yield None, part.name


def _start(node: ast.expr) -> str | None:
    """Return the name a chain such as `pl.col("a").sum` starts from."""

    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _operations(nodes: Sequence[ast.AST]) -> Iterator[tuple[str, str, str]]:
    for part in nodes:
        if isinstance(part, ast.Compare):
            sides = [normalized(side) for side in (part.left, *part.comparators)]
            for left, right, operator in zip(sides, sides[1:], part.ops, strict=False):
                yield left, right, type(operator).__name__
        elif isinstance(part, ast.BinOp):
            sides = normalized(part.left), normalized(part.right)
            yield *sides, type(part.op).__name__
        elif isinstance(part, ast.AugAssign):
            sides = normalized(part.target), normalized(part.value)
            yield *sides, type(part.op).__name__


def _standing(node: ast.AST) -> Iterator[ast.expr]:
    """Yield each expression that is no part of a longer attribute or call chain.

    An annotation is left out, since its `|` joins types.
    """

    pending: list[tuple[ast.AST, bool]] = [(node, False)]
    while pending:
        part, chained = pending.pop()
        if isinstance(part, ast.expr) and not chained:
            yield part
        for field, value in ast.iter_fields(part):
            if field in ("annotation", "returns"):
                continue
            chain = isinstance(part, (ast.Attribute, ast.Call)) and field in (
                "value",
                "func",
            )
            pending.extend(
                (child, chain)
                for child in (value if isinstance(value, list) else [value])
                if isinstance(child, ast.AST)
            )


def _operands(node: ast.expr) -> Iterator[ast.expr]:
    """Yield a condition and, through `and`, `or`, `&`, and `|`, what it joins.

    A literal collection joins no conditions, as in `{"a": 1} | extra`.
    """

    if not isinstance(node, _DISPLAYS):
        yield node
    if isinstance(node, ast.BoolOp):
        for value in node.values:
            yield from _operands(value)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, _BOOLEAN):
        yield from _operands(node.left)
        yield from _operands(node.right)
