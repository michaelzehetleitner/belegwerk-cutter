"""Pure, deterministic cutting law for Contract C.

The caller owns text extraction and unit labelling. This module only decides
which source ranges travel together in a chunk. It deliberately has no file,
database, PDF, network, clock, randomness, or persistence concerns.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise

from .outline import OutlineResult, fuse_outline
from .sentences import sentence_boundaries, split_range
from .tables import split_table_rows, split_table_serialisation
from .tokens import count_tokens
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

_SOFT_MAX_TOKENS = 450
_SHORT_UNIT_CHARS = 100
_FURNITURE_LABELS = frozenset({"page_header", "page_footer"})
_BODY_LABELS = frozenset({"paragraph", "list_item", "code", "title", "other"})
_ATOMIC_LABELS = {"table": "table", "picture": "figure", "formula": "formula"}
_SUPPORTED_LABELS = frozenset(
    {
        *_FURNITURE_LABELS,
        *_BODY_LABELS,
        *_ATOMIC_LABELS,
        "caption",
        "footnote",
    }
)
_MARKER_RE = re.compile(
    r"^\s*(?:[\[(]?(?:\d+|[A-Za-z]|[ivxlcdmIVXLCDM]+)[\].):]?|[-–—•])\s*$"
)

type TextRange = tuple[int, int]


@dataclass(frozen=True)
class _Atom:
    text_range: TextRange
    role: str
    unit_indexes: tuple[int, ...]
    caption_hint: str | None = None
    table_index: int | None = None


@dataclass
class _Piece:
    ranges: list[TextRange]
    role: str
    heading_path: tuple[str, ...]
    unit_indexes: set[int]
    flags: list[str] = field(default_factory=list)
    locked: bool = False
    table_index: int | None = None
    emit_locator: bool = True

    @property
    def start(self) -> int:
        return self.ranges[0][0]

    @property
    def end(self) -> int:
        return self.ranges[-1][1]


def _overlaps(left: TextRange, right: TextRange) -> bool:
    return left[0] < right[1] and right[0] < left[1]


def _coalesce(ranges: Iterable[TextRange]) -> list[TextRange]:
    result: list[TextRange] = []
    for start, end in sorted(ranges):
        if start >= end:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def _subtract(text_range: TextRange, holes: Sequence[TextRange]) -> list[TextRange]:
    pieces = [text_range]
    for hole in sorted(holes):
        carried: list[TextRange] = []
        for piece in pieces:
            if not _overlaps(piece, hole):
                carried.append(piece)
                continue
            if piece[0] < hole[0]:
                carried.append((piece[0], hole[0]))
            if hole[1] < piece[1]:
                carried.append((hole[1], piece[1]))
        pieces = carried
    return pieces


def _text(text: str, ranges: Sequence[TextRange]) -> str:
    return "\n\n".join(text[start:end] for start, end in ranges)


def _normalise(value: str) -> str:
    return " ".join(value.casefold().split())


def _validate_range(
    start: int | None,
    end: int | None,
    text_length: int,
    *,
    name: str,
) -> TextRange | None:
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise ValueError(f"{name} must provide both start and end")
    if type(start) is not int or type(end) is not int:
        raise ValueError(f"{name} offsets must be integers")
    if start < 0 or end <= start or end > text_length:
        raise ValueError(f"{name} is outside the input text")
    return start, end


def _validate_input(inp: CutInput, config: CutConfig) -> None:
    if not isinstance(inp, CutInput):
        raise ValueError("inp must be a CutInput")  # noqa: TRY004 -- Contract C
    if not isinstance(config, CutConfig):
        raise ValueError("config must be a CutConfig")  # noqa: TRY004 -- Contract C
    if not isinstance(inp.doc_id, str) or not isinstance(inp.text, str):
        raise ValueError("doc_id and text must be strings")  # noqa: TRY004 -- Contract C
    record_fields = (
        ("units", inp.units, Unit),
        ("headings", inp.headings, HeadingCandidate),
        ("bibliography", inp.bibliography, BibliographyEntry),
        ("citations", inp.citations, CitationMarker),
        ("tables", inp.tables, Table),
        ("pages", inp.pages, PageBox),
        ("words", inp.words, WordBox),
    )
    for name, rows, record_type in record_fields:
        if not isinstance(rows, tuple) or not all(
            isinstance(row, record_type) for row in rows
        ):
            raise ValueError(f"{name} must be a tuple of {record_type.__name__}")
    if config.max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if config.min_chars < 0:
        raise ValueError("min_chars must be non-negative")
    if len(set(config.heading_source_preference)) != len(
        config.heading_source_preference
    ):
        raise ValueError("heading_source_preference must not contain duplicates")

    previous_end = -1
    for unit in inp.units:
        if not isinstance(unit.label, str) or not isinstance(unit.pages, tuple):
            raise ValueError(  # noqa: TRY004 -- Contract C
                "unit label and pages have invalid types"
            )
        if not all(type(page) is int for page in unit.pages):
            raise ValueError("unit pages must be integers")
        if unit.label not in _SUPPORTED_LABELS:
            raise ValueError(f"unsupported unit label: {unit.label!r}")
        _validate_range(unit.start, unit.end, len(inp.text), name="unit range")
        if unit.start < previous_end:
            raise ValueError("units must be ascending and non-overlapping")
        previous_end = unit.end
        if tuple(sorted(set(unit.pages))) != unit.pages or any(
            page < 0 for page in unit.pages
        ):
            raise ValueError("unit pages must be ordered, unique, and non-negative")

    for entry in inp.bibliography:
        if not isinstance(entry.entry_id, str):
            raise ValueError(  # noqa: TRY004 -- Contract C
                "bibliography entry_id must be a string"
            )
        _validate_range(
            entry.start,
            entry.end,
            len(inp.text),
            name="bibliography range",
        )
    for table in inp.tables:
        if not isinstance(table.serialisation, str):
            raise ValueError(  # noqa: TRY004 -- Contract C
                "table serialisation must be a string"
            )
        if table.caption is not None and not isinstance(table.caption, str):
            raise ValueError("table caption must be a string or None")
        if table.page is not None and type(table.page) is not int:
            raise ValueError("table page must be an integer or None")
        _validate_range(table.start, table.end, len(inp.text), name="table range")
    for heading in inp.headings:
        if not isinstance(heading.source, str) or not isinstance(heading.text, str):
            raise ValueError(  # noqa: TRY004 -- Contract C
                "heading source and text must be strings"
            )
        if heading.level is not None and type(heading.level) is not int:
            raise ValueError("heading level must be an integer or None")
        if heading.page is not None and type(heading.page) is not int:
            raise ValueError("heading page must be an integer or None")
        if heading.coords_raw is not None and not isinstance(heading.coords_raw, str):
            raise ValueError("heading coords_raw must be a string or None")
        _validate_range(
            heading.start,
            heading.end,
            len(inp.text),
            name="heading range",
        )
        if heading.level is not None and heading.level < 1:
            raise ValueError("heading levels must be positive")

    for citation in inp.citations:
        _validate_range(
            citation.start,
            citation.end,
            len(inp.text),
            name="citation range",
        )
        if citation.entry_id is not None and not isinstance(citation.entry_id, str):
            raise ValueError("citation entry_id must be a string or None")

    for page in inp.pages:
        if (
            type(page.page) is not int
            or type(page.rotate) is not int
            or not isinstance(page.media_box, tuple)
            or len(page.media_box) != 4
            or not all(isinstance(value, (int, float)) for value in page.media_box)
        ):
            raise ValueError("page box has invalid field types")

    for word in inp.words:
        numeric_box = (word.x0, word.y0, word.x1, word.y1)
        if (
            type(word.page) is not int
            or type(word.text_offset) is not int
            or type(word.text_length) is not int
            or not all(isinstance(value, (int, float)) for value in numeric_box)
        ):
            raise ValueError("word box has invalid field types")
        _validate_range(
            word.text_offset,
            word.text_offset + word.text_length,
            len(inp.text),
            name="word text range",
        )

    bibliography_ranges = sorted(
        (row.start, row.end)
        for row in inp.bibliography
        if row.start is not None and row.end is not None
    )
    if any(left[1] > right[0] for left, right in pairwise(bibliography_ranges)):
        raise ValueError("bibliography ranges must not overlap")
    table_ranges = sorted(
        (row.start, row.end)
        for row in inp.tables
        if row.start is not None and row.end is not None
    )
    if any(left[1] > right[0] for left, right in pairwise(table_ranges)):
        raise ValueError("table ranges must not overlap")


def _heading_boundaries(outline: OutlineResult) -> tuple[int, ...]:
    return tuple(sorted({heading.start for heading in outline.headings}))


def _atomic_ranges(inp: CutInput, atoms: Sequence[_Atom]) -> tuple[TextRange, ...]:
    return tuple(
        sorted(
            {
                *(atom.text_range for atom in atoms),
                *(
                    (unit.start, unit.end)
                    for unit in inp.units
                    if unit.label in _ATOMIC_LABELS
                ),
                *(
                    (table.start, table.end)
                    for table in inp.tables
                    if table.start is not None and table.end is not None
                ),
            }
        )
    )


def _without_atomic_heading_candidates(
    inp: CutInput, atomic_ranges: Sequence[TextRange]
) -> tuple[CutInput, int]:
    kept = tuple(
        heading
        for heading in inp.headings
        if heading.start is None
        or not any(start < heading.start < end for start, end in atomic_ranges)
    )
    return replace(inp, headings=kept), len(inp.headings) - len(kept)


def _suppress_atomic_headings(
    outline: OutlineResult, atomic_ranges: Sequence[TextRange]
) -> tuple[OutlineResult, int]:
    kept = tuple(
        heading
        for heading in outline.headings
        if not any(start < heading.start < end for start, end in atomic_ranges)
    )
    return replace(outline, headings=kept), len(outline.headings) - len(kept)


def _heading_path(outline: OutlineResult, offset: int) -> tuple[str, ...]:
    path: list[str] = []
    for heading in outline.headings:
        if heading.start > offset:
            break
        level = max(1, heading.level)
        while len(path) >= level:
            path.pop()
        while len(path) + 1 < level:
            path.append(path[-1] if path else "")
        path.append(heading.text)
    return tuple(row for row in path if row)


def _split_at_boundaries(
    text_range: TextRange, boundaries: Sequence[int]
) -> list[TextRange]:
    points = [text_range[0]]
    points.extend(
        boundary for boundary in boundaries if text_range[0] < boundary < text_range[1]
    )
    points.append(text_range[1])
    return [(start, end) for start, end in pairwise(points) if start < end]


def _crosses_boundary(ranges: Sequence[TextRange], boundaries: Sequence[int]) -> bool:
    if not ranges:
        return False
    return any(ranges[0][0] < boundary < ranges[-1][1] for boundary in boundaries)


def _unit_indexes_for_range(inp: CutInput, text_range: TextRange) -> tuple[int, ...]:
    return tuple(
        index
        for index, unit in enumerate(inp.units)
        if _overlaps(text_range, (unit.start, unit.end))
    )


def _atoms(inp: CutInput) -> list[_Atom]:
    atoms: list[_Atom] = []
    for table_index, table in enumerate(inp.tables):
        text_range = _validate_range(
            table.start,
            table.end,
            len(inp.text),
            name="table range",
        )
        if text_range is None:
            continue
        atoms.append(
            _Atom(
                text_range=text_range,
                role="table",
                unit_indexes=_unit_indexes_for_range(inp, text_range),
                caption_hint=table.caption,
                table_index=table_index,
            )
        )

    for index, unit in enumerate(inp.units):
        role = _ATOMIC_LABELS.get(unit.label)
        if role is None:
            continue
        text_range = (unit.start, unit.end)
        duplicate = next(
            (
                atom
                for atom in atoms
                if atom.role == role and _overlaps(atom.text_range, text_range)
            ),
            None,
        )
        if duplicate is not None:
            atom_index = atoms.index(duplicate)
            atoms[atom_index] = _Atom(
                text_range=text_range,
                role=duplicate.role,
                unit_indexes=tuple(sorted({*duplicate.unit_indexes, index})),
                caption_hint=duplicate.caption_hint,
                table_index=duplicate.table_index,
            )
            continue
        atoms.append(_Atom(text_range, role, (index,)))

    atoms.sort(key=lambda row: (row.text_range[0], row.text_range[1], row.role))
    if any(
        _overlaps(left.text_range, right.text_range) for left, right in pairwise(atoms)
    ):
        raise ValueError("atomic table, figure, and formula ranges must not overlap")
    return atoms


def _bibliography_pieces(
    inp: CutInput, outline: OutlineResult, boundaries: Sequence[int]
) -> tuple[list[_Piece], int]:
    result: list[_Piece] = []
    heading_splits = 0
    seen_ids: set[str] = set()
    for entry in sorted(
        inp.bibliography,
        key=lambda row: (
            row.start if row.start is not None else len(inp.text) + 1,
            row.entry_id,
        ),
    ):
        if entry.entry_id in seen_ids:
            raise ValueError("bibliography entry_id values must be unique")
        seen_ids.add(entry.entry_id)
        text_range = _validate_range(
            entry.start,
            entry.end,
            len(inp.text),
            name="bibliography range",
        )
        if text_range is None:
            continue
        ranges = _split_at_boundaries(text_range, boundaries)
        heading_splits += len(ranges) - 1
        split_flags = ["split_at_heading"] if len(ranges) > 1 else []
        for part_range in ranges:
            result.append(
                _Piece(
                    ranges=[part_range],
                    role="bibliography",
                    heading_path=_heading_path(outline, part_range[0]),
                    unit_indexes=set(_unit_indexes_for_range(inp, part_range)),
                    flags=[*split_flags],
                    locked=True,
                )
            )
    return result, heading_splits


def _caption_rows(
    inp: CutInput, outline: OutlineResult, boundaries: Sequence[int]
) -> tuple[list[_Piece], int]:
    result: list[_Piece] = []
    heading_splits = 0
    for index, unit in enumerate(inp.units):
        if unit.label != "caption":
            continue
        ranges = _split_at_boundaries((unit.start, unit.end), boundaries)
        heading_splits += len(ranges) - 1
        split_flags = ["split_at_heading"] if len(ranges) > 1 else []
        result.extend(
            _Piece(
                ranges=[text_range],
                role="caption",
                heading_path=_heading_path(outline, text_range[0]),
                unit_indexes={index},
                flags=[*split_flags],
            )
            for text_range in ranges
        )
    return result, heading_splits


def _attach_captions(
    inp: CutInput,
    atoms: Sequence[_Atom],
    captions: list[_Piece],
    outline: OutlineResult,
    boundaries: Sequence[int],
) -> tuple[list[_Piece], set[int]]:
    pieces: list[_Piece] = []
    used: set[int] = set()
    for atom in atoms:
        atom_path = _heading_path(outline, atom.text_range[0])
        candidates: list[tuple[int, int, int, _Piece]] = []
        for caption_index, caption in enumerate(captions):
            if caption_index in used or caption.heading_path != atom_path:
                continue
            left, right = sorted((caption.ranges[0], atom.text_range))
            if left[1] > right[0]:
                continue
            gap = inp.text[left[1] : right[0]]
            if gap.strip() or _crosses_boundary([left, right], boundaries):
                continue
            caption_text = _normalise(_text(inp.text, caption.ranges))
            hint = _normalise(atom.caption_hint or "")
            hint_rank = (
                0 if hint and (hint in caption_text or caption_text in hint) else 1
            )
            candidates.append((hint_rank, len(gap), caption.start, caption))
        attached: _Piece | None = None
        if candidates:
            candidates.sort(key=lambda row: (row[0], row[1], row[2]))
            attached = candidates[0][3]
            used.add(captions.index(attached))
        ranges = [atom.text_range]
        indexes = set(atom.unit_indexes)
        if attached is not None:
            ranges.extend(attached.ranges)
            indexes.update(attached.unit_indexes)
        pieces.append(
            _Piece(
                ranges=_coalesce(ranges),
                role=atom.role,
                heading_path=atom_path,
                unit_indexes=indexes,
                locked=True,
                table_index=atom.table_index,
            )
        )
    return pieces, used


def _ordinary_role(label: str) -> str:
    if label == "footnote":
        return "footnote"
    if label == "caption":
        return "caption"
    return "body"


def _ordinary_pieces(
    inp: CutInput,
    outline: OutlineResult,
    claimed: Sequence[TextRange],
    boundaries: Sequence[int],
) -> tuple[list[_Piece], int, list[TextRange]]:
    result: list[_Piece] = []
    heading_splits = 0
    heading_lines: list[TextRange] = []
    heading_ranges = {(heading.start, heading.end) for heading in outline.headings}
    for index, unit in enumerate(inp.units):
        if unit.label in _FURNITURE_LABELS or unit.label in _ATOMIC_LABELS:
            continue
        if unit.label == "caption":
            continue
        if (unit.start, unit.end) in heading_ranges:
            heading_lines.append((unit.start, unit.end))
            continue
        for remainder in _subtract((unit.start, unit.end), claimed):
            ranges = _split_at_boundaries(remainder, boundaries)
            heading_splits += len(ranges) - 1
            split_flags = ["split_at_heading"] if len(ranges) > 1 else []
            for text_range in ranges:
                result.append(
                    _Piece(
                        ranges=[text_range],
                        role=_ordinary_role(unit.label),
                        heading_path=_heading_path(outline, text_range[0]),
                        unit_indexes={index},
                        flags=[*split_flags],
                    )
                )
    return result, heading_splits, heading_lines


def _line_ranges(text: str, text_range: TextRange) -> list[TextRange]:
    start, end = text_range
    rows = text[start:end].splitlines(keepends=True)
    if not rows:
        return [text_range]
    result: list[TextRange] = []
    cursor = start
    for row in rows:
        row_end = cursor + len(row)
        result.append((cursor, row_end))
        cursor = row_end
    if cursor < end:
        result.append((cursor, end))
    return result


def _split_bibliography_at_lines(
    text: str, text_range: TextRange, max_tokens: int
) -> list[tuple[TextRange, bool]]:
    result: list[tuple[TextRange, bool]] = []
    pending: TextRange | None = None
    for line_range in _line_ranges(text, text_range):
        line_over_ceiling = count_tokens(_text(text, [line_range])) > max_tokens
        if line_over_ceiling:
            if pending is not None:
                result.append((pending, False))
                pending = None
            result.append((line_range, True))
            continue
        if pending is None:
            pending = line_range
            continue
        combined = (pending[0], line_range[1])
        if count_tokens(_text(text, [combined])) <= max_tokens:
            pending = combined
        else:
            result.append((pending, False))
            pending = line_range
    if pending is not None:
        result.append((pending, False))
    return result


def _mark_degraded(piece: _Piece, reason: str, degraded_counts: dict[str, int]) -> None:
    flag = f"degraded:{reason}"
    for value in ("over_ceiling", flag):
        if value not in piece.flags:
            piece.flags.append(value)
    degraded_counts[flag] = degraded_counts.get(flag, 0) + 1


def _enforce_ceiling(
    inp: CutInput,
    pieces: Sequence[_Piece],
    config: CutConfig,
) -> tuple[list[_Piece], int, int, dict[str, int]]:
    result: list[_Piece] = []
    splits = 0
    ceiling_hits = 0
    degraded_counts: dict[str, int] = {}
    for piece in pieces:
        if count_tokens(_text(inp.text, piece.ranges)) <= config.max_tokens:
            result.append(piece)
            continue
        ceiling_hits += 1
        if piece.role == "table":
            if "over_ceiling_locator" not in piece.flags:
                piece.flags.append("over_ceiling_locator")
            result.append(piece)
            continue
        if piece.role == "bibliography" and len(piece.ranges) == 1:
            parts = _split_bibliography_at_lines(
                inp.text, piece.ranges[0], config.max_tokens
            )
            was_split = len(parts) > 1
            for text_range, over_ceiling in parts:
                flags = [*piece.flags]
                if was_split and "atomic_part" not in flags:
                    flags.append("atomic_part")
                if over_ceiling and "over_ceiling" not in flags:
                    flags.append("over_ceiling")
                result.append(
                    _Piece(
                        ranges=[text_range],
                        role=piece.role,
                        heading_path=piece.heading_path,
                        unit_indexes=set(piece.unit_indexes),
                        flags=flags,
                        locked=True,
                    )
                )
            splits += len(parts) - 1
            continue
        if piece.locked or len(piece.ranges) != 1:
            reason = (
                "atomic_over_ceiling"
                if piece.role in {"figure", "formula"}
                else "locked_over_ceiling"
            )
            _mark_degraded(piece, reason, degraded_counts)
            result.append(piece)
            continue
        start, end = piece.ranges[0]
        try:
            ranges = split_range(
                inp.text,
                start,
                end,
                max_tokens=config.max_tokens,
                sentence_split_ladder=config.sentence_split_ladder,
                legal=config.domain == "legal",
            )
        except ValueError:
            _mark_degraded(piece, "single_word_over_ceiling", degraded_counts)
            result.append(piece)
            continue
        sentence_ends = set(
            sentence_boundaries(
                inp.text, start=start, end=end, legal=config.domain == "legal"
            )
        )
        made = []
        for split_index, text_range in enumerate(ranges):
            flags = [*piece.flags, "ceiling_hit"]
            if split_index < len(ranges) - 1:
                flags.insert(
                    -1,
                    (
                        "split_at_sentence"
                        if text_range[1] in sentence_ends
                        else "split_at_word"
                    ),
                )
            made.append(
                _Piece(
                    ranges=[text_range],
                    role=piece.role,
                    heading_path=piece.heading_path,
                    unit_indexes=set(piece.unit_indexes),
                    flags=flags,
                )
            )
        splits += len(made) - 1
        result.extend(made)
    return result, splits, ceiling_hits, degraded_counts


def _can_merge(
    inp: CutInput,
    left: _Piece,
    right: _Piece,
    config: CutConfig,
    boundaries: Sequence[int],
    *,
    same_role: bool = True,
) -> bool:
    if left.end > right.start:
        return False
    if same_role and left.role != right.role:
        return False
    if left.heading_path != right.heading_path:
        return False
    if _crosses_boundary([*left.ranges, *right.ranges], boundaries):
        return False
    return (
        count_tokens(_text(inp.text, [*left.ranges, *right.ranges]))
        <= config.max_tokens
    )


def _merge_into(target: _Piece, source: _Piece, *, crumb: bool) -> None:
    target.ranges = _coalesce([*target.ranges, *source.ranges])
    target.unit_indexes.update(source.unit_indexes)
    target.flags = list(dict.fromkeys([*target.flags, *source.flags]))
    if crumb and "merged_crumb" not in target.flags:
        target.flags.append("merged_crumb")


def _group_body(
    inp: CutInput,
    pieces: Sequence[_Piece],
    config: CutConfig,
    boundaries: Sequence[int],
) -> tuple[list[_Piece], int]:
    grouped: list[_Piece] = []
    merges = 0
    soft_ceiling = min(_SOFT_MAX_TOKENS, config.max_tokens)
    for piece in pieces:
        target = grouped[-1] if grouped else None
        if config.domain == "legal":  # body text continues across footnote units
            target = next(
                (row for row in reversed(grouped) if row.role != "footnote"), None
            )
        if (
            target is not None
            and piece.role == "body"
            and target.role == "body"
            and not piece.locked
            and not target.locked
            and _can_merge(inp, target, piece, config, boundaries)
            and count_tokens(_text(inp.text, [*target.ranges, *piece.ranges]))
            <= soft_ceiling
        ):
            if (
                target is not grouped[-1]
                and "joined_across_footnote" not in target.flags
            ):
                target.flags.append("joined_across_footnote")
            _merge_into(target, piece, crumb=False)
            merges += 1
        else:
            grouped.append(piece)
    return grouped, merges


def _is_short_body_unit(inp: CutInput, piece: _Piece) -> bool:
    if piece.locked or piece.role != "body" or len(piece.unit_indexes) != 1:
        return False
    unit = inp.units[next(iter(piece.unit_indexes))]
    return (
        unit.label in _BODY_LABELS
        and unit.end - unit.start < _SHORT_UNIT_CHARS
        and piece.ranges == [(unit.start, unit.end)]
    )


def _merge_short_forward(
    inp: CutInput,
    pieces: Sequence[_Piece],
    config: CutConfig,
    boundaries: Sequence[int],
) -> tuple[list[_Piece], int]:
    result: list[_Piece] = []
    merges = 0
    index = 0
    while index < len(pieces):
        first = pieces[index]
        if not _is_short_body_unit(inp, first):
            result.append(first)
            index += 1
            continue

        end = index + 1
        while (
            end < len(pieces)
            and _is_short_body_unit(inp, pieces[end])
            and pieces[end].heading_path == first.heading_path
        ):
            end += 1
        if end >= len(pieces):
            result.extend(pieces[index:end])
            index = end
            continue

        target = pieces[end]
        run = pieces[index:end]
        combined_ranges = [
            *(text_range for source in run for text_range in source.ranges),
            *target.ranges,
        ]
        can_merge = (
            target.role == "body"
            and not target.locked
            and target.heading_path == first.heading_path
            and all(source.end <= target.start for source in run)
            and not _crosses_boundary(combined_ranges, boundaries)
            and count_tokens(_text(inp.text, combined_ranges)) <= config.max_tokens
        )
        if not can_merge:
            result.extend(run)
            index = end
            continue

        for source in run:
            _merge_into(target, source, crumb=False)
        if "merged_short" not in target.flags:
            target.flags.append("merged_short")
        result.append(target)
        merges += len(run)
        index = end + 1
    return result, merges


def _drop_empty_pieces(
    inp: CutInput, pieces: Sequence[_Piece]
) -> tuple[list[_Piece], int, list[TextRange]]:
    kept: list[_Piece] = []
    dropped_ranges: list[TextRange] = []
    dropped_empty = 0
    for piece in pieces:
        if _normalise(_text(inp.text, piece.ranges)):
            kept.append(piece)
            continue
        dropped_empty += 1
        dropped_ranges.extend(piece.ranges)
        if (
            piece.role == "table"
            and piece.table_index is not None
            and _normalise(inp.tables[piece.table_index].serialisation)
        ):
            piece.emit_locator = False
            kept.append(piece)
    return kept, dropped_empty, dropped_ranges


def _is_crumb(inp: CutInput, piece: _Piece, config: CutConfig) -> bool:
    return len(_text(inp.text, piece.ranges).strip()) < config.min_chars


def _ordered_pair(left: _Piece, right: _Piece) -> tuple[_Piece, _Piece]:
    return (left, right) if left.start <= right.start else (right, left)


def _absorb_crumbs(
    inp: CutInput,
    pieces: list[_Piece],
    config: CutConfig,
    boundaries: Sequence[int],
) -> tuple[int, int, int, list[TextRange]]:
    merges = 0
    dropped_marker = 0
    dropped_crumb = 0
    dropped_ranges: list[TextRange] = []
    index = 0
    while index < len(pieces):
        source = pieces[index]
        if source.locked or not _is_crumb(inp, source, config):
            index += 1
            continue

        marker = bool(_MARKER_RE.fullmatch(_text(inp.text, source.ranges)))
        neighbours = [
            candidate
            for candidate in (
                pieces[index - 1] if index else None,
                pieces[index + 1] if index + 1 < len(pieces) else None,
            )
            if candidate is not None
        ]
        targets: list[_Piece] = []
        if marker:
            for candidate in neighbours:
                first, second = _ordered_pair(candidate, source)
                if candidate.role == "bibliography" and _can_merge(
                    inp,
                    first,
                    second,
                    config,
                    boundaries,
                    same_role=False,
                ):
                    targets.append(candidate)
        for candidate in neighbours:
            first, second = _ordered_pair(candidate, source)
            if (
                not candidate.locked
                and candidate.role == source.role
                and _can_merge(inp, first, second, config, boundaries)
            ):
                targets.append(candidate)
        target_ids = tuple(dict.fromkeys(id(target) for target in targets))
        resolved = [
            candidate for candidate in neighbours if id(candidate) in target_ids
        ]
        if not resolved:
            dropped_ranges.extend(source.ranges)
            pieces.pop(index)
            if marker:
                dropped_marker += 1
            else:
                dropped_crumb += 1
            continue

        preceding = [target for target in resolved if target.end <= source.start]
        target = preceding[0] if preceding else resolved[0]
        _merge_into(target, source, crumb=True)
        pieces.pop(index)
        merges += 1
        pieces.sort(key=lambda row: (row.start, row.end, row.role))
        index = max(0, pieces.index(target) - 1)
    return merges, dropped_marker, dropped_crumb, dropped_ranges


def _pages_for(inp: CutInput, ranges: Sequence[TextRange]) -> tuple[int, ...]:
    pages: set[int] = set()
    for unit in inp.units:
        if any(_overlaps((unit.start, unit.end), text_range) for text_range in ranges):
            pages.update(unit.pages)
    for table in inp.tables:
        if table.page is None or table.start is None or table.end is None:
            continue
        if any(
            _overlaps((table.start, table.end), text_range) for text_range in ranges
        ):
            pages.add(table.page)
    for word in inp.words:
        word_range = (word.text_offset, word.text_offset + word.text_length)
        if any(_overlaps(word_range, text_range) for text_range in ranges):
            pages.add(word.page)
    return tuple(sorted(pages))


def _chunk_text(inp: CutInput, chunk: Chunk) -> str:
    return chunk.text if chunk.text is not None else _text(inp.text, chunk.ranges)


def _chunks(
    inp: CutInput,
    pieces: Sequence[_Piece],
    outline: OutlineResult,
    config: CutConfig,
) -> tuple[tuple[Chunk, ...], int, int, int, dict[str, int]]:
    result: list[Chunk] = []
    table_splits = 0
    table_ceiling_hits = 0
    dropped_empty = 0
    degraded_counts: dict[str, int] = {}
    for piece in pieces:
        flags = list(dict.fromkeys(piece.flags))
        if outline.source == "fallback" and piece.role == "body":
            flags.append("unanchored_heading_context")
        ranges = tuple(piece.ranges)
        pages = _pages_for(inp, piece.ranges)
        locator = Chunk(
            ranges=ranges,
            role=piece.role,
            heading_path=piece.heading_path,
            pages=pages,
            flags=tuple(flags),
        )
        if piece.emit_locator:
            result.append(locator)
        if piece.table_index is None:
            continue
        serialisation = inp.tables[piece.table_index].serialisation
        if not _normalise(serialisation):
            dropped_empty += 1
            continue
        split = (
            split_table_rows if config.domain == "legal" else split_table_serialisation
        )
        statements = split(serialisation, config.max_tokens)
        was_split = len(statements) > 1
        table_splits += len(statements) - 1
        table_ceiling_hits += count_tokens(serialisation) > config.max_tokens
        statement_flags = [
            *(flag for flag in flags if flag != "over_ceiling_locator"),
            "table_statements",
        ]
        if was_split:
            statement_flags.append("atomic_part")
        for statement in statements:
            part_flags = [*statement_flags]
            if count_tokens(statement) > config.max_tokens:
                reason = "degraded:table_statement_over_ceiling"
                part_flags.extend(("over_ceiling", reason))
                degraded_counts[reason] = degraded_counts.get(reason, 0) + 1
            result.append(
                Chunk(
                    ranges=ranges,
                    role="table",
                    heading_path=piece.heading_path,
                    pages=pages,
                    flags=tuple(dict.fromkeys(part_flags)),
                    text=statement,
                )
            )
    return (
        tuple(result),
        table_splits,
        table_ceiling_hits,
        dropped_empty,
        degraded_counts,
    )


def _output_facts(
    inp: CutInput,
    chunks: Sequence[Chunk],
    dropped_ranges: Sequence[TextRange],
) -> int:
    locator_chunks = tuple(chunk for chunk in chunks if chunk.text is None)
    all_ranges = [text_range for chunk in locator_chunks for text_range in chunk.ranges]
    ordered = sorted(all_ranges)
    covered_units = 0
    for unit in inp.units:
        if unit.label not in _BODY_LABELS:
            continue
        intersections = _coalesce(
            (
                max(unit.start, start),
                min(unit.end, end),
            )
            for start, end in ordered
            if _overlaps((unit.start, unit.end), (start, end))
        )
        expected = _subtract((unit.start, unit.end), dropped_ranges)
        covered_units += intersections == expected == [(unit.start, unit.end)]
    return covered_units


def _special_collisions(atoms: Sequence[_Atom], bibliography: Sequence[_Piece]) -> None:
    if any(
        _overlaps(atom.text_range, text_range)
        for atom in atoms
        for piece in bibliography
        for text_range in piece.ranges
    ):
        raise ValueError("bibliography and atomic ranges must not overlap")


def _resolve_heading_crossings(
    pieces: Sequence[_Piece], outline: OutlineResult
) -> tuple[list[_Piece], int]:
    boundaries = _heading_boundaries(outline)
    reason = "degraded:heading_crossing"
    result: list[_Piece] = []
    splits = 0
    for piece in pieces:
        crossed = tuple(
            boundary
            for boundary in boundaries
            if _crosses_boundary(piece.ranges, [boundary])
        )
        if not crossed:
            result.append(piece)
            continue
        if piece.role in {"table", "figure", "formula"}:
            if reason not in piece.flags:
                piece.flags.append(reason)
            result.append(piece)
            continue

        points = (piece.start, *crossed, piece.end)
        made: list[_Piece] = []
        for start, end in pairwise(points):
            ranges = [
                (max(start, range_start), min(end, range_end))
                for range_start, range_end in piece.ranges
                if range_start < end and start < range_end
            ]
            ranges = [
                text_range for text_range in ranges if text_range[0] < text_range[1]
            ]
            if not ranges:
                continue
            flags = [*piece.flags]
            if "split_at_heading" not in flags:
                flags.append("split_at_heading")
            made.append(
                _Piece(
                    ranges=ranges,
                    role=piece.role,
                    heading_path=_heading_path(outline, ranges[0][0]),
                    unit_indexes=set(piece.unit_indexes),
                    flags=flags,
                    locked=piece.locked,
                    table_index=piece.table_index,
                    emit_locator=piece.emit_locator,
                )
            )
        splits += max(0, len(made) - 1)
        result.extend(made)
    return result, splits


def _classify_crossings(
    chunks: Sequence[Chunk], outline: OutlineResult
) -> tuple[tuple[Chunk, ...], int, int]:
    boundaries = _heading_boundaries(outline)
    result: list[Chunk] = []
    crossings = 0
    crossings_degraded = 0
    for chunk in chunks:
        if not _crosses_boundary(chunk.ranges, boundaries):
            result.append(chunk)
            continue
        if chunk.text is not None or chunk.role in {"table", "figure", "formula"}:
            flags = list(chunk.flags)
            if "degraded:heading_crossing" not in flags:
                flags.append("degraded:heading_crossing")
            result.append(replace(chunk, flags=tuple(flags)))
            crossings_degraded += 1
            continue
        result.append(chunk)
        crossings += 1
    return tuple(result), crossings, crossings_degraded


def cut(inp: CutInput, config: CutConfig | None = None) -> CutResult:
    """Cut one paper into Contract C chunks and a plain factual receipt."""

    active = config or CutConfig()
    _validate_input(inp, active)
    atoms = _atoms(inp)
    atomic_ranges = _atomic_ranges(inp, atoms)
    outline_input, anchored_inside_atomic = _without_atomic_heading_candidates(
        inp, atomic_ranges
    )
    fused_outline = fuse_outline(
        outline_input,
        source_preference=active.heading_source_preference,
        legal=active.domain == "legal",
    )
    outline, projected_inside_atomic = _suppress_atomic_headings(
        fused_outline, atomic_ranges
    )
    heading_inside_atomic = anchored_inside_atomic + projected_inside_atomic
    boundaries = _heading_boundaries(outline)
    bibliography, bibliography_heading_splits = _bibliography_pieces(
        inp, outline, boundaries
    )
    _special_collisions(atoms, bibliography)
    captions, caption_heading_splits = _caption_rows(inp, outline, boundaries)
    atomic_pieces, used_captions = _attach_captions(
        inp,
        atoms,
        captions,
        outline,
        boundaries,
    )
    caption_pieces = [
        caption for index, caption in enumerate(captions) if index not in used_captions
    ]

    claimed = _coalesce(
        [
            *(atom.text_range for atom in atoms),
            *(text_range for piece in bibliography for text_range in piece.ranges),
            *(text_range for caption in captions for text_range in caption.ranges),
        ]
    )
    ordinary, ordinary_heading_splits, heading_lines = _ordinary_pieces(
        inp, outline, claimed, boundaries
    )
    pieces = [*ordinary, *atomic_pieces, *caption_pieces, *bibliography]
    pieces.sort(key=lambda row: (row.start, row.end, row.role))
    pieces, dropped_empty, empty_ranges = _drop_empty_pieces(inp, pieces)

    pieces, splits, ceiling_hits, _ceiling_degraded = _enforce_ceiling(
        inp, pieces, active
    )
    pieces.sort(key=lambda row: (row.start, row.end, row.role))
    pieces, short_merges = _merge_short_forward(inp, pieces, active, boundaries)
    pieces, soft_merges = _group_body(inp, pieces, active, boundaries)
    pieces, repaired_heading_splits = _resolve_heading_crossings(pieces, outline)
    pieces.sort(key=lambda row: (row.start, row.end, row.role))
    crumb_merges, dropped_marker, dropped_crumb, crumb_ranges = _absorb_crumbs(
        inp, pieces, active, boundaries
    )
    pieces.sort(key=lambda row: (row.start, row.end, row.role))

    (
        chunks,
        table_splits,
        table_ceiling_hits,
        table_dropped_empty,
        _table_degraded,
    ) = _chunks(inp, pieces, outline, active)
    dropped_empty += table_dropped_empty
    chunks, crossings, crossings_degraded = _classify_crossings(chunks, outline)
    dropped_ranges = [*empty_ranges, *crumb_ranges]
    covered_units = _output_facts(inp, chunks, dropped_ranges)
    crumbs_remaining = sum(
        len(_chunk_text(inp, chunk).strip()) < active.min_chars
        and chunk.role not in {"table", "figure", "formula", "bibliography"}
        for chunk in chunks
    )
    degraded_counts: dict[str, int] = {}
    for chunk in chunks:
        for flag in chunk.flags:
            if flag.startswith("degraded:"):
                degraded_counts[flag] = degraded_counts.get(flag, 0) + 1
    receipt = CutReceipt(
        cutter_id=active.cutter_id,
        outline_source=outline.source,
        outline_confidence=outline.confidence,
        counts={
            "units_in": len(inp.units),
            "chunks_out": len(chunks),
            "splits": (
                splits
                + table_splits
                + bibliography_heading_splits
                + ordinary_heading_splits
                + caption_heading_splits
                + repaired_heading_splits
            ),
            "merges": short_merges + soft_merges + crumb_merges,
            "ceiling_hits": ceiling_hits + table_ceiling_hits,
            "crossings": crossings,
            "crossings_degraded": crossings_degraded,
            "crumbs_remaining": crumbs_remaining,
            "heading_inside_atomic": heading_inside_atomic,
            "split_at_heading": (
                bibliography_heading_splits
                + ordinary_heading_splits
                + caption_heading_splits
                + repaired_heading_splits
            ),
            "dropped_marker": dropped_marker,
            "dropped_crumb": dropped_crumb,
            "dropped_empty": dropped_empty,
            "over_ceiling": sum("over_ceiling" in chunk.flags for chunk in chunks),
            "degraded_total": sum(degraded_counts.values()),
            "body_units_covered": covered_units,
            "heading_lines_excluded": len(heading_lines),
            "furniture_excluded": sum(
                unit.label in _FURNITURE_LABELS for unit in inp.units
            ),
            **degraded_counts,
        },
        notes=outline.notes,
    )
    return CutResult(chunks=chunks, receipt=receipt)


__all__ = ["CUTTER_ID", "cut"]
