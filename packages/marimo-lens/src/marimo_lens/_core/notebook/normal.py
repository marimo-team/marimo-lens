"""Parse code, and write one form for code that must mean the same.

`normalized()` absorbs the edits that cannot change what code does:
formatting, comments, string prefixes that leave the value equal, the names of
comprehension variables and of the parameters of a lambda passed to a call, and
whitespace in the text of an `mo.sql()` query. Any other edit changes the form.
"""

from __future__ import annotations

import ast
import inspect
import re
import warnings
from collections.abc import Iterator, Mapping, Sequence
from types import MappingProxyType

_SOURCE = "<marimo-lens>"
_FLAGS = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT


def parse(code: str) -> ast.Module:
    """Parse a cell's code, without repeating the syntax warnings the kernel showed.

    Raises:
        SyntaxError: Python cannot parse `code`.
        ValueError: `code` holds a null byte.
        RecursionError: `code` nests too deep.
    """

    # A filter on the file name leaves the process's other filters alone, where
    # `catch_warnings()` replaces them all, for every thread at once.
    if not _filtered():
        warnings.filterwarnings("ignore", module=_SOURCE)
    tree = compile(code, _SOURCE, "exec", flags=_FLAGS)
    assert isinstance(tree, ast.Module)
    return tree


def _filtered() -> bool:
    """Say whether Lens's own filter comes first, ahead of any the notebook sets."""

    module = warnings.filters[0][3] if warnings.filters else None
    return getattr(module, "pattern", module) == _SOURCE


def normalized(node: ast.AST) -> str:
    """Return the form `node` shares with every node that must mean the same.

    A statement's form leaves out the statements nested in it.
    """

    return _form(node, _Scope())


def documentation(text: str) -> str:
    """Return the form of a docstring, as `inspect.getdoc()` cleans it."""

    lines = [line.rstrip() for line in inspect.cleandoc(text).split("\n")]
    return f"Doc({lines!r})"


class _Scope:
    """The variables in scope that a rename may change, each with its stand-in."""

    __slots__ = ("depth", "names")

    def __init__(
        self, names: Mapping[str, str] = MappingProxyType({}), depth: int = 0
    ) -> None:
        self.names = names
        self.depth = depth

    def inner(self, renamed: Sequence[str], kept: Sequence[str] = ()) -> _Scope:
        """Open a scope that binds `renamed` to stand-ins and `kept` as written."""

        names = {name: to for name, to in self.names.items() if name not in kept}
        fresh = list(dict.fromkeys(renamed))
        # A number is no identifier, so a stand-in never meets a real name.
        names |= {name: str(self.depth + at) for at, name in enumerate(fresh)}
        return _Scope(names, self.depth + len(fresh))


_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_NESTED = (ast.stmt, ast.ExceptHandler, ast.match_case)
# `ctx` follows from where a node stands. `kind` is a string's `u` prefix.
_SKIPPED = frozenset({"ctx", "kind", "type_comment"})


def _form(node: ast.AST, scope: _Scope) -> str:
    if isinstance(node, ast.Name):
        return f"Name({scope.names.get(node.id, node.id)})"
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, _COMPREHENSIONS):
        return _comprehension(node, scope)
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.JoinedStr):
        # A string on its own may be a docstring, which an f-string never is.
        return f"Expr({_fields(node.value, scope)})"
    if isinstance(node, ast.JoinedStr):
        text = _constant(node)
        return _fields(node, scope) if text is None else repr(text)
    if isinstance(node, ast.Call):
        return _call(node, scope)
    if isinstance(node, ast.Lambda):
        return _lambda(node, scope, renames=False)
    return _fields(node, scope)


def _fields(node: ast.AST, scope: _Scope) -> str:
    """Return a node's type and every field that says something, but no nested statement."""

    parts: list[str] = []
    for field, value in ast.iter_fields(node):
        if field in _SKIPPED or value is None:
            continue
        if isinstance(value, ast.AST):
            parts.append(f"{field}={_form(value, scope)}")
        elif not isinstance(value, list):
            parts.append(f"{field}={value!r}")
        elif value and not isinstance(value[0], _NESTED):
            parts.append(f"{field}=[{', '.join(_items(value, scope))}]")
    return f"{type(node).__name__}({', '.join(parts)})"


def _items(values: Sequence[object], scope: _Scope) -> Iterator[str]:
    for value in values:
        # A missing item, as for `**extra` in a dict, is not the value None.
        yield _form(value, scope) if isinstance(value, ast.AST) else f"<{value}>"


def _comprehension(
    node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp, scope: _Scope
) -> str:
    """Python reads the first iterable outside the comprehension's own scope."""

    inner = scope.inner([name for each in node.generators for name in _stored(each)])
    clauses = [
        f"{'async ' * each.is_async}for {_form(each.target, inner)} in "
        f"{_form(each.iter, inner if index else scope)}"
        f" if [{', '.join(_items(each.ifs, inner))}]"
        for index, each in enumerate(node.generators)
    ]
    made = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
    return f"{type(node).__name__}({[*_items(made, inner), *clauses]})"


def _stored(node: ast.comprehension) -> Iterator[str]:
    for part in ast.walk(node.target):
        if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store):
            yield part.id


def _lambda(node: ast.Lambda, scope: _Scope, *, renames: bool) -> str:
    """Return a lambda's form, whose parameters a rename may change only with `renames`.

    Other code can pass a parameter by name to a lambda it holds in a
    variable, and must pass a keyword-only one so.
    """

    given = node.args
    free = [
        each.arg
        for each in (
            *given.posonlyargs,
            *given.args,
            *(each for each in (given.vararg, given.kwarg) if each is not None),
        )
    ]
    kept = [each.arg for each in given.kwonlyargs]
    bound = [name for name in _walrus(node.body) if name not in free]
    inner = scope.inner(free if renames else (), [*free, *kept, *bound])
    shown = [inner.names.get(name, name) for name in free]
    shape = (
        len(given.posonlyargs),
        len(given.args),
        bool(given.vararg),
        bool(given.kwarg),
    )
    defaults = [*_items(given.defaults, scope), "", *_items(given.kw_defaults, scope)]
    return f"Lambda({shape}, {shown}, {kept}, {defaults}, {_form(node.body, inner)})"


def _walrus(node: ast.expr) -> Iterator[str]:
    """Yield the names `:=` binds in a lambda's own scope."""

    pending: list[ast.AST] = [node]
    while pending:
        part = pending.pop()
        if isinstance(part, ast.NamedExpr):
            yield part.target.id
        if not isinstance(part, ast.Lambda):
            pending.extend(ast.iter_child_nodes(part))


def _call(node: ast.Call, scope: _Scope) -> str:
    """Return a call's form, with each lambda it passes and the text of a query cleaned."""

    def passed(value: ast.expr) -> str:
        if isinstance(value, ast.Lambda):
            return _lambda(value, scope, renames=True)
        return _form(value, scope)

    given = [passed(value) for value in node.args]
    if given and _is_query(node):
        given[0] = _query(node.args[0], scope) or given[0]
    named = [f"{each.arg}={passed(each.value)}" for each in node.keywords]
    return f"Call({_form(node.func, scope)}, {given}, {named})"


def _constant(node: ast.JoinedStr) -> str | None:
    """Return the text of an f-string that inserts nothing, or None."""

    texts = [
        part.value
        for part in node.values
        if isinstance(part, ast.Constant) and isinstance(part.value, str)
    ]
    return "".join(texts) if len(texts) == len(node.values) else None


def _is_query(node: ast.Call) -> bool:
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "sql"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in ("mo", "marimo")
    )


# What a query holds as written: quoted text and names, and comments. Text a
# quote opens and nothing closes runs to the end.
_WRITTEN = re.compile(
    r"""
      '(?:[^']|'')*(?:'|$)
    | "(?:[^"]|"")*(?:"|$)
    | `[^`]*(?:`|$)
    | \[(?:'[^']*'|[^\]'])*(?:\]|$)
    | \$(?P<tag>\w*)\$.*?(?:\$(?P=tag)\$|$)
    | /\*.*?(?:\*/|$)
    | (?:--|\#)[^\n]*(?:\n|$)
    """,
    re.VERBOSE | re.DOTALL,
)
_INSERTED = "\0"


def _query(node: ast.expr, scope: _Scope) -> str | None:
    """Return a query with each run of whitespace outside its quotes and comments as one space.

    A backslash can escape a quote in some dialects and not in others, so a
    query that holds one before a quote compares as written.
    """

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        text, inserted = node.value, []
    elif isinstance(node, ast.JoinedStr):
        inserted = [part for part in node.values if not isinstance(part, ast.Constant)]
        text = "".join(
            str(part.value) if isinstance(part, ast.Constant) else _INSERTED
            for part in node.values
        )
    else:
        return None
    if re.search(r"\\['\"`]", text) or text.count(_INSERTED) != len(inserted):
        return None
    parts: list[str] = []
    at = 0
    fresh = True
    for kept in _WRITTEN.finditer(text):
        plain = _spaced(text[at : kept.start()])
        parts.append(plain.lstrip() if fresh else plain)
        # A line comment ends at its newline, and the space after that says nothing.
        fresh = kept.group().startswith(("--", "#"))
        parts.append(f"{kept.group().rstrip()}\n" if fresh else kept.group())
        at = kept.end()
    plain = _spaced(text[at:]).rstrip()
    parts.append(plain.lstrip() if fresh else plain)
    return f"Query({''.join(parts)!r}, {[*_items(inserted, scope)]})"


def _spaced(text: str) -> str:
    """Collapse whitespace, which no dialect reads beside a comma or inside parentheses."""

    text = re.sub(r"\s+", " ", text, flags=re.ASCII)
    return re.sub(r" ?, ?|(?<=\() | (?=\))", lambda found: found.group().strip(), text)
