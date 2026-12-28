"""Find the objects a statement may change in place.

A statement changes an object when it stores to or deletes an attribute or
item of it, augments it, or passes `inplace=True`. It may change one when it
calls a method of the object, or passes it to a function, and drops what the
call returns. The cell's last expression drops nothing, since marimo shows its
value, so there only a call named for a change counts, such as
`fig.update_layout()` or `items.append(x)`.
"""

from __future__ import annotations

import ast
import builtins
import copy
from collections.abc import Iterable, Iterator, Sequence
from collections.abc import Set as AbstractSet
from typing import NamedTuple

# Verbs that change what they are called on, when a name starts with one, as
# `set_title` does.
_PREFIXES = ("add_", "set_", "update_")
_VERBS = frozenset(
    {
        "add",
        "append",
        "clear",
        "discard",
        "extend",
        "insert",
        "pop",
        "popitem",
        "remove",
        "reverse",
        "setdefault",
        "sort",
        "update",
    }
)
# Functions that change the object they are passed first.
_CHANGE_WHAT_THEY_TAKE = frozenset({"delattr", "setattr", "shuffle"})
# Builtins that give out the items of what they are passed.
_ITERATES = frozenset({"enumerate", "iter", "list", "reversed", "sorted", "zip"})
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class Mutation(NamedTuple):
    """An object, by name, that a statement may change in place.

    `through` names what the statement calls to do so: the object itself for
    a method, or the function it passes the object to. It is None for a store,
    which changes the object whatever it is.
    """

    name: str
    through: str | None = None


def shared(mutations: Iterable[Mutation], imports: AbstractSet[str]) -> frozenset[str]:
    """Return the objects changed, given the names the notebook `imports`.

    A library's function returns what it makes, as `mo.md()` does, so a call
    of one changes nothing the notebook shares.
    """

    return frozenset(name for name, through in mutations if through not in imports)


class Mutations:
    """The objects each statement of a cell may change, read in the order they run.

    `bound` are the names the cell binds. An object under such a name is
    the cell's own, unless the name stands for a shared one, as `x` does
    after `x = df` and in `for x in items`.
    """

    def __init__(self, bound: AbstractSet[str]) -> None:
        self._bound = bound
        self._aliases: dict[str, frozenset[str]] = {}
        self._functions: dict[str, frozenset[Mutation]] = {}
        self._inside: dict[int, tuple[str, frozenset[Mutation]]] = {}
        self._called: set[str] = set()

    def of(self, node: ast.AST, *, shown: bool = False) -> frozenset[Mutation]:
        """Return what `node`, a statement without its nested ones, may change.

        `shown` says that marimo shows the statement's value.
        """

        self._bind(_loops(node))
        found = {
            Mutation(name, name if through == root else through)
            for root, through in (*_stores(node), *_calls(node, shown=shown))
            for name in self._names(root)
        }
        for part in ast.walk(node):
            if isinstance(part, ast.Call) and isinstance(part.func, ast.Name):
                self._called.add(part.func.id)
                found |= self._functions.get(part.func.id, frozenset())
        self._bind(_assignments(node))
        return frozenset(found)

    def _bind(self, bindings: Iterable[tuple[ast.expr, Iterable[str]]]) -> None:
        """Note what each target stands for: shared objects by their roots, or its own."""

        for target, roots in bindings:
            names = frozenset(name for root in roots for name in self._names(root))
            for part in ast.walk(target):
                if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store):
                    self._aliases[part.id] = names

    def define(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Read what calling `node` may change, so its callers show it."""

        given = node.args
        own = {
            each.arg for each in ast.walk(given) if isinstance(each, ast.arg)
        } | stored(ast.walk(ast.Module(node.body, [])))
        inner = Mutations(own)
        every: set[Mutation] = set()
        for statement in _flat(node.body):
            found = frozenset(
                Mutation(name, each.through)
                for each in inner.of(header(statement))
                for name in self._names(each.name)
            )
            self._inside[id(statement)] = node.name, found
            every |= found
        self._functions[node.name] = frozenset(every)

    def inside(self, node: ast.AST) -> frozenset[Mutation]:
        """Return what a statement of a function may change, once the cell calls it."""

        name, found = self._inside.get(id(node), ("", frozenset[Mutation]()))
        return found if name in self._called else frozenset()

    def _names(self, root: str) -> frozenset[str]:
        """Return the shared objects `root` stands for."""

        if root in self._aliases:
            return self._aliases[root]
        return frozenset() if root in self._bound else frozenset({root})


def stored(nodes: Iterable[ast.AST]) -> frozenset[str]:
    """Return the names `nodes` bind, other than by augmented assignment."""

    nodes = [*nodes]
    augmented = {id(node.target) for node in nodes if isinstance(node, ast.AugAssign)}
    return frozenset(
        node.id
        for node in nodes
        if isinstance(node, ast.Name)
        and isinstance(node.ctx, ast.Store)
        and id(node) not in augmented
    ) | {node.name for node in nodes if isinstance(node, DEFINITIONS)}


def _flat(nodes: Sequence[ast.AST]) -> Iterator[ast.AST]:
    """Yield each statement of a function's body at any depth, outside definitions in it."""

    for node in nodes:
        if isinstance(node, DEFINITIONS):
            continue
        yield node
        for _field, value in ast.iter_fields(node):
            if isinstance(value, list):
                yield from _flat([each for each in value if isinstance(each, BLOCKS)])


BLOCKS = (ast.stmt, ast.ExceptHandler, ast.match_case)


def header(node: ast.AST) -> ast.AST:
    """Return `node` with its nested statement lists emptied."""

    emptied = {
        field: []
        for field, value in ast.iter_fields(node)
        if isinstance(value, list) and value and isinstance(value[0], BLOCKS)
    }
    if not emptied:
        return node
    alone = copy.copy(node)
    for field, value in emptied.items():
        setattr(alone, field, value)
    return alone


def _stores(node: ast.AST) -> Iterator[tuple[str, None]]:
    """Yield the root of each attribute or item a statement stores to or deletes."""

    if isinstance(node, ast.AugAssign) and (root := _root(node.target)):
        yield root, None
    for part in ast.walk(node):
        if (
            isinstance(part, (ast.Attribute, ast.Subscript))
            and isinstance(part.ctx, (ast.Store, ast.Del))
            and (root := _root(part))
        ) or (
            isinstance(part, ast.Call)
            and isinstance(part.func, ast.Attribute)
            and any(map(_in_place, part.keywords))
            and (root := _root(part.func.value))
        ):
            yield root, None


def _in_place(given: ast.keyword) -> bool:
    return (
        given.arg == "inplace"
        and isinstance(given.value, ast.Constant)
        and given.value.value is True
    )


def _calls(node: ast.AST, *, shown: bool) -> Iterator[tuple[str, str | None]]:
    """Yield what a statement calls or passes on while it drops the result."""

    for call in _dropped(node):
        dropped = not shown
        # In a chain, only the last call's result is dropped.
        while isinstance(call, ast.Call):
            function = call.func
            if isinstance(function, ast.Attribute):
                named = _changes(function.attr)
                root = _root(function.value)
                if root and (dropped or named):
                    yield root, root
                if function.attr in _CHANGE_WHAT_THEY_TAKE:
                    yield from ((each, None) for each in _passed(call, first=True))
                call = function.value
            elif isinstance(function, ast.Name):
                if function.id in _CHANGE_WHAT_THEY_TAKE:
                    yield from ((each, None) for each in _passed(call, first=True))
                elif dropped and not hasattr(builtins, function.id):
                    yield from ((each, function.id) for each in _passed(call))
                break
            else:
                break
            dropped = False


def _dropped(node: ast.AST) -> Iterator[ast.expr]:
    """Yield each call whose value a statement leaves unused or shows."""

    value = node.value if isinstance(node, ast.Expr) else None
    if (
        isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "_"
    ):
        value = node.value
    while isinstance(value, (ast.Await, *_COMPREHENSIONS)):
        value = (
            value.value if isinstance(value, (ast.Await, ast.DictComp)) else value.elt
        )
    if isinstance(value, ast.Call):
        yield value


def _changes(name: str) -> bool:
    return name in _VERBS or name.startswith(_PREFIXES)


def _passed(call: ast.Call, *, first: bool = False) -> Iterator[str]:
    """Yield the root of each object a call passes as it is, or of the `first` alone."""

    values = [*call.args, *(each.value for each in call.keywords)]
    for value in values[:1] if first else values:
        if root := _root(value):
            yield root


def _root(node: ast.expr) -> str | None:
    """Return the name an attribute or item chain starts from."""

    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _loops(node: ast.AST) -> Iterator[tuple[ast.expr, Iterable[str]]]:
    """Yield each loop target with the roots of what it takes its items from."""

    for part in ast.walk(node):
        if isinstance(part, (ast.For, ast.AsyncFor, ast.comprehension)):
            yield part.target, [*_items(part.iter)]


def _assignments(node: ast.AST) -> Iterator[tuple[ast.expr, Iterable[str]]]:
    """Yield each assigned target with the root of what it is another name for."""

    if isinstance(node, ast.Assign):
        for target in node.targets:
            yield target, _same(node.value)
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        yield node.target, _same(node.value)


def _same(value: ast.expr) -> tuple[str, ...]:
    """Return the root of a value that is a part of another object and no copy.

    An index such as `df["a"]` or `items[0]` gives out a part. A filter
    such as `df[df.a > 0]` makes a new object.
    """

    while isinstance(value, (ast.Attribute, ast.Subscript)):
        if isinstance(value, ast.Subscript) and not isinstance(
            value.slice, ast.Constant
        ):
            return ()
        value = value.value
    return (value.id,) if isinstance(value, ast.Name) else ()


def _items(iterated: ast.expr) -> Iterator[str]:
    """Yield the root of each object a loop reads the items of."""

    if not isinstance(iterated, ast.Call):
        yield from _same(iterated)
    elif isinstance(iterated.func, ast.Attribute) and not iterated.args:
        yield from _items(iterated.func.value)
    elif isinstance(iterated.func, ast.Name) and iterated.func.id in _ITERATES:
        for value in iterated.args:
            yield from _items(value)
