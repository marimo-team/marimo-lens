"""Dependencies point inward: adapters on the core, composition roots on adapters.

The rule is a manifest, not a convention. Each area of the package lists the
areas it may import, and the test fails on an edge the manifest lacks and on
one it lists that the code no longer has. Adding an entry is an
architectural decision: name it in the manifest with its reason.
"""

from __future__ import annotations

import ast
import pathlib
import sys

import marimo_lens

PACKAGE = pathlib.Path(marimo_lens.__file__).parent

EVERY_ADAPTER = {
    "_adapters.anywidget",
    "_adapters.files",
    "_adapters.git",
    "_adapters.identity",
    "_adapters.ids",
    "_adapters.marimo_agents",
    "_adapters.marimo_host",
    "_adapters.marimo_kernel",
    "_adapters.memory",
}

# Area -> the areas it imports. Edges that are not the plain inward rule carry
# their reason.
ALLOWED = {
    "_core": set(),
    "_adapters": set(),
    "_arguments": {"_core"},
    "_facade": {"_core", "_arguments"},
    "_adapters.memory": {"_core"},
    "_adapters.git": {"_core"},
    "_adapters.identity": {"_core"},
    "_adapters.ids": set(),
    "_adapters.marimo_kernel": {"_core"},
    "_adapters.marimo_agents": {"_core"},
    "_adapters.marimo_host": {"_core"},
    # A notebook file builds its cells with the kernel's graph helpers, and a
    # record that stops writing to its file goes on in memory.
    "_adapters.files": {"_core", "_adapters.marimo_kernel", "_adapters.memory"},
    # The widget is the browser half of the public Lens, so it extends the
    # facade's writes, and reveal() parses its arguments as the API does.
    "_adapters.anywidget": {"_core", "_facade", "_arguments"},
    "_compose": {"_core", "_facade", "_arguments", *EVERY_ADAPTER},
    "_agent": {"_core", "_compose"},
    "_capability": {"_agent"},
    # The 0.2.x agent module forwards to the functions that replaced it.
    "agent": {"_agent", "_compose"},
    # `--format json` prints the cut the evaluation module returns.
    "__main__": {"_core", "_compose", "evaluation"},
    "__init__": {"_agent", "_compose", "_core", "agent", "files", "types"},
    # A cut reads the session behind either Lens, through the facade they share.
    "evaluation": {"_core", "_facade"},
    "files": {"_compose"},
    # The scenario runner is a development composition over the headless
    # root, the git adapter, and scripted agents.
    "dev": {"_core", "_compose", "_adapters.git", "_adapters.memory"},
    "types": {"_core"},
}

# What talks to a host, the network, a process, or the file system.
REACHING = {
    "marimo",
    "anywidget",
    "traitlets",
    "psutil",
    "msgspec",
    "agent_plugins",
    "os",
    "shutil",
    "tempfile",
    "subprocess",
    "socket",
    "http",
    "urllib",
    "atexit",
    "getpass",
}

# Core modules that coordinate threads: the runtime orders every Lens
# operation and the follower under one lock, the record status caches its
# rows for concurrent readers, and the outbox hands committed requests to the
# worker that sends them.
CORE_THREADS = {
    "_core/services/runtime.py",
    "_core/record/status/rows.py",
    "_core/services/outbox.py",
}

# Core modules that decide from their arguments alone: the same input gives
# the same answer, so they read no clock, draw no randomness, start no
# thread, and call no service. A path ending in "/" names every module of a
# package.
PURE = {
    "_core/record/rule.py",
    "_core/record/standing.py",
    "_core/record/status/judge.py",
    "_core/record/status/chain.py",
    "_core/record/status/reach.py",
    "_core/record/status/wording.py",
    "_core/context/cut.py",
    "_core/context/dataflow.py",
    "_core/context/policy.py",
    "_core/context/calls.py",
    "_core/context/brief.py",
    "_core/context/sections/",
    "_core/services/continuity.py",
}

# What makes a module's answer depend on more than its arguments.
IMPURE_MODULES = {"threading", "time", "uuid", "secrets", "random"}
CLOCK_CALLS = {"now", "utcnow", "today"}
SERVICES = "marimo_lens._core.services"


def _area(parts: tuple[str, ...]) -> str:
    head, *rest = parts
    if head == "_adapters" and rest and rest[0] != "__init__":
        return f"_adapters.{rest[0]}"
    return head


def _imports(path: pathlib.Path) -> tuple[set[str], set[str]]:
    """The package areas and the outside top-level modules `path` imports."""

    relative = path.relative_to(PACKAGE).with_suffix("").parts
    module = ["marimo_lens", *relative]
    if module[-1] == "__init__":
        # A package's relative imports start from the package itself.
        module[-1] = ""
    areas: set[str] = set()
    outside: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = module[: len(module) - node.level] if node.level else []
            source = ".".join([*base, *([node.module] if node.module else [])])
            names = (
                [f"{source}.{alias.name}" for alias in node.names]
                if source == "marimo_lens"
                else [source]
            )
        else:
            continue
        for name in names:
            top, _, rest = name.partition(".")
            if top == "marimo_lens":
                areas.add(_area(tuple(rest.split("."))))
            else:
                outside.add(top)
    return areas, outside


def _sources() -> list[pathlib.Path]:
    return [
        path for path in sorted(PACKAGE.rglob("*.py")) if "static" not in path.parts
    ]


def test_each_area_imports_exactly_the_areas_its_manifest_names() -> None:
    found: dict[str, set[str]] = {}
    for path in _sources():
        area = _area(path.relative_to(PACKAGE).with_suffix("").parts)
        areas, _outside = _imports(path)
        found.setdefault(area, set()).update(areas - {area})

    assert found == ALLOWED


def test_the_core_reaches_no_host_network_process_or_file_system() -> None:
    reaching = {
        f"{path.relative_to(PACKAGE)} imports {name}"
        for path in _sources()
        if path.relative_to(PACKAGE).parts[0] == "_core"
        for name in _imports(path)[1] & REACHING
    }

    assert reaching == set()


def test_only_the_runtime_and_the_record_status_hold_threads_in_the_core() -> None:
    threaded = {
        path.relative_to(PACKAGE).as_posix()
        for path in _sources()
        if path.relative_to(PACKAGE).parts[0] == "_core"
        and "threading" in _imports(path)[1]
    }

    assert threaded == CORE_THREADS


def test_pure_modules_read_no_clock_randomness_thread_or_service() -> None:
    pure = [
        path
        for path in _sources()
        for name in PURE
        if path.relative_to(PACKAGE).as_posix() == name
        or (
            name.endswith("/") and path.relative_to(PACKAGE).as_posix().startswith(name)
        )
    ]
    impure: set[str] = set()
    for path in pure:
        relative = path.relative_to(PACKAGE)
        tree = ast.parse(path.read_text())
        impure.update(
            f"{relative} imports {name}" for name in _imports(path)[1] & IMPURE_MODULES
        )
        impure.update(
            f"{relative} imports {name}"
            for name in _modules(relative, tree)
            if name == SERVICES or name.startswith(f"{SERVICES}.")
        )
        impure.update(
            f"{relative} calls {node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Attribute) and node.func.attr in CLOCK_CALLS)
                or (isinstance(node.func, ast.Name) and node.func.id in CLOCK_CALLS)
            )
        )

    assert len(pure) > len(PURE)
    assert impure == set()


def test_pure_modules_reach_no_module_that_holds_a_lock() -> None:
    imports = {
        _module(path.relative_to(PACKAGE)): _modules(
            path.relative_to(PACKAGE), ast.parse(path.read_text())
        )
        for path in _sources()
    }
    locked = {_module(pathlib.Path(name)) for name in CORE_THREADS}
    reaching = {
        f"{module} reaches {name}"
        for path in _sources()
        if _pure(path)
        for module in [_module(path.relative_to(PACKAGE))]
        for name in _reached(module, imports) & locked
    }

    assert reaching == set()


def _pure(path: pathlib.Path) -> bool:
    relative = path.relative_to(PACKAGE).as_posix()
    return any(
        relative == name or (name.endswith("/") and relative.startswith(name))
        for name in PURE
    )


def _module(relative: pathlib.Path) -> str:
    parts = ["marimo_lens", *relative.with_suffix("").parts]
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _reached(module: str, imports: dict[str, set[str]]) -> set[str]:
    """The package modules `module` imports, directly or through others."""

    reached: set[str] = set()
    waiting = [module]
    while waiting:
        for name in imports.get(waiting.pop(), set()) & imports.keys():
            if name not in reached:
                reached.add(name)
                waiting.append(name)
    return reached


def _modules(relative: pathlib.Path, tree: ast.AST) -> set[str]:
    """Every module `tree` imports, by its absolute name.

    `from package import name` names both the package and `package.name`,
    which may be a module.
    """

    package = ["marimo_lens", *relative.with_suffix("").parts]
    if package[-1] == "__init__":
        package[-1] = ""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level] if node.level else []
            source = ".".join([*base, *([node.module] if node.module else [])])
            found.add(source)
            found.update(f"{source}.{alias.name}" for alias in node.names)
    return found


def test_only_adapters_and_composition_roots_import_a_host_library() -> None:
    hosts = {"marimo", "anywidget", "traitlets", "psutil", "msgspec"}
    importers = {
        _area(path.relative_to(PACKAGE).with_suffix("").parts)
        for path in _sources()
        if _imports(path)[1] & hosts
    }

    assert importers <= {*EVERY_ADAPTER, "_compose", "_agent"}
    assert "_core" not in importers


def test_one_module_imports_marimo_s_pair_client() -> None:
    importers = {
        path.relative_to(PACKAGE).as_posix()
        for path in _sources()
        if "marimo._cli.pair.client"
        in _modules(path.relative_to(PACKAGE), ast.parse(path.read_text()))
    }

    assert importers == {"_adapters/marimo_host/transport.py"}


def test_a_standard_library_module_never_shadows_a_banned_name() -> None:
    assert REACHING - {
        "marimo",
        "anywidget",
        "traitlets",
        "psutil",
        "msgspec",
        "agent_plugins",
    } <= set(sys.stdlib_module_names)
