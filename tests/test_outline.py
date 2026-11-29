"""Focused outline voting, fallback, level, and G8 projection tests."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

from belegwerk_cutter.outline import fuse_outline, project_unanchored_headings
from belegwerk_cutter.types import HeadingCandidate

from .fixtures import (
    decimal_comma_coordinates_paper,
    plain_paper,
    unanchored_headings_paper,
    wiley_pipe_headings_paper,
)


def test_equal_clean_lanes_use_declared_source_preference() -> None:
    inp = plain_paper()
    result = fuse_outline(inp)
    assert result.source == "pdf_outline"
    assert "position_source=tei" in result.notes
    assert result.headings
    assert 0.0 <= result.confidence <= 1.0


def test_dirty_lane_loses_vote_to_clean_anchored_lane() -> None:
    inp = plain_paper()
    docling = tuple(heading for heading in inp.headings if heading.source == "docling")
    dirty_tei = tuple(
        HeadingCandidate(
            source="tei",
            text="die",
            level=9,
            start=heading.start,
            end=heading.start + 3 if heading.start is not None else None,
            page=heading.page,
            coords_raw=None,
        )
        for heading in docling
    )
    result = fuse_outline(replace(inp, headings=dirty_tei + docling))
    assert result.source == "docling"
    assert all(heading.source == "docling" for heading in result.headings)


def test_numbering_and_levels_are_sane_in_winning_outline() -> None:
    inp = plain_paper()
    result = fuse_outline(inp)
    levels = [heading.level for heading in result.headings]
    assert levels
    assert levels[0] == 1
    assert all(1 <= level <= 3 for level in levels)
    assert all(current <= previous + 1 for previous, current in pairwise(levels))


def test_wiley_numbered_pipe_headings_are_normalised_before_sanity_gates() -> None:
    result = fuse_outline(wiley_pipe_headings_paper())
    assert result.source == "docling"
    assert tuple((heading.text, heading.level) for heading in result.headings) == (
        ("1 INTRODUCTION", 1),
        ("2.2 The textbook definition", 2),
        ("3 RESULTS", 1),
    )


def test_blind_paper_uses_title_unit_fallback() -> None:
    inp = unanchored_headings_paper()
    result = fuse_outline(inp)
    assert result.source == "fallback"
    assert tuple(heading.start for heading in result.headings) == tuple(
        unit.start for unit in inp.units if unit.label == "title"
    )


def test_g8_repairs_nine_fields_and_projects_to_word_offsets() -> None:
    inp = decimal_comma_coordinates_paper()
    projected = project_unanchored_headings(inp)
    projected_tei = tuple(heading for heading in projected if heading.source == "tei")
    assert len(projected_tei) == 3
    assert all(
        heading.start is not None and heading.end is not None
        for heading in projected_tei
    )
    assert tuple(heading.start for heading in projected_tei) == tuple(
        unit.start for unit in inp.units if unit.label == "title"
    )


def test_g8_rejects_repaired_rectangle_outside_page_surface() -> None:
    inp = decimal_comma_coordinates_paper()
    bad = replace(
        inp.headings[0],
        coords_raw="1,700,00,900,00,270,27,17,92",
    )
    projected = project_unanchored_headings(replace(inp, headings=(bad,)))
    assert projected[0].start is None
    assert projected[0].end is None
