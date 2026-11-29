"""Contract C amendment 2026-10-11: the legal domain, and research staying byte-identical."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict

import pytest

from belegwerk_cutter import CUTTER_ID, CutConfig, CutResult, cut
from belegwerk_cutter.outline import fuse_outline
from belegwerk_cutter.sentences import sentence_boundaries
from belegwerk_cutter.tables import split_table_rows
from belegwerk_cutter.tokens import count_tokens

from .contract_assertions import assert_contract_invariants
from .fixtures import (
    ALL_INPUT_FACTORIES,
    LEGAL_INPUT_FACTORIES,
    LEGAL_OUTLINE_TITLES,
    legal_case_table_paper,
    legal_decision_paper,
    legal_guideline_footnotes_paper,
    legal_nested_numbering_paper,
)

LEGAL = CutConfig(domain="legal")
EVERY_FACTORY = (*ALL_INPUT_FACTORIES, *LEGAL_INPUT_FACTORIES)

# sha256 of each fixture's canonical research cut, computed by main's code at 990b215
# (v4@1.2.2) before the legal domain existed. A mismatch means a research boundary
# moved, which needs a CUTTER_ID bump (Contract C §C.5).
_MAIN_CUT_SHA256 = {
    "plain_paper": "e6076a688d2f5c55fe4e9b8a5dde37e541a4d4c10a870508e53b81c07cf13896",
    "unanchored_headings_paper": "bf3c7d65c8d25d8abe47622135a90955570a15fc7956ac18ce5414c5f71fc657",
    "decimal_comma_coordinates_paper": "815a8994e71bbde2274b4b2d5b0ceffd3272db9e3650014b0676c6238138e547",
    "giant_grobid_paragraph_paper": "fec66fb12487bd8a79cc2107e7ea1ff63503913e6a9f90b58259b4a7c0acddb8",
    "enumeration_marker_residue_paper": "b62469305d33077e3a974855b04b9ce39ff42037b10278868e7b9a1926c0fa6e",
    "tables_with_captions_paper": "398d5a5990bb748a0eaceb34a8d5efbd3bc773f35c67d61a3b1779dcf702da96",
    "furniture_paper": "4d1a12e8986eb17836e1d03083001cb6a1c07087f3b526586b8eb1a1e2258b2d",
    "no_headings_paper": "c1f5a00b6d1a76da6c7ba6cd830eefade3978273628a8a997271e0a45d8b021c",
    "empty_text_paper": "e9e918312f92b4a4032f10d38434da5b8cf7451858c4ef552c449db0deff609e",
    "abbreviation_ladder_paper": "fd30c608f145053d491d5a47e628af81497809c5bcf665e18c4818bc31d341cb",
    "table_serialisation_three_ceiling_paper": "cd798c0e4b40d5b56191549ca0752bd89f7958df04b764ae3d44c366b04fafda",
    "table_with_internal_heading_paper": "dfcf28bb6d0d3ae888c9bbd65ca30681f73451a5e4bc3cbaaa942e6ec617608f",
    "heading_inside_non_atomic_paper": "97cfbe2505b94aaa9db1317747368c42479c0a825268c57bc8e905c3f522fe3d",
    "degraded_crossing_accounting_paper": "e6076a688d2f5c55fe4e9b8a5dde37e541a4d4c10a870508e53b81c07cf13896",
    "over_ceiling_table_locator_paper": "eeee530c56c929dcf8b5f79c6944616471c4cefa4ad3bcf69fb449ccef4da462",
    "orphan_enumeration_marker_paper": "a9f1a52739844fb45a15b17f99be227fd78594a15b4a2d0a1bcd63109d0e1b84",
    "orphan_crumb_paper": "5cb566c876cefc5aef17318bfacdb3771f3fd3cd04240ef8089b685cacb82ec5",
    "empty_unit_paper": "ad55aad657a96383c71ca8633a17e724b5f21a5300383a9c9ae282fdafa8871e",
    "over_ceiling_bibliography_paper": "3debac83c5b462d9ff88c6ceaac255bbae08fc73ecd934699cb1497ae2e7da28",
    "single_word_over_ceiling_paper": "44305229c1c4825d76718c71a1e47deffed24e9303ddb3205ab43e0b2abbe0a9",
    "ordinary_table_paper": "3516a122f179df3ad28ab83d955c88b877eabcadd8a5d82595f7e55def76f6ac",
    "wiley_pipe_headings_paper": "99c9a836532b5b1d4fda60b392964d2ed38e8acf9e83b5095af955a441f48ffc",
    "schulte_front_page_paper": "68f80b387a148d67afb931f430a425b25878f10ea22d81e567753edab41b4bd0",
    "legal_decision_paper": "0cf413e75dec5e716fbd4b70cefbc76f18bc5f987e243f6bb5524979f20100b7",
    "legal_guideline_footnotes_paper": "fbbea5f19b8efb250cbe94e3e17bcb5ddcb73911503d038f545aaf561c98b0f1",
    "legal_nested_numbering_paper": "195fa65624f30d41a7b3c55bf01aec4f5c763c09660449060141bb3edce6b255",
    "legal_case_table_paper": "c69ec55d4105418670cbc2c25e479cd88744567098fe99f8ae8141fbbb8bf35f",
}


def _canonical(result: CutResult) -> bytes:
    return json.dumps(asdict(result), sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize("factory", EVERY_FACTORY, ids=lambda f: f.__name__)
def test_research_cut_is_byte_identical_to_main(factory) -> None:
    inp = factory()
    default = _canonical(cut(inp))
    assert default == _canonical(cut(inp, CutConfig(domain="research")))
    assert hashlib.sha256(default).hexdigest() == _MAIN_CUT_SHA256[factory.__name__]


def test_domain_config_and_legal_identity() -> None:
    assert CutConfig().domain == "research"
    assert CutConfig().cutter_id == CUTTER_ID == "v4@1.2.2"
    assert LEGAL.cutter_id == "v4@1.2.2+legal1"
    with pytest.raises(ValueError, match="domain"):
        CutConfig(domain="medical")
    inp = legal_decision_paper()
    assert cut(inp).receipt.cutter_id == CUTTER_ID
    assert cut(inp, LEGAL).receipt.cutter_id == "v4@1.2.2+legal1"


@pytest.mark.parametrize("factory", EVERY_FACTORY, ids=lambda f: f.__name__)
def test_legal_cut_keeps_contract_invariants_and_determinism(factory) -> None:
    inp = factory()
    result = cut(inp, LEGAL)
    assert_contract_invariants(inp, result, LEGAL)
    assert _canonical(result) == _canonical(cut(inp, LEGAL))


@pytest.mark.parametrize(
    "abbreviation",
    ("Rn.", "Az.", "Aufl.", "Ziff.", "Alt.", "Anm.", "i.V.m.", "i. V. m.", "gem.")
    + ("ff.", "a.F.", "a. F.", "n.F.", "n. F.", "Hs.", "Var."),
)
def test_a_legal_abbreviations_are_not_sentence_ends(abbreviation: str) -> None:
    text = f"Der Nachweis nennt {abbreviation} Weitere Belege im selben Satz. Ende."
    span = (text.index(abbreviation), text.index("Weitere"))
    assert not [
        b for b in sentence_boundaries(text, legal=True) if span[0] < b <= span[1]
    ]


def test_a_legal_abbreviations_match_whole_words_only() -> None:
    text = "Das ist der Sachverhalt. Der Begriff. Danach folgt der Zugriff. Ende."
    assert sentence_boundaries(text, legal=True) == sentence_boundaries(text)
    assert len(sentence_boundaries(text, legal=True)) == 4


def test_a_legal_decision_never_splits_a_sentence_after_an_abbreviation() -> None:
    inp = legal_decision_paper()
    after_abbreviation = re.compile(
        r"(?:Rn|Aufl|Ziff|Anm|gem|ff|Hs|Alt|Var|i|n|a)\.\s*$"
    )

    def sentence_ends(config: CutConfig) -> list[str]:
        result = cut(inp, config)
        assert_contract_invariants(inp, result, config)
        return [
            inp.text[: chunk.ranges[-1][1]]
            for chunk in result.chunks
            if "split_at_sentence" in chunk.flags
        ]

    research = sentence_ends(CutConfig(max_tokens=40))
    legal = sentence_ends(CutConfig(max_tokens=40, domain="legal"))
    assert any(after_abbreviation.search(end) for end in research)
    assert legal
    assert not any(after_abbreviation.search(end) for end in legal)


def test_b_nested_numbering_keeps_every_heading_and_restarts() -> None:
    inp = legal_nested_numbering_paper()
    assert len(fuse_outline(inp).headings) < len(LEGAL_OUTLINE_TITLES)
    legal = fuse_outline(inp, legal=True)
    levels = (1, 2, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 1, 2)
    assert [(h.text, h.level) for h in legal.headings] == list(
        zip(LEGAL_OUTLINE_TITLES, levels, strict=True)
    )
    last_body = [c for c in cut(inp, LEGAL).chunks if c.role == "body"][-1]
    assert last_body.heading_path == ("B. Besonderer Teil", "I. Zuständigkeit")


def test_b_decision_keeps_arabic_parts_under_roman_parts() -> None:
    inp = legal_decision_paper()
    research = [h.text for h in fuse_outline(inp).headings]
    assert "1. Zulässigkeit" not in research
    paths = {c.heading_path for c in cut(inp, LEGAL).chunks}
    assert ("II. Rechtliche Würdigung", "1. Zulässigkeit") in paths
    assert ("II. Rechtliche Würdigung", "2. Begründetheit") in paths


def test_c_body_text_continues_across_footnote_units() -> None:
    inp = legal_guideline_footnotes_paper()
    before, first_note, second_note, after = inp.units[1:5]
    body_ranges = ((before.start, before.end), (after.start, after.end))
    research = cut(inp)
    assert not any(chunk.ranges == body_ranges for chunk in research.chunks)
    legal = cut(inp, LEGAL)
    joined = [c for c in legal.chunks if "joined_across_footnote" in c.flags]
    assert [(c.ranges, c.pages) for c in joined] == [(body_ranges, (0, 1))]
    assert [c.ranges for c in legal.chunks if c.role == "footnote"] == [
        ((first_note.start, first_note.end),),
        ((second_note.start, second_note.end),),
    ]


def _cells_without_first_cell(result: CutResult) -> int:
    orphans = 0
    for chunk in result.chunks:
        cells = re.findall(r"Row (\d+), column (\d+)", chunk.text or "")
        firsts = {row for row, column in cells if column == "1"}
        orphans += sum(row not in firsts for row, _ in cells)
    return orphans


def test_d_table_parts_keep_each_cell_with_its_row_first_cell() -> None:
    inp = legal_case_table_paper()
    assert _cells_without_first_cell(cut(inp, CutConfig(max_tokens=80))) > 0
    config = CutConfig(max_tokens=80, domain="legal")
    result = cut(inp, config)
    assert_contract_invariants(inp, result, config)
    parts = [chunk.text for chunk in result.chunks if chunk.text is not None]
    assert len(parts) == 4  # caption with header row, then one part per case row
    assert all(count_tokens(part) <= 80 for part in parts)
    assert _cells_without_first_cell(result) == 0


def test_d_over_long_row_repeats_its_first_cell_in_every_part() -> None:
    first = "Table 1. Row 2, column 1: VI ZR 101/20"
    cells = [f"Table 1. Row 2, column {c}: " + "Satz " * 20 for c in range(2, 5)]
    parts = split_table_rows("\n".join([first, *cells]), max_tokens=60)
    assert parts == tuple(f"{first}\n{cell}" for cell in cells)
