"""Printed heading numbers: title cleaning, levels, and the regression check.

Split out of ``outline.py`` (line budget, see ``scripts/loc.py``) when the legal domain
arrived. The research reading is unchanged. The legal reading (Contract C
amendment 2026-10-11) keeps ``A.`` / ``I.`` / ``1.`` / ``a)`` / ``aa)`` /
``(1)`` as separate levels, and numbering restarts under a new parent.
"""

from __future__ import annotations

import re

DEPTH_CAP = 3

_NUMBERING_RE = re.compile(r"^\s*(\d+(?:[.\-]\d+){0,4})\s*[.)]?\s+(?=\S)")
_APPENDIX_RE = re.compile(r"^\s*(?:Appendix|Anhang)\s+(?:[A-Z]|\d+)\b", re.IGNORECASE)
_ROMAN_RE = re.compile(r"^\s*([IVXLC]+)\s*[.)]\s+(?=\S)")
_LETTER_SPACED_RE = re.compile(r"(?<=\b\w) (?=\w\b)")
_NUMBERED_PIPE_RE = re.compile(r"^(?P<number>\d+(?:\.\d+)*)\s*\|\s*(?=\S)")
_NUMBERED_TITLE_RE = re.compile(
    r"^(?P<number>\d+(?:[.\-]\d+){0,4}[.)]?)\s+(?P<title>\S.*)$"
)
_LEGAL_DOTTED_RE = re.compile(r"^\s*([A-Z]|[IVXLC]+)\.\s+(?=\S)")
_LEGAL_BRACKET_RE = re.compile(r"^\s*(?:([a-z])(\1?)\)|\((\d+)\))\s+(?=\S)")

type NumberingKey = tuple[str, tuple[int, ...]]


def clean_title(value: str) -> str:
    collapsed = " ".join(value.split())
    separated = _NUMBERED_PIPE_RE.sub(r"\g<number> ", collapsed)
    numbered = _NUMBERED_TITLE_RE.match(separated)
    if numbered is not None:
        title = _LETTER_SPACED_RE.sub("", numbered.group("title"))
        return f"{numbered.group('number')} {title}"
    return _LETTER_SPACED_RE.sub("", separated)


def _roman(letters: str) -> int:
    values = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    total = previous = 0
    for char in reversed(letters.upper()):
        current = values[char]
        total += -current if current < previous else current
        previous = max(previous, current)
    return total


def numbering(value: str) -> tuple[int, ...] | None:
    value = clean_title(value)
    match = _NUMBERING_RE.match(value)
    if match is not None:
        return tuple(int(part) for part in re.split(r"[.\-]", match.group(1)))
    if _APPENDIX_RE.match(value) is not None:
        return (10_000,)
    match = _ROMAN_RE.match(value)
    if match is None:
        return None
    total = _roman(match.group(1))
    return (total,) if total else None


def parse_numbering_level(title: str) -> int | None:
    """Return the printed numbering level, capped at three."""

    parsed = numbering(title)
    return min(len(parsed), DEPTH_CAP) if parsed is not None else None


def legal_numbering(value: str) -> NumberingKey | None:
    """Return ``(kind, value)``; a single ``I``/``V``/``X`` reads as Roman."""

    title = clean_title(value)
    dotted = _LEGAL_DOTTED_RE.match(title)
    if dotted is not None:
        token = dotted.group(1)
        if len(token) == 1 and token not in "IVX":
            return "A.", (ord(token) - ord("A") + 1,)
        return ("I.", (_roman(token),)) if _roman(token) else None
    bracket = _LEGAL_BRACKET_RE.match(title)
    if bracket is not None:
        letter, double, number = bracket.groups()
        if number is not None:
            return "(1)", (int(number),)
        return ("aa)" if double else "a)"), (ord(letter) - ord("a") + 1,)
    parsed = numbering(title)
    if parsed is None:
        return None
    return ("1." if len(parsed) == 1 else f"1{'.1' * (len(parsed) - 1)}"), parsed


class NumberingTracker:
    """Reject a printed number that goes backwards within its level."""

    def __init__(self, *, legal: bool) -> None:
        self.legal = legal
        self.by_level: dict[int, tuple[int, ...]] = {}
        self.open: list[NumberingKey] = []

    def accepts(self, title: str) -> bool:
        if self.legal:
            return self._place(legal_numbering(title), check=True) is not None
        parsed = numbering(title)
        if parsed is not None:
            level = min(len(parsed), DEPTH_CAP)
            prior = self.by_level.get(level)
            if prior is not None and parsed < prior:
                return False
            self.by_level[level] = parsed
        return True

    def depth(self, title: str) -> int | None:
        """Legal only: the nesting depth of a numbered heading, None if unnumbered."""

        key = legal_numbering(title)
        depth = self._place(key, check=False)
        return depth if key is not None else None

    def _place(self, key: NumberingKey | None, *, check: bool) -> int | None:
        # An unnumbered heading is a new parent: every open level restarts.
        if key is None:
            self.open.clear()
            return 0
        for index, (kind, prior) in enumerate(self.open):
            if kind == key[0]:
                if check and key[1] < prior:
                    return None
                del self.open[index:]
                break
        self.open.append(key)
        return len(self.open)
