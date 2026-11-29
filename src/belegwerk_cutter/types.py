"""Contract C input, output, and configuration types."""

from __future__ import annotations

from dataclasses import dataclass

CUTTER_ID = "v4@1.2.2"
# Contract C amendment 2026-10-11: a legal cut is its own identity; bump <n> on any
# change that moves a legal boundary.
LEGAL_SUFFIX = "+legal1"
DOMAINS = ("research", "legal")


@dataclass(frozen=True)
class Unit:
    start: int
    end: int
    label: str
    pages: tuple[int, ...]


@dataclass(frozen=True)
class HeadingCandidate:
    source: str
    text: str
    level: int | None
    start: int | None
    end: int | None
    page: int | None
    coords_raw: str | None


@dataclass(frozen=True)
class BibliographyEntry:
    entry_id: str
    start: int | None
    end: int | None


@dataclass(frozen=True)
class CitationMarker:
    start: int | None
    end: int | None
    entry_id: str | None


@dataclass(frozen=True)
class Table:
    start: int | None
    end: int | None
    serialisation: str
    caption: str | None
    page: int | None


@dataclass(frozen=True)
class PageBox:
    page: int
    media_box: tuple[float, float, float, float]
    rotate: int


@dataclass(frozen=True)
class WordBox:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    text_offset: int
    text_length: int


@dataclass(frozen=True)
class CutInput:
    doc_id: str
    text: str
    units: tuple[Unit, ...]
    headings: tuple[HeadingCandidate, ...]
    bibliography: tuple[BibliographyEntry, ...]
    citations: tuple[CitationMarker, ...]
    tables: tuple[Table, ...]
    pages: tuple[PageBox, ...]
    words: tuple[WordBox, ...] = ()


@dataclass(frozen=True)
class Chunk:
    ranges: tuple[tuple[int, int], ...]
    role: str
    heading_path: tuple[str, ...]
    pages: tuple[int, ...]
    flags: tuple[str, ...] = ()
    text: str | None = None


@dataclass(frozen=True)
class CutReceipt:
    cutter_id: str
    outline_source: str
    outline_confidence: float
    counts: dict[str, int]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class CutResult:
    chunks: tuple[Chunk, ...]
    receipt: CutReceipt


@dataclass(frozen=True)
class CutConfig:
    """Ruled cutter constants which callers may override per invocation."""

    max_tokens: int = 1_024
    min_chars: int = 16
    sentence_split_ladder: bool = True
    heading_source_preference: tuple[str, ...] = (
        "tei",
        "docling",
        "pymupdf4llm",
        "pdf_outline",
    )
    domain: str = "research"

    @property
    def cutter_id(self) -> str:
        """The identity of a cut made with this config (names the search profile)."""

        return CUTTER_ID if self.domain == "research" else CUTTER_ID + LEGAL_SUFFIX

    def __post_init__(self) -> None:
        if type(self.max_tokens) is not int or type(self.min_chars) is not int:
            raise ValueError("max_tokens and min_chars must be integers")
        if type(self.sentence_split_ladder) is not bool:
            raise ValueError("sentence_split_ladder must be boolean")
        if not isinstance(self.heading_source_preference, tuple) or not all(
            isinstance(source, str) for source in self.heading_source_preference
        ):
            raise ValueError("heading_source_preference must be a tuple of strings")
        if self.domain not in DOMAINS:
            raise ValueError("domain must be 'research' or 'legal'")
        if self.max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        if self.min_chars < 0:
            raise ValueError("min_chars must be non-negative")
