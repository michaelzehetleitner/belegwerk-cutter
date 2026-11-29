"""Independent Contract C assertions, including the mutation-test oracle."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from itertools import pairwise

import tiktoken

from belegwerk_cutter import Chunk, CutConfig, CutResult
from belegwerk_cutter.outline import fuse_outline
from belegwerk_cutter.types import CutInput

_ENCODING = tiktoken.get_encoding("cl100k_base")
_FURNITURE = frozenset({"page_header", "page_footer"})
_ATOMIC_LABEL_TO_ROLE = {"table": "table", "picture": "figure", "formula": "formula"}
_REQUIRED_COUNTS = frozenset(
    {
        "units_in",
        "chunks_out",
        "splits",
        "merges",
        "ceiling_hits",
        "crossings",
        "crossings_degraded",
        "crumbs_remaining",
        "heading_inside_atomic",
        "split_at_heading",
        "dropped_marker",
        "dropped_crumb",
        "dropped_empty",
        "over_ceiling",
        "degraded_total",
        "heading_lines_excluded",
    }
)


def chunk_text(inp: CutInput, chunk: Chunk) -> str:
    if chunk.text is not None:
        return chunk.text
    return "\n\n".join(inp.text[start:end] for start, end in chunk.ranges)


def _winning_headings(inp: CutInput, config: CutConfig):
    atomic_ranges = [
        (unit.start, unit.end)
        for unit in inp.units
        if unit.label in _ATOMIC_LABEL_TO_ROLE
    ]
    atomic_ranges.extend(
        (table.start, table.end)
        for table in inp.tables
        if table.start is not None and table.end is not None
    )
    outline_input = replace(
        inp,
        headings=tuple(
            heading
            for heading in inp.headings
            if heading.start is None
            or not any(start < heading.start < end for start, end in atomic_ranges)
        ),
    )
    outline = fuse_outline(
        outline_input,
        source_preference=config.heading_source_preference,
        legal=config.domain == "legal",
    )
    return tuple(
        heading
        for heading in outline.headings
        if not any(start < heading.start < end for start, end in atomic_ranges)
    )


def _winning_boundaries(inp: CutInput, config: CutConfig) -> tuple[int, ...]:
    return tuple(heading.start for heading in _winning_headings(inp, config))


def _containing_chunks(result: CutResult, start: int, end: int) -> list[int]:
    return [
        index
        for index, chunk in enumerate(result.chunks)
        if chunk.text is None
        if any(
            range_start <= start and end <= range_end
            for range_start, range_end in chunk.ranges
        )
    ]


def assert_contract_invariants(
    inp: CutInput,
    result: CutResult,
    config: CutConfig | None = None,
) -> None:
    """Recalculate C.3 invariants without trusting the receipt's claims."""

    config = config or CutConfig()
    all_ranges: list[tuple[int, int, int]] = []
    for chunk_index, chunk in enumerate(result.chunks):
        previous_end = -1
        for start, end in chunk.ranges:
            assert 0 <= start < end <= len(inp.text), "chunk range outside input text"
            assert start >= previous_end, "chunk ranges are not ascending or overlap"
            previous_end = end
            all_ranges.append((start, end, chunk_index))

    locator_ranges = [row for row in all_ranges if result.chunks[row[2]].text is None]
    ordered = sorted(locator_ranges)
    for left, right in pairwise(ordered):
        assert left[1] <= right[0], "chunks overlap"

    # Heading crossing is checked before coverage so a deliberately forged
    # heading-crossing result is diagnosed for the law it mutates.
    headings = _winning_headings(inp, config)
    boundaries = tuple(heading.start for heading in headings)
    heading_ranges = {(heading.start, heading.end) for heading in headings}
    crossings = 0
    crossings_degraded = 0
    for chunk in result.chunks:
        if not any(
            chunk.ranges[0][0] < boundary < chunk.ranges[-1][1]
            for boundary in boundaries
        ):
            continue
        if (
            chunk.text is not None or chunk.role in {"table", "figure", "formula"}
        ) and "degraded:heading_crossing" in chunk.flags:
            crossings_degraded += 1
            continue
        crossings += 1
        raise AssertionError(
            "chunk crosses winning heading boundary without degradation"
        )

    for chunk in result.chunks:
        text = chunk_text(inp, chunk)
        assert text.strip(), "empty or whitespace-only chunk was emitted"
        if len(_ENCODING.encode(text)) <= config.max_tokens:
            continue
        if chunk.text is None and chunk.role == "table":
            assert "over_ceiling_locator" in chunk.flags
            continue
        assert "over_ceiling" in chunk.flags, (
            "token ceiling exceeded without an over_ceiling flag"
        )
        assert chunk.role == "bibliography" or any(
            flag.startswith("degraded:") for flag in chunk.flags
        ), "over-ceiling chunk lacks an explicit degradation reason"

    coverage: Counter[int] = Counter()
    for start, end, _ in ordered:
        coverage.update(range(start, end))
    for unit in inp.units:
        if unit.label in _FURNITURE:
            assert not any(
                coverage[offset] for offset in range(unit.start, unit.end)
            ), "furniture entered a chunk"
            continue
        unit_coverage = [coverage[offset] for offset in range(unit.start, unit.end)]
        assert all(value <= 1 for value in unit_coverage)
        if all(value == 1 for value in unit_coverage):
            continue
        if (
            unit.start,
            unit.end,
        ) in heading_ranges and unit.label not in _ATOMIC_LABEL_TO_ROLE:
            assert not any(unit_coverage), "heading line partly entered a chunk"
            continue
        unit_text = inp.text[unit.start : unit.end]
        assert not unit_text.strip() or len(unit_text.strip()) < config.min_chars, (
            f"non-crumb unit {unit.start}:{unit.end} has uncovered characters"
        )
        assert (
            result.receipt.counts["dropped_marker"]
            + result.receipt.counts["dropped_crumb"]
            + result.receipt.counts["dropped_empty"]
            > 0
        ), "uncovered crumb was not counted as dropped"

    for chunk in result.chunks:
        text = chunk_text(inp, chunk)
        if chunk.role != "bibliography" and len(text.strip()) < config.min_chars:
            assert any(
                chunk.ranges == ((unit.start, unit.end),)
                for unit in inp.units
                if unit.label not in _FURNITURE
            ), "retrievable crumb is neither a whole unit nor merge-exempt"

    for unit in inp.units:
        role = _ATOMIC_LABEL_TO_ROLE.get(unit.label)
        if role is None:
            continue
        matches = _containing_chunks(result, unit.start, unit.end)
        if not inp.text[unit.start : unit.end].strip():
            assert not matches
            assert result.receipt.counts["dropped_empty"] > 0
            continue
        assert len(matches) == 1, f"{role} unit is not atomic"
        assert result.chunks[matches[0]].role == role, f"{role} unit has wrong role"

    for entry in inp.bibliography:
        if entry.start is None or entry.end is None:
            continue
        if not inp.text[entry.start : entry.end].strip():
            assert result.receipt.counts["dropped_empty"] > 0
            continue
        matches = [
            chunk
            for chunk in result.chunks
            if chunk.text is None
            and chunk.role == "bibliography"
            and any(
                start < entry.end and entry.start < end for start, end in chunk.ranges
            )
        ]
        assert matches, "bibliography entry is not represented"
        represented = sorted(
            (max(entry.start, start), min(entry.end, end))
            for chunk in matches
            for start, end in chunk.ranges
            if start < entry.end and entry.start < end
        )
        assert represented[0][0] == entry.start
        assert represented[-1][1] == entry.end
        assert all(left[1] == right[0] for left, right in pairwise(represented))
        if len(matches) > 1:
            assert all("atomic_part" in chunk.flags for chunk in matches)

    assert _REQUIRED_COUNTS <= result.receipt.counts.keys(), (
        "receipt count fields missing"
    )
    assert result.receipt.counts["units_in"] == len(inp.units), "wrong units_in count"
    assert result.receipt.counts["chunks_out"] == len(result.chunks), (
        "wrong chunks_out count"
    )
    assert result.receipt.counts["crossings"] == 0, "receipt reports heading crossings"
    assert result.receipt.counts["crossings"] == crossings
    assert result.receipt.counts["crossings_degraded"] == crossings_degraded
    assert result.receipt.counts["over_ceiling"] == sum(
        "over_ceiling" in chunk.flags for chunk in result.chunks
    )
    assert result.receipt.counts["degraded_total"] == sum(
        flag.startswith("degraded:") for chunk in result.chunks for flag in chunk.flags
    )
