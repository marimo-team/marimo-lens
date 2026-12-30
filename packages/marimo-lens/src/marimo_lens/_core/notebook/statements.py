"""Split cell code into comparable statements."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import NamedTuple

from .held import Held, held
from .mutations import BLOCKS, DEFINITIONS, Mutation, Mutations, header, stored
from .normal import documentation, normalized, parse

MAX_STATEMENT_TEXT = 300

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n")


@dataclass(frozen=True, slots=True)
class Statements:
    """The statements of one code text, counted by structure.

    A statement is compared by its normal form, so formatting and comments do
    not change it. A compound statement such as `def`, `if`, or `with`
    contributes its header, and each statement in its body is counted
    separately, at every depth. A nested statement's key names what holds it,
    a definition by its name and any other statement by its header and branch,
    so the same statement under `else` is another statement. Code that does
    not parse, or nests too deep to walk, is split into stripped, nonblank
    lines.
    """

    counts: Mapping[str, int]
    texts: Mapping[str, str]


class TopStatement(NamedTuple):
    """One top-level statement, in the order the cell runs them.

    `assigns` holds the names an assignment binds whole, as `x` in
    `x, y = f()`, `binds` every name the statement binds, and `reads`
    every name it reads anywhere inside it.
    """

    key: str
    assigns: frozenset[str]
    binds: frozenset[str]
    reads: frozenset[str]


@dataclass(frozen=True, slots=True)
class CodeFacts:
    """The statements and imports of one code text, from one parse of it.

    `defines` maps the key of each top-level statement that binds names,
    such as an assignment, `def`, `class`, or import, to those names.
    `parses` is False for code that Python cannot parse or that nests too
    deep to walk, which compares by lines. `prose` holds the sentences of a
    prose cell: code that is one string, f-string, or `mo.md()` call on one.
    It is None for other code. `mutates` maps the key of each statement that
    may change in place an object the code does not bind, such as
    `df["x"] = 1`, `items.append(x)`, or `total += 1`, to those
    objects, which marimo's dataflow graph does not follow.
    `sequence` holds the key of every statement in order, `top` the
    top-level ones, and `comments` the text of each comment.
    """

    statements: Statements
    imports: frozenset[str]
    # Python 3.11 refuses a mapping proxy as a default, as it does a dict.
    defines: Mapping[str, frozenset[str]] = field(
        default_factory=dict[str, frozenset[str]]
    )
    parses: bool = True
    prose: tuple[str, ...] | None = None
    mutates: Mapping[str, frozenset[Mutation]] = field(
        default_factory=dict[str, frozenset[Mutation]]
    )
    sequence: tuple[str, ...] = ()
    top: tuple[TopStatement, ...] = ()
    comments: tuple[str, ...] = ()

    @property
    def shape(self) -> Shape:
        """The statements as one comparable value.

        Two codes share a shape when they hold the same statements as often,
        whatever their formatting and comments.
        """

        return tuple(sorted(self.statements.counts.items()))


def code_facts(code: str) -> CodeFacts:
    """Parse `code` once into its statements and the names it imports."""

    try:
        return _facts(code, parse(code))
    except (SyntaxError, ValueError, RecursionError):
        lines = [line.strip() for line in code.split("\n")]
        keys = tuple(f"line:{line}" for line in lines if line)
        texts = {f"line:{line}": _bounded(line) for line in lines if line}
        return CodeFacts(
            _freeze(Counter(keys), texts), frozenset(), parses=False, sequence=keys
        )


def code_held(code: str) -> Mapping[str, Held]:
    """Return what each statement of `code` holds, by the statement's key."""

    try:
        return {
            each.key: held(alone := header(each.node), _binds(alone))
            for each in _statements(parse(code).body)
        }
    except (SyntaxError, ValueError, RecursionError):
        return {}


def _facts(code: str, tree: ast.Module) -> CodeFacts:
    nodes = [*ast.walk(tree)]
    imports = frozenset(
        alias.asname or alias.name.partition(".")[0]
        for node in nodes
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    )
    counts: Counter[str] = Counter()
    texts: dict[str, str] = {}
    defines: dict[str, frozenset[str]] = {}
    mutates: dict[str, frozenset[Mutation]] = {}
    scoped: list[_Statement] = []
    sequence: list[str] = []
    top: list[TopStatement] = []
    mutations = Mutations(stored(nodes) | imports)
    for each in _statements(tree.body):
        key, node = each.key, each.node
        counts[key] += 1
        sequence.append(key)
        alone = header(node)
        if key not in texts:
            texts[key] = _bounded(ast.unparse(alone))
        if not each.context:
            if names := _binds(alone):
                defines[key] = defines.get(key, frozenset()) | names
            top.append(TopStatement(key, _outright(node), names, _reads(node)))
        if each.scoped:
            scoped.append(each)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            mutations.define(node)
        elif found := mutations.of(alone, shown=node is tree.body[-1]):
            mutates[key] = mutates.get(key, frozenset()) | found
    for each in scoped:
        if found := mutations.inside(each.node):
            mutates[each.key] = mutates.get(each.key, frozenset()) | found
    return CodeFacts(
        _freeze(counts, texts),
        imports,
        MappingProxyType(defines),
        prose=_prose(tree),
        mutates=MappingProxyType(mutates),
        sequence=tuple(sequence),
        top=tuple(top),
        comments=_comments(code),
    )


def _reads(node: ast.AST) -> frozenset[str]:
    return frozenset(
        child.id
        for child in ast.walk(node)
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
    )


def _comments(code: str) -> tuple[str, ...]:
    """Return the text of each comment, without its `#` and the space around it."""

    if "#" not in code:
        return ()
    try:
        return tuple(
            token.string.lstrip("#").strip()
            for token in tokenize.generate_tokens(io.StringIO(code).readline)
            if token.type == tokenize.COMMENT
        )
    except (tokenize.TokenError, SyntaxError):
        return ()


def _prose(tree: ast.Module) -> tuple[str, ...] | None:
    """Split a prose cell into sentences, at sentence ends and line breaks."""

    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Expr):
        return None
    value = tree.body[0].value
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and value.func.attr == "md"
        and len(value.args) == 1
        and not value.keywords
    ):
        value = value.args[0]
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        text = value.value
    elif isinstance(value, ast.JoinedStr):
        text = "".join(
            str(part.value)
            if isinstance(part, ast.Constant)
            else "{" + ast.unparse(part.value) + "}"
            for part in value.values
            if isinstance(part, (ast.Constant, ast.FormattedValue))
        )
    else:
        return None
    return tuple(
        " ".join(part.split()) for part in _SENTENCE_END.split(text) if part.strip()
    )


_SCOPES = (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _binds(node: ast.AST) -> frozenset[str]:
    """Return the names a top-level statement binds in the cell's scope."""

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return frozenset({node.name})
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return frozenset(
            alias.asname or alias.name.partition(".")[0] for alias in node.names
        )
    names: set[str] = set()
    pending = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, ast.Name) and isinstance(current.ctx, ast.Store):
            names.add(current.id)
        pending.extend(
            child
            for child in ast.iter_child_nodes(current)
            if not isinstance(child, _SCOPES)
        )
    return frozenset(names)


def _outright(node: ast.AST) -> frozenset[str]:
    """Return the names an assignment binds whole, as `x` in `x, y = f()`."""

    if isinstance(node, ast.Assign):
        return frozenset(name for target in node.targets for name in _assigned(target))
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return frozenset(_assigned(node.target))
    return frozenset()


def _assigned(target: ast.expr) -> Iterator[str]:
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _assigned(element)
    elif isinstance(target, ast.Starred):
        yield from _assigned(target.value)


Shape = tuple[tuple[str, int], ...]


class _Statement(NamedTuple):
    """One statement at any depth. `scoped` says whether a definition holds it."""

    key: str
    node: ast.AST
    context: str
    scoped: bool


def _statements(
    nodes: Sequence[ast.AST],
    context: str = "",
    scoped: bool = False,
    documented: bool = False,
) -> Iterator[_Statement]:
    """Yield each statement with the key that names it.

    A nested statement's key starts with what holds it: the name of its
    definition, or the key of its header and the field, such as the
    `orelse` of an `if`. `documented` says that `nodes` are a
    definition's body, whose first string is its docstring.
    """

    for at, node in enumerate(nodes):
        text = _string(node) if documented and at == 0 else None
        key = context + (normalized(node) if text is None else documentation(text))
        yield _Statement(key, node, context, scoped)
        inner = isinstance(node, DEFINITIONS)
        holder = f"{context}{node.name}" if inner else key
        for branch, value in ast.iter_fields(node):
            if isinstance(value, list) and (
                children := [child for child in value if isinstance(child, BLOCKS)]
            ):
                yield from _statements(
                    children, f"{holder}.{branch}>", scoped or inner, inner
                )


def _string(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    ):
        return node.value.value
    return None


def _bounded(text: str) -> str:
    if len(text) <= MAX_STATEMENT_TEXT:
        return text
    return text[: MAX_STATEMENT_TEXT - 3] + "..."


def _freeze(counts: Counter[str], texts: dict[str, str]) -> Statements:
    return Statements(
        counts=MappingProxyType(dict(counts)),
        texts=MappingProxyType(texts),
    )
