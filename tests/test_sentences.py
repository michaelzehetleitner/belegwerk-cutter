"""German-aware sentence ladder checks used by the ceiling law."""

from __future__ import annotations

from itertools import pairwise

import pytest

from belegwerk_cutter.sentences import sentence_boundaries, split_range
from belegwerk_cutter.tokens import count_tokens


def test_german_abbreviation_is_not_a_false_sentence_end() -> None:
    text = "Das gilt z. B. hier. Ähnlich bleibt der zweite Satz stabil."
    boundaries = sentence_boundaries(text)
    assert boundaries == (text.index("Ä"), len(text))


@pytest.mark.parametrize(
    "abbreviation",
    (
        "z. B.",
        "bzw.",
        "u. a.",
        "vgl.",
        "Abb.",
        "Tab.",
        "Nr.",
        "S.",
        "Jg.",
        "Prof.",
        "Dr.",
        "et al.",
        "e.g.",
        "i.e.",
        "cf.",
        "Fig.",
        "Eq.",
    ),
)
def test_ruled_abbreviation_list_suppresses_false_boundaries(
    abbreviation: str,
) -> None:
    text = f"Der Nachweis nennt {abbreviation} Weitere Belege im selben Satz. Ende."
    assert text.index("Weitere") not in sentence_boundaries(text)[:-1]


def test_enumeration_marker_is_not_a_false_sentence_end() -> None:
    text = "1. Einleitung und Motivation. Danach beginnt der Hauptsatz."
    boundaries = sentence_boundaries(text)
    assert boundaries[0] == text.index("Danach")
    assert boundaries[-1] == len(text)


@pytest.mark.parametrize(
    ("text", "continuation"),
    (
        ("Das gilt z. B. Weitere Gruende folgen im selben Satz.", "Weitere"),
        ("Smith et al. Reported the result in the same sentence.", "Reported"),
        ("Das 3. Kapitel Behandelt die Auswertung ausfuehrlich.", "Kapitel"),
        ("Die Gliederung 2.1. Bezeichnet einen Unterabschnitt.", "Bezeichnet"),
    ),
)
def test_period_non_terminators_do_not_create_boundaries(
    text: str, continuation: str
) -> None:
    assert text.index(continuation) not in sentence_boundaries(text)[:-1]


def test_sentence_ladder_never_splits_inside_a_word() -> None:
    text = " ".join(
        f"Dieser Satz {index} endet klar. Danach folgt ein weiterer Satz."
        for index in range(24)
    )
    ranges = split_range(text, 0, len(text), max_tokens=40)
    assert len(ranges) > 1
    assert ranges[0][0] == 0
    assert ranges[-1][1] == len(text)
    assert all(left[1] == right[0] for left, right in pairwise(ranges))
    assert all(count_tokens(text[start:end]) <= 40 for start, end in ranges)
    assert all(
        end == len(text) or not (text[end - 1].isalnum() and text[end].isalnum())
        for _, end in ranges
    )
