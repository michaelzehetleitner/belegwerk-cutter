"""Pure, deterministic paper cutting under Contract C."""

from __future__ import annotations

from .types import (
    CUTTER_ID,
    BibliographyEntry,
    Chunk,
    CitationMarker,
    CutConfig,
    CutInput,
    CutReceipt,
    CutResult,
    HeadingCandidate,
    PageBox,
    Table,
    Unit,
    WordBox,
)

__all__ = [
    "CUTTER_ID",
    "BibliographyEntry",
    "Chunk",
    "CitationMarker",
    "CutConfig",
    "CutInput",
    "CutReceipt",
    "CutResult",
    "HeadingCandidate",
    "PageBox",
    "Table",
    "Unit",
    "WordBox",
    "cut",
]


def cut(inp: CutInput, config: CutConfig | None = None) -> CutResult:
    """Cut one paper without importing the law until the entry point is called."""

    from .law import cut as cut_paper

    return cut_paper(inp, config)
