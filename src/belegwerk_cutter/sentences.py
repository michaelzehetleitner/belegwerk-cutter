"""Conservative German-aware sentence and word boundary helpers."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .tokens import capped_prefix_end, count_tokens

_BOUNDARY_RE = re.compile(
    r"(?P<terminal>[.!?][\"'»”’)]{0,2})(?P<space>\s+)(?=[\"'„“‚‘»(\[]*[A-ZÄÖÜ0-9])"
)
_PARAGRAPH_RE = re.compile(r"\n[ \t]*\n+")
_WORD_END_RE = re.compile(r"\S+(?=\s|$)")
_INITIAL_RE = re.compile(r"(?:^|\s)(?:[A-ZÄÖÜ]\.){1,3}$")
_NUMBER_RE = re.compile(r"\b\d+$")
_ENUMERATION_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:\(?\d{1,3}(?:\.\d{1,3})*\)?|[A-ZÄÖÜ])\.$"
)
_ABBREVIATIONS = frozenset(
    {
        "abb.",
        "abs.",
        "art.",
        "bsp.",
        "bzw.",
        "ca.",
        "cf.",
        "d.h.",
        "dr.",
        "e.g.",
        "eq.",
        "etc.",
        "etal.",
        "evtl.",
        "fig.",
        "ggf.",
        "hrsg.",
        "i.e.",
        "jg.",
        "kap.",
        "nr.",
        "prof.",
        "s.",
        "sog.",
        "tab.",
        "u.a.",
        "u.ä.",
        "vgl.",
        "z.b.",
    }
)
_SPACED_ABBREVIATIONS = ("d.h.", "e.g.", "i.e.", "u.a.", "u.ä.", "z.b.")
# Legal domain (Contract C amendment 2026-10-11). Whole words only, so that
# "Sachverhalt." or "Begriff." never read as "Alt." or "ff.".
_LEGAL_ABBREVIATION_RE = re.compile(
    r"(?<!\w)(?:Rn|Az|Aufl|Ziff|Alt|Anm|[Gg]em|ff|Hs|Var"
    r"|[Ii]\.\s?V\.\s?m|[Aa]\.\s?F|[Nn]\.\s?F)\."
)


def _legal_abbreviation_dots(segment: str) -> frozenset[int]:
    return frozenset(
        match.start() + index
        for match in _LEGAL_ABBREVIATION_RE.finditer(segment)
        for index, char in enumerate(match.group())
        if char == "."
    )


def _normalise_tail(value: str) -> str:
    return re.sub(r"\s+", "", value.casefold())


def _is_abbreviation(text: str, terminal_start: int) -> bool:
    prefix = text[: terminal_start + 1]
    compact_tail = _normalise_tail(prefix[-12:])
    if any(compact_tail.endswith(item) for item in _ABBREVIATIONS):
        return True
    if _INITIAL_RE.search(prefix):
        return True
    if _ENUMERATION_RE.search(prefix):
        return True

    # Suppress both dots of spaced forms such as ``z. B.`` and ``d. h.``.
    window = _normalise_tail(text[max(0, terminal_start - 2) : terminal_start + 6])
    if any(window.startswith(item) for item in _SPACED_ABBREVIATIONS):
        return True

    # German ordinals and numbered headings use the period as syntax:
    # ``3. Kapitel`` and ``2.1. Methoden`` are not sentence boundaries.
    return bool(text[terminal_start] == "." and _NUMBER_RE.search(prefix[:-1]))


def sentence_boundaries(
    text: str, start: int = 0, end: int | None = None, *, legal: bool = False
) -> tuple[int, ...]:
    """Return deterministic absolute legal split offsets in a text range.

    Blank-line paragraph breaks form the first rung.  Punctuation followed by
    an uppercase German/Latin letter or digit forms the second, with common
    German scholarly abbreviations and initials suppressed.  ``end`` is always
    included for a non-empty range, so callers retain complete coverage.
    ``legal`` also suppresses the legal abbreviations (Rn., Aufl., i.V.m., …).
    """

    stop = len(text) if end is None else end
    if not 0 <= start <= stop <= len(text):
        raise ValueError("range must lie within text")
    if start == stop:
        return ()

    segment = text[start:stop]
    boundaries = {start + match.end() for match in _PARAGRAPH_RE.finditer(segment)}
    legal_dots = _legal_abbreviation_dots(segment) if legal else frozenset()
    for match in _BOUNDARY_RE.finditer(segment):
        terminal_start = match.start("terminal")
        if match.group("terminal").startswith(".") and (
            terminal_start in legal_dots or _is_abbreviation(segment, terminal_start)
        ):
            continue
        boundaries.add(start + match.end("space"))
    boundaries.add(stop)
    return tuple(sorted(boundary for boundary in boundaries if boundary > start))


def sentence_ranges(
    text: str, start: int = 0, end: int | None = None
) -> tuple[tuple[int, int], ...]:
    """Return a complete sequence of half-open sentence-like ranges."""

    stop = len(text) if end is None else end
    cursor = start
    ranges: list[tuple[int, int]] = []
    for boundary in sentence_boundaries(text, start, stop):
        if boundary > cursor:
            ranges.append((cursor, boundary))
            cursor = boundary
    return tuple(ranges)


def _word_ends(text: str, start: int, end: int) -> Iterator[int]:
    segment = text[start:end]
    for match in _WORD_END_RE.finditer(segment):
        yield start + match.end()


def _furthest_legal_end(
    candidates: tuple[int, ...], cursor: int, token_end: int
) -> int | None:
    legal = (candidate for candidate in candidates if cursor < candidate <= token_end)
    return max(legal, default=None)


def split_range(
    text: str,
    start: int,
    end: int,
    *,
    max_tokens: int,
    sentence_split_ladder: bool = True,
    legal: bool = False,
) -> tuple[tuple[int, int], ...]:
    """Split beneath a token ceiling, preferring sentence then word ends.

    Raises ``ValueError`` only when one whitespace-delimited word itself exceeds
    the ceiling; satisfying both the ceiling and no-mid-word rule is then
    impossible.
    """

    if not 0 <= start <= end <= len(text):
        raise ValueError("range must lie within text")
    if max_tokens < 1:
        raise ValueError("max_tokens must be positive")
    if start == end:
        return ()

    sentence_candidates = sentence_boundaries(text, start, end, legal=legal)
    word_candidates = tuple(_word_ends(text, start, end))
    pieces: list[tuple[int, int]] = []
    cursor = start

    while cursor < end:
        if count_tokens(text[cursor:end]) <= max_tokens:
            pieces.append((cursor, end))
            break

        token_end = capped_prefix_end(text, cursor, end, max_tokens)
        split_at = None
        if sentence_split_ladder:
            split_at = _furthest_legal_end(sentence_candidates, cursor, token_end)
        if split_at is None:
            split_at = _furthest_legal_end(word_candidates, cursor, token_end)
        if split_at is None:
            raise ValueError("a single word exceeds max_tokens")

        # BPE boundaries can change when a candidate is encoded alone.  Retreat
        # deterministically until the actual piece fits.
        legal_ends = tuple(
            candidate
            for candidate in (*sentence_candidates, *word_candidates)
            if cursor < candidate <= split_at
        )
        while count_tokens(text[cursor:split_at]) > max_tokens:
            earlier = tuple(
                candidate for candidate in legal_ends if candidate < split_at
            )
            if not earlier:
                raise ValueError("a single word exceeds max_tokens")
            split_at = max(earlier)

        pieces.append((cursor, split_at))
        cursor = split_at

    return tuple(pieces)
