"""Structure rules for the kira package (see CLAUDE.md "Architecture Rules").

These are cheap static checks: they read source files, they do not import them.
"""

import ast
import re
from pathlib import Path

KIRA = Path(__file__).resolve().parents[2] / "kira"
TESTS_UNIT = Path(__file__).resolve().parent

# Modules allowed to pull objects from kira.deps: HTTP/task/CLI entry points.
DEPS_CONSUMERS = {"main.py", "router.py", "sse.py", "dependencies.py", "tasks.py", "cli.py"}

# Interfaces (ABC/Protocol) are only for things with several real implementations.
# None exist today; add a path here together with the second implementation.
INTERFACE_FILES: set[str] = set()


def _sources() -> list[Path]:
    return [
        p
        for p in KIRA.rglob("*.py")
        if "__pycache__" not in p.parts and "migrations" not in p.parts
    ]


def _imported_modules(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
            modules.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            modules.update(a.name for a in node.names)
    return modules


def _rel(path: Path) -> str:
    return path.relative_to(KIRA).as_posix()


def test_routers_are_only_imported_by_main() -> None:
    offenders = [
        _rel(p)
        for p in _sources()
        if p.name != "main.py"
        and any(m.startswith("kira.") and m.endswith(".router") for m in _imported_modules(p))
    ]
    assert offenders == []


def test_routers_do_not_run_sql() -> None:
    offenders = []
    for p in KIRA.rglob("router.py"):
        text = p.read_text()
        if re.search(r"\bselect\(|\b(db|session)\.execute\(|^from sqlalchemy import", text, re.M):
            offenders.append(_rel(p))
    assert offenders == [], "move queries into the feature's repository.py"


def test_only_entry_points_use_the_wiring_module() -> None:
    offenders = [
        _rel(p)
        for p in _sources()
        if p.name != "deps.py"
        and p.name not in DEPS_CONSUMERS
        and any(m == "kira.deps" or m.startswith("kira.deps.") for m in _imported_modules(p))
    ]
    assert offenders == [], "services receive their dependencies; only entry points read kira.deps"


def test_interfaces_live_in_known_places() -> None:
    offenders = []
    for p in _sources():
        tree = ast.parse(p.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = {ast.unparse(b) for b in node.bases}
                if bases & {"ABC", "Protocol"} and _rel(p) not in INTERFACE_FILES:
                    offenders.append(f"{_rel(p)}::{node.name}")
    assert offenders == [], "add an interface only when there are two real implementations"


def test_unit_tests_mirror_the_package_tree() -> None:
    offenders = [
        d.relative_to(TESTS_UNIT).as_posix()
        for d in TESTS_UNIT.rglob("*")
        if d.is_dir()
        and "__pycache__" not in d.parts
        and not (KIRA / d.relative_to(TESTS_UNIT)).is_dir()
    ]
    assert offenders == [], "tests/unit/<x>/ must match kira/<x>/"


def _imports_package(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def test_assistant_core_does_not_import_capabilities() -> None:
    offenders = []
    for p in _sources():
        rel = _rel(p)
        if not rel.startswith("assistant/"):
            continue
        offenders += [
            f"{rel}: {m}"
            for m in sorted(_imported_modules(p))
            if _imports_package(m, "kira.capabilities")
        ]
    assert offenders == [], "share contracts through kira.assistant; wire capabilities in kira.deps"


def test_capabilities_do_not_import_each_other() -> None:
    offenders = []
    for p in _sources():
        parts = _rel(p).split("/")
        if parts[0] != "capabilities" or len(parts) < 3:
            continue
        own = f"kira.capabilities.{parts[1]}"
        offenders += [
            f"{_rel(p)}: {m}"
            for m in sorted(_imported_modules(p))
            if _imports_package(m, "kira.capabilities")
            and not _imports_package(m, own)
            and not _imports_package(m, "kira.capabilities.services")
        ]
    assert offenders == [], "capabilities talk to each other only through the assistant"


def test_core_depends_only_on_settings() -> None:
    offenders = [
        f"{_rel(p)}: {m}"
        for p in _sources()
        if _rel(p).startswith("core/")
        for m in sorted(_imported_modules(p))
        if _imports_package(m, "kira")
        and not _imports_package(m, "kira.core")
        and not _imports_package(m, "kira.config")
    ]
    assert offenders == [], "core/ is the bottom layer: technical helpers that read only settings"


def test_config_depends_only_on_core() -> None:
    # Settings sit just above core/: importing kira.config must not load a feature.
    offenders = [
        m
        for m in sorted(_imported_modules(KIRA / "config.py"))
        if _imports_package(m, "kira") and not _imports_package(m, "kira.core")
    ]
    assert offenders == [], "settings shapes (e.g. RemoteServer) live in kira/config.py"


def test_assistant_core_names_no_capability_tool() -> None:
    # Capabilities declare behaviour on their Plugin (context_kind, private_results, route);
    # the core must not special-case a tool by name such as "documents__read_document".
    tool_name = re.compile(r"(?!mcp__)[a-z][a-z0-9]*__[a-z0-9_]+")
    offenders = [
        f"{_rel(p)}:{node.lineno}: {node.value}"
        for p in _sources()
        if _rel(p).startswith("assistant/")
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and tool_name.fullmatch(node.value)
    ]
    assert offenders == [], "declare the behaviour on the capability's Plugin instead"
