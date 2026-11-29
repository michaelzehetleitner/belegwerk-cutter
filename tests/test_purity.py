"""Static proof that production code stays a pure in-memory library."""

from __future__ import annotations

import ast
from pathlib import Path

_FORBIDDEN_IMPORT_ROOTS = frozenset(
    {
        "aiohttp",
        "datetime",
        "http",
        "io",
        "os",
        "pathlib",
        "random",
        "requests",
        "secrets",
        "socket",
        "sqlite3",
        "subprocess",
        "time",
        "urllib",
    }
)
_FORBIDDEN_CALLS = frozenset(
    {
        "open",
        "read_bytes",
        "read_text",
        "write_bytes",
        "write_text",
        "urlopen",
        "connect",
    }
)


def _production_files() -> tuple[Path, ...]:
    source = Path(__file__).parents[1] / "src" / "belegwerk_cutter"
    return tuple(sorted(source.glob("*.py")))


def test_source_has_no_io_network_clock_randomness_or_database_imports() -> None:
    violations: list[str] = []
    for path in _production_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = {alias.name.partition(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                roots = {str(node.module).partition(".")[0]}
            else:
                continue
            forbidden = sorted(roots & _FORBIDDEN_IMPORT_ROOTS)
            if forbidden:
                violations.append(
                    f"{path.name}:{node.lineno}: imports {', '.join(forbidden)}"
                )
    assert violations == []


def test_source_does_not_call_file_or_network_accessors() -> None:
    violations: list[str] = []
    for path in _production_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr
            else:
                continue
            if name in _FORBIDDEN_CALLS:
                violations.append(f"{path.name}:{node.lineno}: calls {name}")
    assert violations == []
