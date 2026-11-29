"""Table serialisation into override parts (Contract C §C.3.5).

Split out of ``law.py`` (line budget, see ``scripts/loc.py``) when the legal domain arrived.
Research: parts are cut at statement line breaks. Legal (Contract C amendment
2026-10-11): statements are grouped by row and a part never holds a cell
without its row's first cell (e.g. a case number).
"""

from __future__ import annotations

import re

from .tokens import count_tokens

_LINE_BREAK_CHARS = "\r\n\v\f\x1c\x1d\x1e\x85  "
# The producer's statement line: "Table 2. Row 3, column 1: VI ZR 12/20".
_ROW_STATEMENT_RE = re.compile(r"^Table\s+(?P<table>[^.\s]+)\.\s+Row\s+(?P<row>\d+)\b")


def split_table_serialisation(serialisation: str, max_tokens: int) -> tuple[str, ...]:
    lines = serialisation.splitlines(keepends=True)
    if not lines:
        return (serialisation,)
    parts: list[str] = []
    current = ""
    for line in lines:
        statement = line.rstrip(_LINE_BREAK_CHARS)
        line_break = line[len(statement) :]
        if count_tokens(statement) > max_tokens:
            if current:
                parts.append(current)
                current = ""
            parts.append(line)
            continue
        for fragment in (statement, line_break):
            if not fragment:
                continue
            if not current or count_tokens(current + fragment) <= max_tokens:
                current += fragment
                continue
            parts.append(current)
            current = fragment
    if current or not parts:
        parts.append(current)
    return tuple(parts)


def _row_groups(serialisation: str) -> list[list[str]]:
    groups: dict[tuple[str, str] | int, list[str]] = {}
    for index, line in enumerate(serialisation.splitlines()):
        match = _ROW_STATEMENT_RE.match(line)
        key = (match.group("table"), match.group("row")) if match else index
        groups.setdefault(key, []).append(line)
    return list(groups.values())


def _row_statements(lines: list[str], max_tokens: int) -> list[str]:
    """One statement per row; an over-long row repeats its first cell per part."""

    current, bare = lines[0], True
    statements: list[str] = []
    for line in lines[1:]:
        if bare or count_tokens(f"{current}\n{line}") <= max_tokens:
            current, bare = f"{current}\n{line}", False
            continue
        statements.append(current)
        current = f"{lines[0]}\n{line}"
    statements.append(current)
    return statements


def split_table_rows(serialisation: str, max_tokens: int) -> tuple[str, ...]:
    statements = [
        statement
        for lines in _row_groups(serialisation)
        for statement in _row_statements(lines, max_tokens)
    ]
    parts: list[str] = []
    current = ""
    for statement in statements:
        if current and count_tokens(f"{current}\n{statement}") <= max_tokens:
            current = f"{current}\n{statement}"
            continue
        if current:
            parts.append(current)
        current = statement
    if current or not parts:
        parts.append(current)
    return tuple(parts)
