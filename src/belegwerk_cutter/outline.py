"""Deterministic fusion of caller-supplied heading signals.

Position-producing sources vote for one outline. A quality-gated PDF outline
may replace the levels while retaining the winning source's anchored offsets.
All text, geometry, and word positions arrive in ``CutInput``.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from .numbering import (
    DEPTH_CAP,
    NumberingTracker,
    legal_numbering,
    parse_numbering_level,
)
from .numbering import clean_title as _clean_title
from .numbering import numbering as _numbering
from .types import CutInput, HeadingCandidate, PageBox, WordBox

__all__ = [
    "AGREEMENT_WINDOW_CHARS",
    "DEFAULT_SOURCE_PREFERENCE",
    "DEPTH_CAP",
    "OutlineHeading",
    "OutlineResult",
    "fuse_outline",
    "parse_numbering_level",
    "project_unanchored_headings",
]

POSITION_SOURCES = ("tei", "docling", "pymupdf4llm")
PDF_OUTLINE_SOURCE = "pdf_outline"
DEFAULT_SOURCE_PREFERENCE = (*POSITION_SOURCES, PDF_OUTLINE_SOURCE)

MIN_WINNER_HEADINGS = 3
COVERAGE_GATE_SHARE = 0.5
AGREEMENT_WINDOW_CHARS = 64
CO_WITNESS_SCORE_MARGIN = 0.05
CO_WITNESS_GAP_CHARS = 1_500
PDF_MATCH_SHARE = 0.5
PDF_KNOWN_PAGE_SHARE = 0.5

_PRIVATE_USE = range(0xE000, 0xF900)
_CAPTION_RE = re.compile(
    r"^(fig(?:ure)?|abb(?:ildung)?|tab(?:le|elle)?|scheme)\s*\.?\s*\d+\s*[.:|]?",
    re.IGNORECASE,
)
_ITEM_CODE_RE = re.compile(r"^[A-Z]{2,4}\d{1,3}$")
_LETTER_SPACED_RE = re.compile(r"(?<=\b\w) (?=\w\b)")
_ISSN_RE = re.compile(r"\b\d{4}-\d{3}[\dxX]\b")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "as",
        "at",
        "auf",
        "aus",
        "bei",
        "but",
        "by",
        "das",
        "dem",
        "den",
        "der",
        "des",
        "die",
        "ein",
        "eine",
        "for",
        "from",
        "für",
        "im",
        "in",
        "is",
        "it",
        "mit",
        "nach",
        "of",
        "on",
        "or",
        "the",
        "to",
        "und",
        "von",
        "vom",
        "with",
        "zu",
        "zum",
        "zur",
    }
)
_MASTHEAD_TOKENS = frozenset(
    {
        "articleinfo",
        "openaccess",
        "article",
        "targetarticle",
        "originalarticle",
        "researcharticle",
        "reviewarticle",
        "contentslistsavailableat",
        "journalhomepage",
    }
)
_MASTHEAD_PREFIXES = ("received:", "accepted", "revised:", "published:", "issn")
_SECTION_WORDS = frozenset(
    {
        "abstract",
        "acknowledgements",
        "acknowledgments",
        "appendix",
        "conclusion",
        "conclusions",
        "discussion",
        "einleitung",
        "fazit",
        "introduction",
        "literatur",
        "method",
        "methods",
        "references",
        "results",
        "summary",
        "zusammenfassung",
    }
)


@dataclass(frozen=True)
class OutlineHeading:
    """One anchored heading used by the cut law."""

    start: int
    end: int
    text: str
    level: int
    source: str


@dataclass(frozen=True)
class OutlineResult:
    """The winning, anchored outline and its plain explanatory facts."""

    headings: tuple[OutlineHeading, ...]
    source: str
    confidence: float
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class _IndexedCandidate:
    index: int
    value: HeadingCandidate


@dataclass(frozen=True)
class _LaneEvaluation:
    source: str
    rows: tuple[_IndexedCandidate, ...]
    survivors: tuple[_IndexedCandidate, ...]
    cleanliness: float | None
    coverage: float | None = None
    agreement: float | None = None
    pdf_concordance: float | None = None
    score: float | None = None
    eligible: bool = False


@dataclass(frozen=True)
class _Placed:
    row: _IndexedCandidate
    role: str


@dataclass(frozen=True)
class _ProjectionFacts:
    projected: int = 0
    discarded_fragments: int = 0
    unsupported_rotation: int = 0


@dataclass(frozen=True)
class _Region:
    page: int
    x: float
    y: float
    width: float
    height: float


class _PageLookup:
    """Efficiently infer the page intersecting one text range."""

    def __init__(self, words: Sequence[WordBox]) -> None:
        self.words = tuple(
            sorted(words, key=lambda word: (word.text_offset, word.page))
        )
        self.starts = tuple(word.text_offset for word in self.words)

    def for_range(self, start: int, end: int) -> int | None:
        if not self.words or end <= start:
            return None
        index = bisect_left(self.starts, start)
        if index and self._overlaps(self.words[index - 1], start, end):
            return self.words[index - 1].page
        while index < len(self.words) and self.words[index].text_offset < end:
            word = self.words[index]
            if self._overlaps(word, start, end):
                return word.page
            index += 1
        return None

    @staticmethod
    def _overlaps(word: WordBox, start: int, end: int) -> bool:
        return word.text_offset < end and start < word.text_offset + word.text_length


def _normalise_title(value: str) -> str:
    return _clean_title(value).casefold()


def _collapse_title_whitespace(value: str) -> str:
    return " ".join(value.split())


def _collapse_letter_spacing(value: str) -> str:
    collapsed = _clean_title(value)
    return _LETTER_SPACED_RE.sub("", collapsed).replace(" ", "").casefold()


def _page_dimensions(page: PageBox) -> tuple[float, float] | None:
    x0, y0, x1, y1 = page.media_box
    values = (x0, y0, x1, y1)
    if not all(math.isfinite(value) for value in values):
        return None
    width = abs(x1 - x0)
    height = abs(y1 - y0)
    if width <= 0 or height <= 0:
        return None
    return width, height


def _parse_region(
    fragment: str, pages: Mapping[int, PageBox]
) -> tuple[_Region | None, str | None]:
    fields = [field.strip() for field in fragment.split(",")]
    if len(fields) == 9:
        fields = [
            fields[0],
            *(f"{fields[index]}.{fields[index + 1]}" for index in range(1, 9, 2)),
        ]
    if len(fields) != 5:
        return None, "malformed"
    try:
        raw_page, x, y, width, height = (float(field) for field in fields)
    except ValueError:
        return None, "malformed"
    values = (raw_page, x, y, width, height)
    if not all(math.isfinite(value) for value in values):
        return None, "malformed"
    if not raw_page.is_integer() or raw_page < 1:
        return None, "malformed"

    # TEI surface numbers are 1-based; Contract C page and word boxes are 0-based.
    page_index = int(raw_page) - 1
    page = pages.get(page_index)
    if page is None:
        return None, "outside_page"
    if page.rotate % 360 != 0:
        return None, "unsupported_rotation"
    dimensions = _page_dimensions(page)
    if dimensions is None:
        return None, "outside_page"
    page_width, page_height = dimensions
    if (
        width <= 0
        or height <= 0
        or x < 0
        or y < 0
        or x + width > page_width
        or y + height > page_height
    ):
        return None, "outside_page"
    return _Region(page_index, x, y, width, height), None


def _word_is_inside(word: WordBox, region: _Region, text_length: int) -> bool:
    if word.page != region.page or word.text_length <= 0 or word.text_offset < 0:
        return False
    if word.text_offset + word.text_length > text_length:
        return False
    if not all(math.isfinite(value) for value in (word.x0, word.y0, word.x1, word.y1)):
        return False
    centre_x = (word.x0 + word.x1) / 2
    centre_y = (word.y0 + word.y1) / 2
    return (
        region.x <= centre_x <= region.x + region.width
        and region.y <= centre_y <= region.y + region.height
    )


def _project_coordinates(
    inp: CutInput,
) -> tuple[tuple[HeadingCandidate, ...], _ProjectionFacts]:
    pages = {page.page: page for page in inp.pages}
    words_by_page: dict[int, list[WordBox]] = {}
    for word in inp.words:
        words_by_page.setdefault(word.page, []).append(word)
    for words in words_by_page.values():
        words.sort(key=lambda word: (word.text_offset, word.x0, word.y0))

    projected: list[HeadingCandidate] = []
    projected_count = discarded = unsupported = 0
    for candidate in inp.headings:
        if (
            candidate.source != "tei"
            or (candidate.start is not None and candidate.end is not None)
            or not candidate.coords_raw
        ):
            projected.append(candidate)
            continue
        regions: list[_Region] = []
        for fragment in candidate.coords_raw.split(";"):
            if not fragment.strip():
                continue
            region, failure = _parse_region(fragment, pages)
            if region is not None:
                regions.append(region)
            else:
                discarded += 1
                unsupported += failure == "unsupported_rotation"
        matching_words = {
            (word.page, word.text_offset, word.text_length): word
            for region in regions
            for word in words_by_page.get(region.page, ())
            if _word_is_inside(word, region, len(inp.text))
        }
        if matching_words:
            ordered = sorted(matching_words.values(), key=lambda word: word.text_offset)
            start = ordered[0].text_offset
            end = max(word.text_offset + word.text_length for word in ordered)
            projected.append(
                replace(candidate, start=start, end=end, page=ordered[0].page)
            )
            projected_count += 1
        else:
            projected.append(candidate)
    return tuple(projected), _ProjectionFacts(projected_count, discarded, unsupported)


def project_unanchored_headings(inp: CutInput) -> tuple[HeadingCandidate, ...]:
    """Repair and project usable TEI coordinates, preserving input order."""

    return _project_coordinates(inp)[0]


def _source_order(preference: Sequence[str]) -> tuple[str, ...]:
    requested = tuple(preference)
    if len(set(requested)) != len(requested):
        raise ValueError("heading source preference must not contain duplicates")
    unknown = set(requested) - set(DEFAULT_SOURCE_PREFERENCE)
    if unknown:
        raise ValueError(f"unsupported heading source preference: {sorted(unknown)!r}")
    return (
        *requested,
        *(source for source in DEFAULT_SOURCE_PREFERENCE if source not in requested),
    )


def _source_rank(source: str, order: Sequence[str]) -> int:
    return order.index(source)


def _candidate_failure(
    row: _IndexedCandidate,
    *,
    text_length: int,
    furniture: Sequence[tuple[int, int]],
    pdf_titles: frozenset[str],
    previous: _IndexedCandidate | None,
    numbering: NumberingTracker,
    require_anchor: bool,
) -> str | None:
    candidate = row.value
    if require_anchor and (candidate.start is None or candidate.end is None):
        return "unanchored"
    if (candidate.start is None) != (candidate.end is None):
        return "incomplete_range"
    if (
        candidate.start is not None
        and candidate.end is not None
        and not (0 <= candidate.start < candidate.end <= text_length)
    ):
        return "invalid_range"
    if candidate.page is not None and (
        isinstance(candidate.page, bool)
        or not isinstance(candidate.page, int)
        or candidate.page < 0
    ):
        return "invalid_page"
    if candidate.level is not None and (
        isinstance(candidate.level, bool)
        or not isinstance(candidate.level, int)
        or candidate.level < 1
    ):
        return "invalid_level"

    title = _clean_title(candidate.text)
    if len(title) < 3 or not any(char.isalnum() for char in title):
        return "degenerate"
    if any(ord(char) in _PRIVATE_USE for char in title):
        return "private_use"
    words = re.findall(r"[^\W\d_]+", title, flags=re.UNICODE)
    if not any(len(word) >= 3 for word in words):
        return "degenerate"
    if _normalise_title(title) in _STOPWORDS:
        return "stopword"
    if sum(char.isalpha() for char in title) / len(title) < 0.5:
        return "low_alpha"
    if _CAPTION_RE.match(title):
        return "caption"
    pipe_parts = [part for part in title.split("|") if part.strip()]
    comma_parts = [part.strip() for part in title.split(",") if part.strip()]
    if len(pipe_parts) >= 2 or (
        len(comma_parts) >= 4 and all(len(part.split()) <= 3 for part in comma_parts)
    ):
        return "keyword_list"

    collapsed = _collapse_letter_spacing(title)
    lowered = title.casefold()
    if collapsed not in _SECTION_WORDS and (
        _ISSN_RE.search(title)
        or lowered.replace(" ", "") in _MASTHEAD_TOKENS
        or collapsed in _MASTHEAD_TOKENS
        or any(lowered.startswith(prefix) for prefix in _MASTHEAD_PREFIXES)
    ):
        return "masthead"
    if (
        candidate.start is not None
        and candidate.end is not None
        and any(
            candidate.start < end and start < candidate.end for start, end in furniture
        )
    ):
        return "furniture"
    if len(title) > 120 or len(title.split()) > 15:
        return "body_fused"
    if (
        previous is not None
        and previous.value.start == candidate.start
        and _normalise_title(previous.value.text) == _normalise_title(title)
    ):
        return "duplicate"
    if _ITEM_CODE_RE.fullmatch(title) and _normalise_title(title) not in pdf_titles:
        return "item_code"

    if not numbering.accepts(title):
        return "numbering_regression"
    return None


def _evaluate_lane(
    source: str,
    rows: Iterable[_IndexedCandidate],
    *,
    text_length: int,
    furniture: Sequence[tuple[int, int]],
    pdf_titles: frozenset[str],
    require_anchor: bool = True,
    legal: bool = False,
) -> _LaneEvaluation:
    ordered = tuple(
        sorted(
            rows,
            key=lambda row: (
                row.value.start if row.value.start is not None else -1,
                _normalise_title(row.value.text),
                row.index,
            ),
        )
    )
    survivors: list[_IndexedCandidate] = []
    numbering = NumberingTracker(legal=legal)
    for row in ordered:
        failure = _candidate_failure(
            row,
            text_length=text_length,
            furniture=furniture,
            pdf_titles=pdf_titles,
            previous=survivors[-1] if survivors else None,
            numbering=numbering,
            require_anchor=require_anchor,
        )
        if failure is None:
            survivors.append(row)
    cleanliness = len(survivors) / len(ordered) if ordered else None
    return _LaneEvaluation(source, ordered, tuple(survivors), cleanliness)


def _candidate_page(row: _IndexedCandidate, lookup: _PageLookup) -> int | None:
    candidate = row.value
    if candidate.page is not None:
        return candidate.page
    if candidate.start is None or candidate.end is None:
        return None
    return lookup.for_range(candidate.start, candidate.end)


def _agrees(row: _IndexedCandidate, peers: Sequence[_LaneEvaluation]) -> bool:
    candidate = row.value
    if candidate.start is None:
        return False
    title = _normalise_title(candidate.text)
    return any(
        peer.value.start is not None
        and _normalise_title(peer.value.text) == title
        and abs(peer.value.start - candidate.start) <= AGREEMENT_WINDOW_CHARS
        for lane in peers
        for peer in lane.survivors
    )


def _pdf_entries(
    indexed: Sequence[_IndexedCandidate],
) -> tuple[_IndexedCandidate, ...]:
    valid: list[_IndexedCandidate] = []
    for row in indexed:
        candidate = row.value
        title = _clean_title(candidate.text)
        if candidate.source != PDF_OUTLINE_SOURCE:
            continue
        if (
            candidate.level is None
            or isinstance(candidate.level, bool)
            or not isinstance(candidate.level, int)
            or not 1 <= candidate.level <= DEPTH_CAP
            or len(title) < 3
            or not any(char.isalpha() for char in title)
            or _CAPTION_RE.match(title)
            or (candidate.page is not None and candidate.page < 0)
        ):
            continue
        valid.append(row)
    return tuple(valid)


def _pdf_concordance(
    rows: Sequence[_IndexedCandidate],
    pdf_entries: Sequence[_IndexedCandidate],
    lookup: _PageLookup,
) -> float | None:
    known = [entry for entry in pdf_entries if entry.value.page is not None]
    if not known:
        return None
    comparisons = matches = 0
    for row in rows:
        page = _candidate_page(row, lookup)
        if page is None:
            continue
        comparisons += 1
        title = _normalise_title(row.value.text)
        if any(
            entry.value.page == page and _normalise_title(entry.value.text) == title
            for entry in known
        ):
            matches += 1
    return matches / comparisons if comparisons else None


def _weighted_score(evaluation: _LaneEvaluation) -> float | None:
    terms = (
        (0.35, evaluation.cleanliness),
        (0.25, evaluation.coverage),
        (0.25, evaluation.agreement),
        (0.15, evaluation.pdf_concordance),
    )
    present = [(weight, value) for weight, value in terms if value is not None]
    if not present:
        return None
    total_weight = sum(weight for weight, _ in present)
    return sum(weight * value for weight, value in present) / total_weight


def _score_lanes(
    evaluations: Mapping[str, _LaneEvaluation],
    pdf_entries: Sequence[_IndexedCandidate],
    lookup: _PageLookup,
) -> dict[str, _LaneEvaluation]:
    maximum = max((len(lane.survivors) for lane in evaluations.values()), default=0)
    scored: dict[str, _LaneEvaluation] = {}
    for source, lane in evaluations.items():
        if not lane.rows:
            scored[source] = lane
            continue
        coverage = len(lane.survivors) / maximum if maximum else None
        peers = [peer for other, peer in evaluations.items() if other != source]
        agreement = (
            sum(_agrees(row, peers) for row in lane.survivors) / len(lane.survivors)
            if lane.survivors and any(peer.survivors for peer in peers)
            else None
        )
        pdf_concordance = _pdf_concordance(lane.survivors, pdf_entries, lookup)
        provisional = replace(
            lane,
            coverage=coverage,
            agreement=agreement,
            pdf_concordance=pdf_concordance,
            eligible=(
                len(lane.survivors) >= MIN_WINNER_HEADINGS
                and len(lane.survivors) >= COVERAGE_GATE_SHARE * maximum
            ),
        )
        scored[source] = replace(provisional, score=_weighted_score(provisional))
    return scored


def _pick_winner(
    lanes: Sequence[_LaneEvaluation], order: Sequence[str]
) -> _LaneEvaluation:
    return min(
        lanes,
        key=lambda lane: (
            -(lane.score if lane.score is not None else -1.0),
            -len(lane.survivors),
            -(lane.pdf_concordance if lane.pdf_concordance is not None else -1.0),
            _source_rank(lane.source, order),
        ),
    )


def _co_witnesses(
    winner: _LaneEvaluation,
    lanes: Sequence[_LaneEvaluation],
    order: Sequence[str],
) -> tuple[list[_Placed], tuple[str, ...]]:
    placed = [_Placed(row, "winner") for row in winner.survivors]
    used_sources: list[str] = []
    witnesses = sorted(
        (
            lane
            for lane in lanes
            if lane.source != winner.source
            and lane.score is not None
            and winner.score is not None
            and winner.score - lane.score <= CO_WITNESS_SCORE_MARGIN
        ),
        key=lambda lane: (-(lane.score or 0.0), _source_rank(lane.source, order)),
    )
    for witness in witnesses:
        inserted = False
        for row in witness.survivors:
            candidate = row.value
            assert candidate.start is not None
            starts = sorted(
                item.row.value.start
                for item in placed
                if item.row.value.start is not None
            )
            before = max(
                (start for start in starts if start <= candidate.start), default=0
            )
            after = min(
                (start for start in starts if start > candidate.start),
                default=candidate.start + CO_WITNESS_GAP_CHARS + 1,
            )
            if after - before < CO_WITNESS_GAP_CHARS:
                continue
            title = _normalise_title(candidate.text)
            if any(
                item.row.value.start is not None
                and abs(item.row.value.start - candidate.start)
                <= AGREEMENT_WINDOW_CHARS
                and _normalise_title(item.row.value.text) == title
                for item in placed
            ):
                continue
            placed.append(_Placed(row, "support"))
            inserted = True
        if inserted:
            used_sources.append(witness.source)
    placed.sort(
        key=lambda item: (
            item.row.value.start if item.row.value.start is not None else -1,
            item.role != "winner",
            _source_rank(item.row.value.source, order),
            item.row.index,
        )
    )
    return placed, tuple(used_sources)


def _unique_exact_anchor(text: str, title: str) -> tuple[int, int] | None:
    words = title.split()
    if not words:
        return None
    pattern = re.compile(r"\s+".join(re.escape(word) for word in words), re.IGNORECASE)
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        return None
    return matches[0].span()


def _exact_text_candidates(
    indexed: Sequence[_IndexedCandidate], text: str
) -> tuple[tuple[_IndexedCandidate, ...], int]:
    anchored: list[_IndexedCandidate] = []
    count = 0
    for row in indexed:
        candidate = row.value
        if candidate.source not in POSITION_SOURCES:
            continue
        if candidate.start is not None and candidate.end is not None:
            anchored.append(row)
            continue
        span = _unique_exact_anchor(text, _collapse_title_whitespace(candidate.text))
        if span is None:
            span = _unique_exact_anchor(text, _clean_title(candidate.text))
        if span is None:
            anchored.append(row)
            continue
        anchored.append(
            _IndexedCandidate(row.index, replace(candidate, start=span[0], end=span[1]))
        )
        count += 1
    return tuple(anchored), count


def _fallback(
    indexed: Sequence[_IndexedCandidate],
    inp: CutInput,
    furniture: Sequence[tuple[int, int]],
    pdf_titles: frozenset[str],
    order: Sequence[str],
    legal: bool = False,
) -> tuple[list[_Placed], float, str, int]:
    read = legal_numbering if legal else _numbering
    exact_rows, exact_count = _exact_text_candidates(indexed, inp.text)
    exact_lanes = {
        source: _evaluate_lane(
            source,
            (row for row in exact_rows if row.value.source == source),
            text_length=len(inp.text),
            furniture=furniture,
            pdf_titles=pdf_titles,
            legal=legal,
        )
        for source in POSITION_SOURCES
    }

    docling = exact_lanes["docling"]
    if docling.survivors:
        rows = list(docling.survivors)
        first = 0
        for index, row in enumerate(rows):
            collapsed = _collapse_letter_spacing(row.value.text)
            first_word = _normalise_title(row.value.text).split(" ", 1)[0]
            if (
                collapsed in _SECTION_WORDS
                or first_word in _SECTION_WORDS
                or read(row.value.text)
            ):
                first = index
                break
        confidence = min(0.49, docling.cleanliness or 0.0)
        return (
            [_Placed(row, "fallback") for row in rows[first:]],
            confidence,
            "cleaned_docling",
            exact_count,
        )

    numbered = [
        row
        for source in POSITION_SOURCES
        for row in exact_lanes[source].survivors
        if read(row.value.text) is not None
    ]
    numbered.sort(
        key=lambda row: (
            row.value.start if row.value.start is not None else -1,
            _source_rank(row.value.source, order),
            row.index,
        )
    )
    if numbered:
        return (
            [_Placed(row, "fallback") for row in numbered],
            0.25,
            "numbering_only",
            exact_count,
        )
    return [], 0.0, "none", exact_count


def _match_pdf_hierarchy(
    entries: Sequence[_IndexedCandidate],
    placed: Sequence[_Placed],
    lookup: _PageLookup,
) -> tuple[dict[int, int], bool, float | None, float | None]:
    available = list(placed)
    used: set[int] = set()
    levels: dict[int, int] = {}
    known_agreement: list[bool] = []
    matches = 0
    for entry in entries:
        same_title = [
            item
            for item in available
            if item.row.index not in used
            and _normalise_title(item.row.value.text)
            == _normalise_title(entry.value.text)
        ]
        if not same_title:
            continue
        same_title.sort(
            key=lambda item: (
                0
                if entry.value.page is not None
                and _candidate_page(item.row, lookup) == entry.value.page
                else 1,
                item.row.value.start if item.row.value.start is not None else -1,
                item.row.index,
            )
        )
        matched = same_title[0]
        used.add(matched.row.index)
        matches += 1
        assert entry.value.level is not None
        levels[matched.row.index] = entry.value.level
        heading_page = _candidate_page(matched.row, lookup)
        if entry.value.page is not None and heading_page is not None:
            known_agreement.append(entry.value.page == heading_page)

    match_share = matches / len(entries) if entries else None
    page_share = (
        sum(known_agreement) / len(known_agreement) if known_agreement else None
    )
    accepted = (
        bool(entries)
        and match_share is not None
        and match_share >= PDF_MATCH_SHARE
        and page_share is not None
        and page_share >= PDF_KNOWN_PAGE_SHARE
    )
    return (levels if accepted else {}), accepted, match_share, page_share


def _build_headings(
    placed: Sequence[_Placed], pdf_levels: Mapping[int, int], legal: bool = False
) -> tuple[OutlineHeading, ...]:
    numbering = NumberingTracker(legal=True)
    result: list[OutlineHeading] = []
    seen_starts: set[int] = set()
    previous_level = 1
    for item in placed:
        candidate = item.row.value
        if (
            candidate.start is None
            or candidate.end is None
            or candidate.start in seen_starts
        ):
            continue
        depth = numbering.depth(candidate.text) if legal else None
        level = pdf_levels.get(item.row.index)
        if level is None:
            level = depth if legal else parse_numbering_level(candidate.text)
        if level is None:
            level = candidate.level
        if level is None:
            level = previous_level
        level = min(max(1, level), DEPTH_CAP)
        if result:
            level = min(level, previous_level + 1)
        else:
            level = 1
        previous_level = level
        seen_starts.add(candidate.start)
        result.append(
            OutlineHeading(
                start=candidate.start,
                end=candidate.end,
                text=_clean_title(candidate.text),
                level=level,
                source=candidate.source,
            )
        )
    return tuple(result)


def _validate_result(result: OutlineResult, text_length: int) -> None:
    previous = -1
    for heading in result.headings:
        if not (0 <= heading.start < heading.end <= text_length):
            raise ValueError("fused heading range is outside input text")
        if heading.start <= previous:
            raise ValueError("fused heading starts must be strictly ascending")
        if not 1 <= heading.level <= DEPTH_CAP:
            raise ValueError("fused heading level is invalid")
        previous = heading.start
    if not 0.0 <= result.confidence <= 1.0:
        raise ValueError("outline confidence must lie in [0, 1]")


def fuse_outline(
    inp: CutInput,
    source_preference: Sequence[str] = DEFAULT_SOURCE_PREFERENCE,
    *,
    legal: bool = False,
) -> OutlineResult:
    """Fuse heading sources into one deterministic anchored outline."""

    order = _source_order(source_preference)
    projected, projection = _project_coordinates(inp)
    indexed = tuple(
        _IndexedCandidate(index, candidate) for index, candidate in enumerate(projected)
    )
    unsupported = {candidate.source for candidate in projected} - set(
        DEFAULT_SOURCE_PREFERENCE
    )
    if unsupported:
        raise ValueError(f"unsupported heading source: {sorted(unsupported)!r}")

    pdf_entries = _pdf_entries(indexed)
    pdf_titles = frozenset(_normalise_title(row.value.text) for row in pdf_entries)
    furniture = tuple(
        (unit.start, unit.end)
        for unit in inp.units
        if unit.label in {"page_header", "page_footer"}
    )
    lanes = {
        source: _evaluate_lane(
            source,
            (row for row in indexed if row.value.source == source),
            text_length=len(inp.text),
            furniture=furniture,
            pdf_titles=pdf_titles,
            legal=legal,
        )
        for source in POSITION_SOURCES
    }
    lookup = _PageLookup(inp.words)
    lanes = _score_lanes(lanes, pdf_entries, lookup)
    eligible = [lane for lane in lanes.values() if lane.eligible]

    notes = [
        f"coords_projected={projection.projected}",
        f"coords_fragments_discarded={projection.discarded_fragments}",
    ]
    if projection.unsupported_rotation:
        notes.append(
            f"coords_rotated_pages_unprojected={projection.unsupported_rotation}"
        )

    if eligible:
        winner = _pick_winner(eligible, order)
        placed, supporting_sources = _co_witnesses(winner, tuple(lanes.values()), order)
        confidence = winner.score or 0.0
        position_source = winner.source
        if supporting_sources:
            notes.append(f"supporting_sources={','.join(supporting_sources)}")
    else:
        placed, confidence, fallback_step, exact_count = _fallback(
            indexed, inp, furniture, pdf_titles, order, legal
        )
        position_source = "fallback" if placed else "none"
        notes.append(f"fallback={fallback_step}")
        if exact_count:
            notes.append(f"exact_text_anchors={exact_count}")

    pdf_levels, pdf_accepted, match_share, page_share = _match_pdf_hierarchy(
        pdf_entries, placed, lookup
    )
    if pdf_entries:
        state = "accepted" if pdf_accepted else "rejected"
        notes.append(f"pdf_hierarchy={state}")
        if match_share is not None:
            notes.append(f"pdf_match_share={match_share:.6f}")
        if page_share is not None:
            notes.append(f"pdf_page_match_share={page_share:.6f}")
    if pdf_accepted:
        notes.append(f"position_source={position_source}")
        source = PDF_OUTLINE_SOURCE
    else:
        source = position_source

    result = OutlineResult(
        headings=_build_headings(placed, pdf_levels, legal),
        source=source,
        confidence=confidence,
        notes=tuple(notes),
    )
    _validate_result(result, len(inp.text))
    return result
