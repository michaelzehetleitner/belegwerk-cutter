# Contract C — the cutter (v1, 2026-08-21)

`belegwerk-cutter` turns ONE paper's plain inputs into chunks. It is a **pure library**: no
SQLite, no file I/O, no PDF library, no network, no identity machinery. The search repo
(`belegwerk-search`) builds `CutInput` from `paper.sqlite` (Contract A) and `source.pdf`
(pypdf for the PDF outline) and consumes the result. Docling paragraphs provide text units; the search adapter may use pypdf for PDF outline information.

## C.1 Input

```python
@dataclass(frozen=True)
class Unit:            # a text unit with its label; offsets are Unicode code points into CutInput.text, [start, end)
    start: int; end: int
    label: str         # paragraph | list_item | caption | footnote | formula | table | code | title | page_header | page_footer | picture | other
    pages: tuple[int, ...]            # 0-based page indexes

@dataclass(frozen=True)
class HeadingCandidate:
    source: str        # docling | pymupdf4llm | tei | pdf_outline
    text: str
    level: int | None
    start: int | None  # None = unanchored (no text position known)
    end: int | None
    page: int | None
    coords_raw: str | None   # the producer's raw coordinate string, if any (tei: "page,x,y,w,h;…", possibly decimal-comma-malformed)

@dataclass(frozen=True)
class BibliographyEntry:
    entry_id: str; start: int | None; end: int | None

@dataclass(frozen=True)
class CitationMarker:
    start: int | None; end: int | None; entry_id: str | None

@dataclass(frozen=True)
class Table:
    start: int | None; end: int | None; serialisation: str; caption: str | None; page: int | None

@dataclass(frozen=True)
class PageBox:          # geometry for coordinate→offset projection
    page: int; media_box: tuple[float, float, float, float]; rotate: int

@dataclass(frozen=True)
class WordBox:          # optional; PDF points, top-left origin
    page: int; x0: float; y0: float; x1: float; y1: float; text_offset: int; text_length: int

@dataclass(frozen=True)
class CutInput:
    doc_id: str
    text: str
    units: tuple[Unit, ...]                 # ascending, non-overlapping; gaps allowed — the CALLER guarantees this (Contract A §A.4 normalisation); overlap is a caller bug and raises ValueError
    headings: tuple[HeadingCandidate, ...]  # all sources, un-deduplicated
    bibliography: tuple[BibliographyEntry, ...]
    citations: tuple[CitationMarker, ...]
    tables: tuple[Table, ...]
    pages: tuple[PageBox, ...]
    words: tuple[WordBox, ...] = ()         # optional; enables the coordinate repair for headings
```

## C.2 Output

```python
@dataclass(frozen=True)
class Chunk:
    ranges: tuple[tuple[int, int], ...]     # ascending, non-overlapping; text = slices joined by "\n\n"
    role: str                               # body | bibliography | table | figure | formula | footnote | caption
    heading_path: tuple[str, ...]
    pages: tuple[int, ...]
    flags: tuple[str, ...] = ()             # e.g. "split_at_sentence", "merged_crumb", "ceiling_hit", "unanchored_heading_context", "table_statements", "atomic_part"
    text: str | None = None                 # override: retrieval text that REPLACES the range slice (tables' serialisation parts); None for ordinary chunks

@dataclass(frozen=True)
class CutReceipt:                           # plain facts for `cut-preview` and status; NOT an identity artefact
    cutter_id: str                          # e.g. "v4@1.0.0"
    outline_source: str                     # which heading source won (or "fallback" / "none")
    outline_confidence: float
    counts: dict[str, int]                  # units_in, chunks_out, splits, merges, ceiling_hits, crumbs_remaining,
                                            # crossings (= UN-flagged crossings of winning anchored headings in non-atomic chunks; MUST be 0),
                                            # crossings_degraded (= crossings kept in atomic/override chunks, flagged degraded:heading_crossing; allowed)
    notes: tuple[str, ...] = ()

@dataclass(frozen=True)
class CutResult:
    chunks: tuple[Chunk, ...]
    receipt: CutReceipt

def cut(inp: CutInput, config: CutConfig | None = None) -> CutResult: ...
CUTTER_ID: str   # "v4@<semver>"; bump on any change that moves a boundary

# Import path (settled 2026-08-21): EVERY name above — cut, CUTTER_ID, CutConfig, CutInput, Unit,
# HeadingCandidate, BibliographyEntry, CitationMarker, Table, PageBox, WordBox, CutResult, Chunk,
# CutReceipt — is importable from the package root `belegwerk_cutter`. Consumers import nothing else.
```

`CutConfig` holds the ruled constants with defaults: `max_tokens=1024` (tiktoken `cl100k_base`),
`min_chars=16` (crumb floor in code points),
sentence-split ladder on/off, heading-source preference order; `embedding_input` is NOT here
(it is a search-repo profile parameter).

*Interface addition:* `CutConfig` gains `domain: "research" | "legal"` (default `"research"`). The search
adapter sets it from the profile's `domain.variant` (Contract F §F.4). With `"research"` the cut
is byte-identical to today and `CUTTER_ID` keeps its value, so existing indexes stay valid. With
`"legal"` four rules change, nothing else: (a) the sentence ladder also knows legal abbreviations
(Rn., Az., Aufl., Ziff., Alt., Anm., i.V.m., gem., ff., a.F., n.F., Hs., Var.); (b) the outline
reads `A.` / `I.` / `1.` / `a)` / `aa)` / `(1)` as separate numbering levels, and numbering
restarts under a new parent instead of counting as going backwards; (c) body text interrupted
only by footnote units is joined across them (the footnotes stay their own units); (d) table
statements are grouped by row, each repeating the row's first cell (e.g. a case number). A legal
cut has its own identity: `CUTTER_ID` gains the suffix `+legal<n>`, so its search profile
directory never mixes with a research index.

## C.3 Invariants (tests, not statutes)

1. **Partition**: chunks are non-overlapping and ascending; every `body` unit's characters land in
   exactly one chunk; coverage of `units` is reported in the receipt.
2. **No crossing**: no chunk spans an anchored heading boundary of the winning outline (receipt
   `crossings == 0`).
3. **Ceiling**: no chunk exceeds `max_tokens`; over-long units are split at sentence ends (German-
   aware regex ladder, no new dependency), never mid-word. *Exception (2026-08-21):* a table's
   **locator** chunk (its flattened text region) may exceed the ceiling; it is then flagged
   `over_ceiling_locator` and never raises — its retrieval text lives in the override parts
   (§C.3.5), and the search repo decides whether to embed such a locator (it may, up to the
   provider cap).
4. **Crumb law**: no retrievable chunk below the floor unless it is the whole unit and cannot be
   merged without crossing; enumeration-marker residue never becomes its own chunk.
5. **Atomicity**: tables, figures, formulas are their own chunks; captions attach to them.
   *Amended 2026-08-21 (second amendment, replaces the first):* the `text` face holds only a
   flattened table (mostly bare numbers); the
   retrieval-grade form is `Table.serialisation` (one statement per cell, much longer).
   Therefore a table yields **(i)** one locator chunk over its text region (role
   `table`, as any unit) and **(ii)** one or more **override chunks**: `Chunk.text` set to the
   serialisation, split at statement line breaks into parts each ≤ `max_tokens`, flagged
   `table_statements` (+ `atomic_part` when split), sharing the region's `ranges`/`pages` and
   the caption. Override chunks are *additional*: they never claim text coverage (invariant 1
   exempts them) and the search repo indexes `Chunk.text` instead of the range slice. A heading
   candidate inside an atomic unit's range is not a boundary (`heading_inside_atomic` in the
   receipt). **This never raises** (raising here would be a cutter defect, not a contract choice). Only a single statement/line above the ceiling raises `ValueError`.
6. **Furniture**: `page_header`/`page_footer` units never enter a chunk.
7. **Bibliography**: entries with offsets become `bibliography` chunks, one per entry, never fused
   into body.
8. **Determinism and purity**: same `CutInput` + `CutConfig` ⇒ byte-identical `CutResult`; no I/O,
   no clock, no randomness, no global state.
10. **Never raise on content .** `ValueError` is
   reserved for *caller bugs*: overlapping or out-of-range units, malformed input types. Every
   situation that arises from real paper content degrades to a **flagged chunk or a counted
   drop**, never an exception. Specifically:
   - a non-atomic unit that contains the start of a winning anchored heading is **split at that
     heading start** (`split_at_heading`) — that is how invariant 2 is met, not by raising;
     **always** — a resulting piece below the crumb floor is handled by the crumb law (merged
     forward/backward or dropped), never used as a reason to leave the crossing in place; only
     atomic/override chunks may keep a crossing, flagged `degraded:heading_crossing`;
   - an enumeration-marker or other crumb that cannot be merged without crossing is **dropped**
     and counted (`dropped_marker` / `dropped_crumb`) — it never becomes a chunk and never raises;
   - a unit whose text is empty or whitespace after normalisation is dropped (`dropped_empty`);
   - an over-ceiling **bibliography** entry is split at line breaks into parts flagged
     `atomic_part` (like a table serialisation); a single over-ceiling line is kept as one chunk
     flagged `over_ceiling` and not raised;
   - anything else that would have raised is kept as a chunk flagged `degraded:<reason>` and
     counted in the receipt.
   The receipt's counts make every degradation visible in `cut-preview`.

9. **Performance** (measured, printed by the test): median ≤ 100 ms/paper, p95 ≤ 1 s on realistic
   fixtures; a per-paper hard timeout is the caller's (the search repo kills at 10 s and records a
   failed paper — the cutter itself must never hang: no super-linear loops over units).

## C.4 The adapter (lives in `belegwerk-search`, not here)

Builds `CutInput` from Contract A: `units` from docling `role` rows with offsets (label = the
`role` column, mapped: text→paragraph, list_item, section_header→title… as documented there);
`headings` from the three store sources plus `pdf_outline` read with **pypdf** from `source.pdf`;
`tables` from `table_serialisation`; `pages` from `page_frame`; `words` from `tokens`. The search
repo's `cut-preview` command prints a real paper's chunks (pages, heading path, role, length,
text) without writing anything — that is how the operator (the person who runs the installation) judges a cutter.

## C.5 Versioning and cost

`CUTTER_ID` is the version; a cutter change = a new search profile directory = one index
rebuild (hours for a large library, plus embedding spend if vectors must be bought, less with
`--reuse-from`). No identity digests or receipts beyond `CutReceipt`.
