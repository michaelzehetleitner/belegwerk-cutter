"""Contract C's public records and constants remain exact."""

from __future__ import annotations

from dataclasses import fields

from belegwerk_cutter import (
    CUTTER_ID,
    Chunk,
    CutConfig,
    CutInput,
    CutReceipt,
    CutResult,
    cut,
)
from belegwerk_cutter.types import (
    BibliographyEntry,
    CitationMarker,
    HeadingCandidate,
    PageBox,
    Table,
    Unit,
    WordBox,
)


def _field_names(record_type: type[object]) -> tuple[str, ...]:
    return tuple(field.name for field in fields(record_type))


def test_contract_c_dataclass_fields_are_exact() -> None:
    assert _field_names(Unit) == ("start", "end", "label", "pages")
    assert _field_names(HeadingCandidate) == (
        "source",
        "text",
        "level",
        "start",
        "end",
        "page",
        "coords_raw",
    )
    assert _field_names(BibliographyEntry) == ("entry_id", "start", "end")
    assert _field_names(CitationMarker) == ("start", "end", "entry_id")
    assert _field_names(Table) == (
        "start",
        "end",
        "serialisation",
        "caption",
        "page",
    )
    assert _field_names(PageBox) == ("page", "media_box", "rotate")
    assert _field_names(WordBox) == (
        "page",
        "x0",
        "y0",
        "x1",
        "y1",
        "text_offset",
        "text_length",
    )
    assert _field_names(CutInput) == (
        "doc_id",
        "text",
        "units",
        "headings",
        "bibliography",
        "citations",
        "tables",
        "pages",
        "words",
    )
    assert _field_names(Chunk) == (
        "ranges",
        "role",
        "heading_path",
        "pages",
        "flags",
        "text",
    )
    assert _field_names(CutReceipt) == (
        "cutter_id",
        "outline_source",
        "outline_confidence",
        "counts",
        "notes",
    )
    assert _field_names(CutResult) == ("chunks", "receipt")
    assert _field_names(CutConfig) == (
        "max_tokens",
        "min_chars",
        "sentence_split_ladder",
        "heading_source_preference",
        "domain",
    )


def test_public_contract_exports_and_defaults() -> None:
    assert callable(cut)
    assert CUTTER_ID == "v4@1.2.2"
    assert CutConfig() == CutConfig(
        max_tokens=1024,
        min_chars=16,
        sentence_split_ladder=True,
        heading_source_preference=("tei", "docling", "pymupdf4llm", "pdf_outline"),
        domain="research",
    )
