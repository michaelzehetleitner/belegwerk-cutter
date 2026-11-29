"""The nine synthetic paper categories the tests cover.

The fixtures in this module are deliberately assembled from Contract C's public
input records.  They do not encode any storage, adapter, or sibling-repository
conventions.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from belegwerk_cutter.types import (
    BibliographyEntry,
    CitationMarker,
    CutInput,
    HeadingCandidate,
    PageBox,
    Table,
    Unit,
    WordBox,
)


@dataclass
class _PaperBuilder:
    """Build text and its Contract C offsets together."""

    doc_id: str
    _text: str = ""
    _units: list[Unit] = field(default_factory=list)

    def add(self, label: str, value: str, *, pages: tuple[int, ...] = (0,)) -> Unit:
        if self._text:
            self._text += "\n\n"
        start = len(self._text)
        self._text += value
        unit = Unit(start=start, end=len(self._text), label=label, pages=pages)
        self._units.append(unit)
        return unit

    def build(
        self,
        *,
        headings: tuple[HeadingCandidate, ...] = (),
        bibliography: tuple[BibliographyEntry, ...] = (),
        citations: tuple[CitationMarker, ...] = (),
        tables: tuple[Table, ...] = (),
        pages: tuple[PageBox, ...] | None = None,
        words: tuple[WordBox, ...] = (),
    ) -> CutInput:
        if pages is None:
            pages = (PageBox(page=0, media_box=(0.0, 0.0, 600.0, 800.0), rotate=0),)
        return CutInput(
            doc_id=self.doc_id,
            text=self._text,
            units=tuple(self._units),
            headings=headings,
            bibliography=bibliography,
            citations=citations,
            tables=tables,
            pages=pages,
            words=words,
        )


def _heading_candidates(
    units: tuple[Unit, ...], text: str
) -> tuple[HeadingCandidate, ...]:
    rows: list[HeadingCandidate] = []
    for source in ("tei", "docling", "pymupdf4llm"):
        for level, unit in enumerate(units, start=1):
            rows.append(
                HeadingCandidate(
                    source=source,
                    text=text[unit.start : unit.end],
                    level=min(level, 2),
                    start=unit.start,
                    end=unit.end,
                    page=0,
                    coords_raw=None,
                )
            )
    for level, unit in enumerate(units, start=1):
        rows.append(
            HeadingCandidate(
                source="pdf_outline",
                text=text[unit.start : unit.end],
                level=min(level, 2),
                start=None,
                end=None,
                page=0,
                coords_raw=None,
            )
        )
    return tuple(rows)


def plain_paper() -> CutInput:
    """A normal three-section paper with agreeing outline sources."""

    builder = _PaperBuilder("plain-paper")
    title_units: list[Unit] = []
    title_units.append(builder.add("title", "1 Introduction"))
    builder.add(
        "paragraph",
        "This paper introduces a deterministic method and states its motivation clearly.",
    )
    title_units.append(builder.add("title", "2 Method"))
    builder.add(
        "paragraph",
        "The method compares source units, preserves their offsets, and records every cut.",
    )
    title_units.append(builder.add("title", "3 Results"))
    builder.add(
        "paragraph",
        "The resulting chunks remain ordered, compact, reproducible, and easy to inspect.",
    )
    draft = builder.build()
    return builder.build(headings=_heading_candidates(tuple(title_units), draft.text))


def unanchored_headings_paper() -> CutInput:
    """A blind paper whose only supplied headings lack text positions."""

    builder = _PaperBuilder("unanchored-headings")
    titles: list[Unit] = []
    titles.append(builder.add("title", "1 Einleitung"))
    builder.add(
        "paragraph", "Der erste Absatz erklaert die Fragestellung des Beitrags."
    )
    titles.append(builder.add("title", "2 Vorgehen"))
    builder.add(
        "paragraph", "Der zweite Absatz beschreibt das regelgeleitete Vorgehen."
    )
    headings = tuple(
        HeadingCandidate(
            source="tei",
            text=builder._text[unit.start : unit.end],
            level=index,
            start=None,
            end=None,
            page=0,
            coords_raw=None,
        )
        for index, unit in enumerate(titles, start=1)
    )
    return builder.build(headings=headings)


def decimal_comma_coordinates_paper() -> CutInput:
    """Unanchored TEI headings repairable through nine-field coordinates."""

    builder = _PaperBuilder("decimal-comma-coordinates")
    titles: list[Unit] = []
    titles.append(builder.add("title", "1 Einleitung"))
    builder.add(
        "paragraph", "Ein kurzer Text auf der ersten Seite erklaert den Ausgangspunkt."
    )
    titles.append(builder.add("title", "2 Methode"))
    builder.add(
        "paragraph",
        "Ein weiterer Absatz beschreibt Material und Methode nachvollziehbar.",
    )
    titles.append(builder.add("title", "3 Ergebnis"))
    builder.add(
        "paragraph", "Der letzte Absatz fasst die wichtigsten Ergebnisse zusammen."
    )

    ys = (50.50, 250.50, 450.50)
    coords = (
        "1,24,40,50,50,270,27,17,92",
        "1,24,40,250,50,270,27,17,92",
        "1,24,40,450,50,270,27,17,92",
    )
    headings = tuple(
        HeadingCandidate(
            source="tei",
            text=builder._text[unit.start : unit.end],
            level=index,
            start=None,
            end=None,
            page=0,
            coords_raw=raw,
        )
        for index, (unit, raw) in enumerate(zip(titles, coords, strict=True), start=1)
    )
    words = tuple(
        WordBox(
            page=0,
            x0=30.0,
            y0=y,
            x1=115.0,
            y1=y + 10.0,
            text_offset=unit.start,
            text_length=unit.end - unit.start,
        )
        for unit, y in zip(titles, ys, strict=True)
    )
    return builder.build(headings=headings, words=words)


def giant_grobid_paragraph_paper() -> CutInput:
    """One implausibly large unit containing plentiful German sentence ends."""

    sentence = "Dieser wissenschaftliche Beispielsatz enthaelt mehrere Woerter und endet eindeutig."
    giant = " ".join(f"{sentence} Abschnitt {index}." for index in range(180))
    builder = _PaperBuilder("giant-grobid-paragraph")
    builder.add("paragraph", giant, pages=(0, 1, 2))
    return builder.build(
        pages=(
            PageBox(page=0, media_box=(0.0, 0.0, 600.0, 800.0), rotate=0),
            PageBox(page=1, media_box=(0.0, 0.0, 600.0, 800.0), rotate=0),
            PageBox(page=2, media_box=(0.0, 0.0, 600.0, 800.0), rotate=0),
        )
    )


def enumeration_marker_residue_paper() -> CutInput:
    """List markers left beside bibliography ranges, the measured crumb pathology."""

    builder = _PaperBuilder("enumeration-marker-residue")
    builder.add(
        "paragraph",
        "Appendix survey items follow and must not leave retrievable numeric crumbs.",
    )
    entries: list[BibliographyEntry] = []
    for index, statement in (
        (2, "Our leaders know what is best for us."),
        (3, "People should examine claims from authority critically."),
        (4, "Traditions can be discussed without suppressing evidence."),
    ):
        unit = builder.add("list_item", f"{index}. {statement}")
        entries.append(
            BibliographyEntry(
                entry_id=f"b{index}",
                start=unit.start + len(f"{index}. "),
                end=unit.end,
            )
        )
    return builder.build(bibliography=tuple(entries))


def tables_with_captions_paper() -> CutInput:
    """A table, picture, and formula, each immediately preceded by its caption."""

    builder = _PaperBuilder("tables-with-captions")
    builder.add("paragraph", "The following objects are evidence-bearing atomic units.")
    table_caption = builder.add("caption", "Table 1. Scores by condition")
    table_unit = builder.add("table", "Condition | Score\nControl | 7\nTreatment | 9")
    builder.add("caption", "Figure 1. Processing flow")
    builder.add("picture", "[source -> cutter -> chunks]")
    builder.add("caption", "Formula 1. Energy relation")
    builder.add("formula", "E = mc²")
    table = Table(
        start=table_unit.start,
        end=table_unit.end,
        serialisation=builder._text[table_unit.start : table_unit.end],
        caption=builder._text[table_caption.start : table_caption.end],
        page=0,
    )
    return builder.build(tables=(table,))


def table_serialisation_three_ceiling_paper() -> CutInput:
    """A small locator whose four statements total about three token ceilings."""

    builder = _PaperBuilder("table-serialisation-three-ceiling")
    builder.add("paragraph", "A compact table locator follows.")
    caption = builder.add("caption", "Table 2. Long statement serialisation")
    table_unit = builder.add("table", "A | B\n1 | 2")
    payload = ("value " * 768).rstrip()
    statements = tuple(f"statement {index}: {payload}" for index in range(4))
    table = Table(
        start=table_unit.start,
        end=table_unit.end,
        serialisation="\n".join(statements),
        caption=builder._text[caption.start : caption.end],
        page=0,
    )
    return builder.build(tables=(table,))


def table_with_internal_heading_paper() -> CutInput:
    """A winning heading candidate falls strictly inside a table range."""

    builder = _PaperBuilder("table-with-internal-heading")
    first = builder.add("title", "1 Introduction")
    builder.add("paragraph", "The paper introduces the tabular evidence.")
    caption = builder.add("caption", "Table 3. Internal heading noise")
    table_unit = builder.add(
        "table",
        "Measure words before 2 Phantom Table Heading and observed words after",
    )
    final = builder.add("title", "3 Discussion")
    builder.add("paragraph", "The discussion follows the complete table.")
    hidden_text = "2 Phantom Table Heading"
    hidden_start = builder._text.index(hidden_text, table_unit.start, table_unit.end)
    heading_ranges = (
        (first.start, first.end, "1 Introduction"),
        (hidden_start, hidden_start + len(hidden_text), hidden_text),
        (final.start, final.end, "3 Discussion"),
    )
    headings = tuple(
        HeadingCandidate(
            source="tei",
            text=text,
            level=1,
            start=start,
            end=end,
            page=0,
            coords_raw=None,
        )
        for start, end, text in heading_ranges
    )
    table = Table(
        start=table_unit.start,
        end=table_unit.end,
        serialisation="Measure | Value\nObserved | 7",
        caption=builder._text[caption.start : caption.end],
        page=0,
    )
    return builder.build(headings=headings, tables=(table,))


def heading_inside_non_atomic_paper() -> CutInput:
    """A paragraph itself contains a winning anchored heading start."""

    builder = _PaperBuilder("heading-inside-non-atomic")
    first = builder.add("title", "1 Introduction")
    paragraph = builder.add(
        "paragraph",
        "Substantial introductory words precede 2 Embedded Method and substantial method words follow it.",
    )
    final = builder.add("title", "3 Results")
    builder.add("paragraph", "The final section reports a stable synthetic result.")
    embedded_text = "2 Embedded Method"
    embedded_start = builder._text.index(embedded_text, paragraph.start, paragraph.end)
    heading_ranges = (
        (first.start, first.end, "1 Introduction"),
        (embedded_start, embedded_start + len(embedded_text), embedded_text),
        (final.start, final.end, "3 Results"),
    )
    headings = tuple(
        HeadingCandidate(
            source="tei",
            text=text,
            level=1,
            start=start,
            end=end,
            page=0,
            coords_raw=None,
        )
        for start, end, text in heading_ranges
    )
    return builder.build(headings=headings)


def degraded_crossing_accounting_paper() -> CutInput:
    """A headed paper used to classify atomic and override crossings."""

    return plain_paper()


def over_ceiling_table_locator_paper() -> CutInput:
    """A flattened table locator exceeds the ceiling but its statements do not."""

    builder = _PaperBuilder("over-ceiling-table-locator")
    builder.add("paragraph", "A deliberately large flattened table follows.")
    caption = builder.add("caption", "Table 4. Oversized flattened locator")
    table_unit = builder.add("table", ("value " * 1_200).rstrip())
    table = Table(
        start=table_unit.start,
        end=table_unit.end,
        serialisation="Column | Value\nObserved | 7",
        caption=builder._text[caption.start : caption.end],
        page=0,
    )
    return builder.build(tables=(table,))


def orphan_enumeration_marker_paper() -> CutInput:
    """An isolated list marker has no lawful absorption target."""

    builder = _PaperBuilder("orphan-enumeration-marker")
    builder.add("list_item", "2.")
    return builder.build()


def orphan_crumb_paper() -> CutInput:
    """A short non-marker unit has no lawful absorption target."""

    builder = _PaperBuilder("orphan-crumb")
    builder.add("paragraph", "tiny")
    return builder.build()


def empty_unit_paper() -> CutInput:
    """A valid unit range contains whitespace only."""

    builder = _PaperBuilder("empty-unit")
    builder.add("paragraph", " \n\t ")
    return builder.build()


def over_ceiling_bibliography_paper() -> CutInput:
    """A long bibliography entry includes one individually oversized line."""

    builder = _PaperBuilder("over-ceiling-bibliography")
    line_one = ("reference " * 640).rstrip()
    long_line = ("oversized " * 1_100).rstrip()
    line_three = ("citation " * 640).rstrip()
    entry_unit = builder.add("list_item", f"{line_one}\n{long_line}\n{line_three}")
    entry = BibliographyEntry(
        entry_id="long-entry",
        start=entry_unit.start,
        end=entry_unit.end,
    )
    return builder.build(bibliography=(entry,))


def single_word_over_ceiling_paper() -> CutInput:
    """An oversized unbroken word exercises the generic degradation path."""

    builder = _PaperBuilder("single-word-over-ceiling")
    builder.add("paragraph", "abcdefghij" * 2_000)
    return builder.build()


def ordinary_table_paper() -> CutInput:
    """An ordinary table whose serialisation fits in one override chunk."""

    builder = _PaperBuilder("ordinary-table")
    builder.add("paragraph", "One ordinary table follows.")
    caption = builder.add("caption", "Table 4. Ordinary values")
    table_unit = builder.add("table", "Kind | Value\nAlpha | 1\nBeta | 2")
    table = Table(
        start=table_unit.start,
        end=table_unit.end,
        serialisation="Kind | Value\nAlpha | 1\nBeta | 2",
        caption=builder._text[caption.start : caption.end],
        page=0,
    )
    return builder.build(tables=(table,))


def furniture_paper() -> CutInput:
    """Repeated page furniture surrounding ordinary body paragraphs."""

    builder = _PaperBuilder("furniture")
    builder.add("page_header", "Journal of Synthetic Examples - page 1")
    builder.add("paragraph", "The body on page one contains useful scholarly prose.")
    builder.add("page_footer", "Downloaded by Example University")
    builder.add("page_header", "Journal of Synthetic Examples - page 2", pages=(1,))
    builder.add(
        "paragraph",
        "The body on page two continues the argument without repeating furniture.",
        pages=(1,),
    )
    builder.add("page_footer", "Downloaded by Example University", pages=(1,))
    return builder.build(
        pages=(
            PageBox(page=0, media_box=(0.0, 0.0, 600.0, 800.0), rotate=0),
            PageBox(page=1, media_box=(0.0, 0.0, 600.0, 800.0), rotate=0),
        )
    )


def no_headings_paper() -> CutInput:
    """A paper with body units but no outline signal at all."""

    builder = _PaperBuilder("no-headings")
    builder.add("paragraph", "The opening paragraph has no heading signal before it.")
    builder.add("paragraph", "The middle paragraph remains a caller-supplied unit.")
    builder.add("paragraph", "The closing paragraph completes the synthetic paper.")
    return builder.build()


def empty_text_paper() -> CutInput:
    """The valid empty-input edge case."""

    return CutInput(
        doc_id="empty-text",
        text="",
        units=(),
        headings=(),
        bibliography=(),
        citations=(),
        tables=(),
        pages=(),
        words=(),
    )


def abbreviation_ladder_paper() -> CutInput:
    """A supplementary bilingual period-as-non-terminator stress paper."""

    paragraph = " ".join(
        (
            "Die Beispiele nennen z. B. Weitere belegte Gruende, bevor der Satz endet.",
            "Smith et al. Reported comparable English observations in the same study.",
            "Das 3. Kapitel Behandelt anschliessend die Auswertung der Ergebnisse.",
            "Die Gliederung 2.1. Bezeichnet dabei einen Unterabschnitt und keinen Satzwechsel.",
            "Danach endet ein eindeutig abgrenzbarer Satz.",
        )
        * 24
    )
    builder = _PaperBuilder("abbreviation-ladder")
    builder.add("paragraph", paragraph)
    return builder.build()


def wiley_pipe_headings_paper() -> CutInput:
    """Docling headings use Wiley's numbered pipe separator and Unicode space."""

    builder = _PaperBuilder("wiley-pipe-headings")
    titles = (
        builder.add("title", "1\u2003|\u2003INTRODUCTION"),
        builder.add("title", "2.2 | The textbook definition"),
        builder.add("title", "3 R E S U L T S"),
    )
    headings = tuple(
        HeadingCandidate(
            source="docling",
            text=builder._text[unit.start : unit.end],
            level=None,
            start=unit.start,
            end=unit.end,
            page=0,
            coords_raw=None,
        )
        for unit in titles
    )
    return builder.build(headings=headings)


def schulte_front_page_paper() -> CutInput:
    """A headed front page with short author and correspondence units."""

    builder = _PaperBuilder("schulte-front-page")
    titles: list[Unit] = []
    titles.append(builder.add("title", "Digital Wellbeing in Families"))
    builder.add("other", "Alice Schulte and Martin Weber")
    builder.add("other", "Correspondence: alice@example.org")
    builder.add(
        "paragraph",
        "This study examines how families negotiate digital wellbeing across daily routines, shared expectations, and changing social conditions.",
    )
    titles.append(builder.add("title", "1 Introduction"))
    builder.add(
        "paragraph",
        "The introduction presents the research context and motivates the comparison used throughout the synthetic paper.",
    )
    titles.append(builder.add("title", "2 Method"))
    builder.add(
        "paragraph",
        "The method describes participant selection, observations, and deterministic analysis in enough detail for inspection.",
    )
    draft = builder.build()
    return builder.build(headings=_heading_candidates(tuple(titles), draft.text))


REQUIRED_INPUT_FACTORIES: tuple[Callable[[], CutInput], ...] = (
    plain_paper,
    unanchored_headings_paper,
    decimal_comma_coordinates_paper,
    giant_grobid_paragraph_paper,
    enumeration_marker_residue_paper,
    tables_with_captions_paper,
    furniture_paper,
    no_headings_paper,
    empty_text_paper,
)

ALL_INPUT_FACTORIES: tuple[Callable[[], CutInput], ...] = (
    *REQUIRED_INPUT_FACTORIES,
    abbreviation_ladder_paper,
    table_serialisation_three_ceiling_paper,
    table_with_internal_heading_paper,
    heading_inside_non_atomic_paper,
    degraded_crossing_accounting_paper,
    over_ceiling_table_locator_paper,
    orphan_enumeration_marker_paper,
    orphan_crumb_paper,
    empty_unit_paper,
    over_ceiling_bibliography_paper,
    single_word_over_ceiling_paper,
    ordinary_table_paper,
    wiley_pipe_headings_paper,
    schulte_front_page_paper,
)

ALL_INPUT_IDS = tuple(
    factory.__name__.removesuffix("_paper") for factory in ALL_INPUT_FACTORIES
)


# Legal domain (Contract C amendment 2026-10-11). Invented texts, no real documents.


def _docling_headings(text: str, units: list[Unit]) -> tuple[HeadingCandidate, ...]:
    return tuple(
        HeadingCandidate(
            "docling", text[unit.start : unit.end], None, unit.start, unit.end, 0, None
        )
        for unit in units
    )


def legal_decision_paper() -> CutInput:
    """A decision with Tenor/Gründe, Roman and Arabic parts, and Rn paragraphs."""

    builder = _PaperBuilder("legal-decision")
    titles = [builder.add("title", "Tenor")]
    builder.add(
        "paragraph",
        "Die Revision der Beklagten gegen das Urteil des Landgerichts wird zurückgewiesen.",
    )
    titles.append(builder.add("title", "Gründe"))
    titles.append(builder.add("title", "I. Sachverhalt"))
    citation = "(vgl. Senat, Urteil vom 3. März 2020 – IV ZR 7/19, Rn. 12; Muster, Kommentar, 4. Aufl., Ziff. 3 Anm. 2)"
    for number in range(1, 4):
        builder.add(
            "paragraph",
            f"{number} Die Klägerin verlangt Ersatz gem. § 280 Abs. 1 i. V. m. § 241 Abs. 2 BGB {citation}. "
            "Maßgeblich ist § 5 Abs. 2 Hs. 2 a. F., nicht § 5 n. F., in der 1. Alt. bzw. 2. Var. Der Sachverhalt ist unstreitig.",
        )
    for title in ("II. Rechtliche Würdigung", "1. Zulässigkeit", "2. Begründetheit"):
        titles.append(builder.add("title", title))
        builder.add(
            "paragraph",
            "4 Die Klage ist nach §§ 253 ff. ZPO zulässig und im Übrigen begründet.",
        )
    return builder.build(headings=_docling_headings(builder._text, titles))


def legal_guideline_footnotes_paper() -> CutInput:
    """A guideline sentence broken by its footnotes at a page end."""

    builder = _PaperBuilder("legal-guideline-footnotes")
    titles = [builder.add("title", "1. Prüfung des Antrags")]
    builder.add(
        "paragraph",
        "Die Behörde prüft jeden Antrag vollständig nach den Vorgaben dieser Richtlinie und berücksichtigt dabei",
    )
    builder.add("footnote", "1 Vgl. Rundschreiben vom 3. Mai 2021, Ziff. 4.")
    builder.add("footnote", "2 Ebenso Anm. 7 zur Vorgängerfassung dieser Richtlinie.")
    builder.add(
        "paragraph",
        "die Stellungnahmen der beteiligten Stellen. Sie entscheidet innerhalb eines Monats.",
        pages=(1,),
    )
    titles.append(builder.add("title", "2. Entscheidung", pages=(1,)))
    builder.add(
        "paragraph",
        "Die Entscheidung ergeht schriftlich und wird begründet.",
        pages=(1,),
    )
    titles.append(builder.add("title", "3. Bekanntgabe", pages=(1,)))
    builder.add(
        "paragraph",
        "Die Bekanntgabe richtet sich nach dem Verwaltungsverfahrensgesetz.",
        pages=(1,),
    )
    return builder.build(
        headings=_docling_headings(builder._text, titles),
        pages=tuple(PageBox(page, (0.0, 0.0, 600.0, 800.0), 0) for page in (0, 1)),
    )


LEGAL_OUTLINE_TITLES = (
    "A. Allgemeiner Teil",
    "I. Anwendungsbereich",
    "1. Sachlicher Anwendungsbereich",
    "a) Grundsatz",
    "aa) Regelfall",
    "bb) Ausnahme",
    "b) Abgrenzung",
    "2. Persönlicher Anwendungsbereich",
    "II. Verfahren",
    "1. Antrag",
    "(1) Form",
    "(2) Frist",
    "B. Besonderer Teil",
    "I. Zuständigkeit",
)


def legal_nested_numbering_paper() -> CutInput:
    """Nested A./I./1./a)/aa)/(1) numbering that restarts under each parent."""

    builder = _PaperBuilder("legal-nested-numbering")
    titles = []
    for title in LEGAL_OUTLINE_TITLES:
        titles.append(builder.add("title", title))
        builder.add(
            "paragraph",
            f"Der Abschnitt {title} regelt eine erfundene Einzelfrage abschließend.",
        )
    return builder.build(headings=_docling_headings(builder._text, titles))


LEGAL_CASE_ROWS = (
    ("Aktenzeichen", "Kernaussage"),
    (
        "VI ZR 101/20",
        "Der Betreiber einer Plattform haftet erst nach einem konkreten Hinweis auf die Rechtsverletzung.",
    ),
    (
        "I ZR 55/21",
        "Eine Einwilligung muss für den konkreten Fall und in Kenntnis der Sachlage erteilt werden.",
    ),
    (
        "III ZR 9/22",
        "Die Behörde darf den Antrag nicht allein wegen eines behebbaren Formmangels ablehnen.",
    ),
)


def legal_case_table_paper() -> CutInput:
    """A two-column case-law overview table serialised cell by cell."""

    builder = _PaperBuilder("legal-case-table")
    builder.add(
        "paragraph",
        "Die folgende Übersicht fasst die erfundene Rechtsprechung zusammen.",
    )
    caption = builder.add("caption", "Tabelle 1. Übersicht der Rechtsprechung")
    table_unit = builder.add(
        "table", "\n".join(" | ".join(row) for row in LEGAL_CASE_ROWS)
    )
    lines = ["Table 1. Caption: Tabelle 1. Übersicht der Rechtsprechung"]
    for row, cells in enumerate(LEGAL_CASE_ROWS, start=1):
        lines.extend(
            f"Table 1. Row {row}, column {column}: {cell}"
            for column, cell in enumerate(cells, start=1)
        )
    table = Table(
        table_unit.start,
        table_unit.end,
        "\n".join(lines),
        builder._text[caption.start : caption.end],
        0,
    )
    return builder.build(tables=(table,))


LEGAL_INPUT_FACTORIES: tuple[Callable[[], CutInput], ...] = (
    legal_decision_paper,
    legal_guideline_footnotes_paper,
    legal_nested_numbering_paper,
    legal_case_table_paper,
)
