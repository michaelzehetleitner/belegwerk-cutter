"""Behavioural tests for all ten Contract C invariants."""

from __future__ import annotations

import json
import re
import statistics
import time
from dataclasses import asdict, replace

import pytest

from belegwerk_cutter import Chunk, CutConfig, cut
from belegwerk_cutter import law as cutter_law
from belegwerk_cutter.outline import fuse_outline
from belegwerk_cutter.tokens import count_tokens

from .contract_assertions import assert_contract_invariants, chunk_text
from .fixtures import (
    ALL_INPUT_FACTORIES,
    ALL_INPUT_IDS,
    REQUIRED_INPUT_FACTORIES,
    abbreviation_ladder_paper,
    degraded_crossing_accounting_paper,
    empty_text_paper,
    empty_unit_paper,
    enumeration_marker_residue_paper,
    furniture_paper,
    giant_grobid_paragraph_paper,
    heading_inside_non_atomic_paper,
    ordinary_table_paper,
    orphan_crumb_paper,
    orphan_enumeration_marker_paper,
    over_ceiling_bibliography_paper,
    over_ceiling_table_locator_paper,
    plain_paper,
    schulte_front_page_paper,
    single_word_over_ceiling_paper,
    table_serialisation_three_ceiling_paper,
    table_with_internal_heading_paper,
    tables_with_captions_paper,
)


@pytest.mark.parametrize(
    "factory",
    REQUIRED_INPUT_FACTORIES,
    ids=ALL_INPUT_IDS[: len(REQUIRED_INPUT_FACTORIES)],
)
def test_c3_invariants_hold_on_all_nine_synthetic_papers(factory) -> None:
    inp = factory()
    assert_contract_invariants(inp, cut(inp))


def test_supplementary_abbreviation_fixture_obeys_the_ceiling_law() -> None:
    inp = abbreviation_ladder_paper()
    config = CutConfig(max_tokens=128)
    result = cut(inp, config)
    assert len(result.chunks) > 1
    assert_contract_invariants(inp, result, config)


def test_c3_1_partition_and_receipt_coverage() -> None:
    inp = plain_paper()
    result = cut(inp)
    assert_contract_invariants(inp, result)
    assert result.receipt.counts["units_in"] == len(inp.units)
    assert result.receipt.counts["chunks_out"] == len(result.chunks)


def test_c3_2_chunks_do_not_cross_winning_anchored_headings() -> None:
    inp = plain_paper()
    result = cut(inp)
    boundaries = {heading.start for heading in fuse_outline(inp).headings}
    assert boundaries
    for chunk in result.chunks:
        assert all(
            not (chunk.ranges[0][0] < boundary < chunk.ranges[-1][1])
            for boundary in boundaries
        )
    assert result.receipt.counts["crossings"] == 0


def test_c3_3_giant_unit_splits_at_sentence_ends_below_ceiling() -> None:
    inp = giant_grobid_paragraph_paper()
    result = cut(inp)
    assert len(result.chunks) >= 2
    assert result.receipt.counts["ceiling_hits"] >= 1
    assert result.receipt.counts["splits"] >= 1
    assert any("split_at_sentence" in chunk.flags for chunk in result.chunks)
    for left, right in zip(result.chunks, result.chunks[1:], strict=False):
        left_end = left.ranges[-1][1]
        right_start = right.ranges[0][0]
        assert left_end == right_start or inp.text[left_end:right_start].isspace()
        assert left_end == 0 or not (
            inp.text[left_end - 1].isalnum()
            and left_end < len(inp.text)
            and inp.text[left_end].isalnum()
        )


def test_c3_4_enumeration_residue_never_becomes_a_chunk() -> None:
    inp = enumeration_marker_residue_paper()
    result = cut(inp)
    marker_only = re.compile(r"^[\s\d.,;:()\[\]\u00a7–—-]+$")
    assert not any(
        marker_only.fullmatch(chunk_text(inp, chunk)) for chunk in result.chunks
    )
    assert result.receipt.counts["crumbs_remaining"] == 0


def test_front_matter_heading_lines_are_paths_and_short_units_merge_forward() -> None:
    inp = schulte_front_page_paper()
    outline = fuse_outline(inp)
    result = cut(inp)
    locator_chunks = tuple(chunk for chunk in result.chunks if chunk.text is None)
    heading_ranges = {(heading.start, heading.end) for heading in outline.headings}

    assert heading_ranges == {
        (unit.start, unit.end) for unit in inp.units if unit.label == "title"
    }
    assert all(
        not any(
            start < heading_end and heading_start < end for start, end in chunk.ranges
        )
        for heading_start, heading_end in heading_ranges
        for chunk in locator_chunks
    )
    assert all(
        any(heading.text in chunk.heading_path for chunk in locator_chunks)
        for heading in outline.headings
    )

    author, correspondence, abstract = inp.units[1:4]
    front_chunk = next(
        chunk
        for chunk in locator_chunks
        if any(
            start <= abstract.start and abstract.end <= end
            for start, end in chunk.ranges
        )
    )
    assert "merged_short" in front_chunk.flags
    assert front_chunk.heading_path == ("Digital Wellbeing in Families",)
    assert any(
        start <= author.start and author.end <= end for start, end in front_chunk.ranges
    )
    assert any(
        start <= correspondence.start and correspondence.end <= end
        for start, end in front_chunk.ranges
    )
    assert result.receipt.counts["heading_lines_excluded"] == 3
    assert result.receipt.counts["merges"] >= 2
    assert_contract_invariants(inp, result)


def test_c3_5_atomic_objects_keep_their_captions() -> None:
    inp = tables_with_captions_paper()
    result = cut(inp)
    expected = (
        ("table", "Table 1."),
        ("figure", "Figure 1."),
        ("formula", "Formula 1."),
    )
    for role, caption_prefix in expected:
        chunks = [
            chunk
            for chunk in result.chunks
            if chunk.role == role and chunk.text is None
        ]
        assert len(chunks) == 1
        text = chunk_text(inp, chunks[0])
        assert caption_prefix in text
    assert not any(chunk.role == "caption" for chunk in result.chunks)


def test_c3_5_ordinary_table_adds_one_statement_override() -> None:
    inp = ordinary_table_paper()
    result = cut(inp)
    locators = [
        chunk for chunk in result.chunks if chunk.role == "table" and chunk.text is None
    ]
    overrides = [chunk for chunk in result.chunks if chunk.text is not None]
    assert len(locators) == 1
    assert len(overrides) == 1
    assert overrides[0].text == inp.tables[0].serialisation
    assert "table_statements" in overrides[0].flags
    assert "atomic_part" not in overrides[0].flags
    assert overrides[0].ranges == locators[0].ranges
    assert overrides[0].pages == locators[0].pages
    assert "Table 4." in chunk_text(inp, locators[0])
    assert_contract_invariants(inp, result)


def test_c3_5_large_table_serialisation_splits_only_at_lines() -> None:
    inp = table_serialisation_three_ceiling_paper()
    assert count_tokens(inp.tables[0].serialisation) >= 3 * CutConfig().max_tokens
    result = cut(inp)
    locator = next(
        chunk for chunk in result.chunks if chunk.role == "table" and chunk.text is None
    )
    overrides = [chunk for chunk in result.chunks if chunk.text is not None]
    assert len(overrides) >= 3
    assert (
        "".join(chunk.text or "" for chunk in overrides) == inp.tables[0].serialisation
    )
    assert all("table_statements" in chunk.flags for chunk in overrides)
    assert all("atomic_part" in chunk.flags for chunk in overrides)
    assert all(chunk.ranges == locator.ranges for chunk in overrides)
    assert all(chunk.pages == locator.pages for chunk in overrides)
    assert result.receipt.counts["ceiling_hits"] >= 1
    assert result.receipt.counts["splits"] >= len(overrides) - 1
    assert_contract_invariants(inp, result)


def test_c3_10_over_ceiling_table_statement_degrades_without_raising() -> None:
    inp = table_serialisation_three_ceiling_paper()
    one_line = inp.tables[0].serialisation.replace("\n", " ")
    table = replace(inp.tables[0], serialisation=one_line)
    result = cut(replace(inp, tables=(table,)))
    override = next(chunk for chunk in result.chunks if chunk.text is not None)
    assert "over_ceiling" in override.flags
    assert "degraded:table_statement_over_ceiling" in override.flags
    assert result.receipt.counts["degraded:table_statement_over_ceiling"] == 1


def test_c3_5_exact_ceiling_statement_with_line_break_does_not_raise() -> None:
    inp = ordinary_table_paper()
    line = ("value " * CutConfig().max_tokens).rstrip()
    assert count_tokens(line) == CutConfig().max_tokens
    table = replace(inp.tables[0], serialisation=f"{line}\nend")
    result = cut(replace(inp, tables=(table,)))
    overrides = [chunk for chunk in result.chunks if chunk.text is not None]
    assert "".join(chunk.text or "" for chunk in overrides) == table.serialisation
    assert all(
        count_tokens(chunk.text or "") <= CutConfig().max_tokens for chunk in overrides
    )


def test_c3_5_heading_inside_atomic_is_suppressed_and_counted() -> None:
    inp = table_with_internal_heading_paper()
    raw_outline = fuse_outline(inp)
    table = inp.tables[0]
    assert table.start is not None and table.end is not None
    assert any(
        table.start < heading.start < table.end for heading in raw_outline.headings
    )
    hidden = next(
        heading
        for heading in inp.headings
        if table.start < (heading.start or 0) < table.end
    )
    assert inp.text[table.start : hidden.start].strip()
    assert inp.text[hidden.end : table.end].strip()

    result = cut(inp)
    assert result.receipt.counts["heading_inside_atomic"] == 1
    assert result.receipt.counts["crossings"] == 0
    assert_contract_invariants(inp, result)


def test_c3_10_non_atomic_unit_splits_at_heading_and_is_flagged() -> None:
    inp = heading_inside_non_atomic_paper()
    boundary = next(
        heading.start
        for heading in fuse_outline(inp).headings
        if heading.text == "2 Embedded Method"
    )
    result = cut(inp)
    touching = [
        chunk
        for chunk in result.chunks
        if any(start == boundary or end == boundary for start, end in chunk.ranges)
    ]
    assert len(touching) == 2
    assert all("split_at_heading" in chunk.flags for chunk in touching)
    assert result.receipt.counts["split_at_heading"] == 1
    assert result.receipt.counts["crossings"] == 0
    assert result.receipt.counts["crossings_degraded"] == 0
    assert_contract_invariants(inp, result)


def test_c3_10_atomic_and_override_crossings_are_counted_as_degraded() -> None:
    inp = degraded_crossing_accounting_paper()
    outline = fuse_outline(inp)
    crossing_range = ((0, len(inp.text)),)
    chunks = (
        Chunk(crossing_range, "table", (), (0,)),
        Chunk(crossing_range, "table", (), (0,), text="serialised statements"),
    )
    classified, crossings, crossings_degraded = cutter_law._classify_crossings(
        chunks, outline
    )
    assert crossings == 0
    assert crossings_degraded == 2
    assert all("degraded:heading_crossing" in chunk.flags for chunk in classified)


def test_c3_10_orphan_enumeration_marker_is_dropped_and_counted() -> None:
    inp = orphan_enumeration_marker_paper()
    result = cut(inp)
    assert result.chunks == ()
    assert result.receipt.counts["dropped_marker"] == 1
    assert result.receipt.counts["crumbs_remaining"] == 0
    assert_contract_invariants(inp, result)


def test_c3_10_other_orphan_crumb_is_dropped_and_counted() -> None:
    inp = orphan_crumb_paper()
    result = cut(inp)
    assert result.chunks == ()
    assert result.receipt.counts["dropped_crumb"] == 1
    assert_contract_invariants(inp, result)


def test_c3_10_whitespace_unit_is_dropped_and_counted() -> None:
    inp = empty_unit_paper()
    result = cut(inp)
    assert result.chunks == ()
    assert result.receipt.counts["dropped_empty"] == 1
    assert_contract_invariants(inp, result)


def test_c3_10_bibliography_splits_at_lines_and_keeps_over_ceiling_line() -> None:
    inp = over_ceiling_bibliography_paper()
    result = cut(inp)
    chunks = [chunk for chunk in result.chunks if chunk.role == "bibliography"]
    assert len(chunks) == 3
    assert all("atomic_part" in chunk.flags for chunk in chunks)
    oversized = [chunk for chunk in chunks if "over_ceiling" in chunk.flags]
    assert len(oversized) == 1
    assert result.receipt.counts["over_ceiling"] == 1
    assert count_tokens(chunk_text(inp, oversized[0])) > CutConfig().max_tokens
    assert "".join(chunk_text(inp, chunk) for chunk in chunks) == inp.text
    assert_contract_invariants(inp, result)


def test_c3_10_remaining_content_failure_becomes_counted_degradation() -> None:
    inp = single_word_over_ceiling_paper()
    result = cut(inp)
    assert len(result.chunks) == 1
    chunk = result.chunks[0]
    assert "over_ceiling" in chunk.flags
    assert "degraded:single_word_over_ceiling" in chunk.flags
    assert result.receipt.counts["degraded:single_word_over_ceiling"] == 1
    assert result.receipt.counts["degraded_total"] == 1
    assert_contract_invariants(inp, result)


def test_c3_10_value_error_is_reserved_for_caller_bugs() -> None:
    inp = plain_paper()
    first, second, *remaining = inp.units
    overlapping = replace(second, start=first.end - 1)
    with pytest.raises(ValueError, match="ascending and non-overlapping"):
        cut(replace(inp, units=(first, overlapping, *remaining)))
    with pytest.raises(ValueError, match="inp must be a CutInput"):
        cut("not-a-cut-input")  # type: ignore[arg-type]


def test_c3_3_over_ceiling_table_locator_is_flagged_and_never_raises() -> None:
    inp = over_ceiling_table_locator_paper()
    result = cut(inp)
    locator = next(
        chunk for chunk in result.chunks if chunk.role == "table" and chunk.text is None
    )
    overrides = [chunk for chunk in result.chunks if chunk.text is not None]
    assert count_tokens(chunk_text(inp, locator)) > CutConfig().max_tokens
    assert "over_ceiling_locator" in locator.flags
    assert all("over_ceiling_locator" not in chunk.flags for chunk in overrides)
    assert all(
        count_tokens(chunk.text or "") <= CutConfig().max_tokens for chunk in overrides
    )
    assert result.receipt.counts["ceiling_hits"] >= 1
    assert_contract_invariants(inp, result)


def test_c3_6_furniture_is_excluded() -> None:
    inp = furniture_paper()
    result = cut(inp)
    output = "\n".join(chunk_text(inp, chunk) for chunk in result.chunks)
    assert "Journal of Synthetic Examples" not in output
    assert "Downloaded by Example University" not in output


def test_c3_7_bibliography_entries_are_one_per_chunk() -> None:
    inp = enumeration_marker_residue_paper()
    result = cut(inp)
    bibliography = [chunk for chunk in result.chunks if chunk.role == "bibliography"]
    assert len(bibliography) == len(inp.bibliography)
    for entry in inp.bibliography:
        assert entry.start is not None and entry.end is not None
        assert (
            sum(
                any(
                    start <= entry.start and entry.end <= end
                    for start, end in chunk.ranges
                )
                for chunk in bibliography
            )
            == 1
        )


@pytest.mark.parametrize("factory", ALL_INPUT_FACTORIES, ids=ALL_INPUT_IDS)
def test_c3_8_two_runs_are_byte_identical(factory) -> None:
    inp = factory()
    first = json.dumps(asdict(cut(inp)), sort_keys=True, separators=(",", ":"))
    second = json.dumps(asdict(cut(inp)), sort_keys=True, separators=(",", ":"))
    assert first.encode("utf-8") == second.encode("utf-8")


def test_c3_9_performance_prints_median_and_p95() -> None:
    papers = tuple(factory() for factory in ALL_INPUT_FACTORIES)
    for inp in papers:
        cut(inp)  # warm the fixed tokenizer and regular expressions

    timings_ms: list[float] = []
    for _ in range(5):
        for inp in papers:
            started = time.perf_counter()
            cut(inp)
            timings_ms.append((time.perf_counter() - started) * 1_000)

    median_ms = statistics.median(timings_ms)
    p95_ms = statistics.quantiles(timings_ms, n=100, method="inclusive")[94]
    print(
        f"cutter performance: median={median_ms:.3f} ms/paper; p95={p95_ms:.3f} ms/paper"
    )
    assert median_ms <= 100
    assert p95_ms <= 1_000


def test_mutant_crossing_a_heading_is_killed() -> None:
    inp = plain_paper()
    lawful = cut(inp)
    mutant_chunk = Chunk(
        ranges=((0, len(inp.text)),),
        role="body",
        heading_path=(),
        pages=(0,),
        flags=(),
    )
    mutant = replace(lawful, chunks=(mutant_chunk,))
    with pytest.raises(AssertionError, match="crosses winning heading"):
        assert_contract_invariants(inp, mutant)
    print("mutant killed: a chunk crossing a winning anchored heading")


def test_mutant_ignoring_the_token_ceiling_is_killed() -> None:
    inp = giant_grobid_paragraph_paper()
    lawful = cut(inp)
    mutant_chunk = Chunk(
        ranges=((0, len(inp.text)),),
        role="body",
        heading_path=(),
        pages=(0, 1, 2),
        flags=(),
    )
    mutant = replace(lawful, chunks=(mutant_chunk,))
    with pytest.raises(AssertionError, match="token ceiling"):
        assert_contract_invariants(inp, mutant, CutConfig(max_tokens=1024))
    print("mutant killed: a law that ignores the 1,024-token ceiling")


def test_empty_text_is_a_successful_empty_cut() -> None:
    result = cut(empty_text_paper())
    assert result.chunks == ()
    assert result.receipt.counts["chunks_out"] == 0
