"""Sentence splits and playback-position mapping for the desktop reader."""

from __future__ import annotations

from latin_reader_desktop.sentences import (
    qstring_index_to_python,
    python_index_to_qstring,
    sentence_index_at,
    shift_anchor,
    split_sentences,
)


def _texts(source: str) -> list[str]:
    return [sentence.text for sentence in split_sentences(source)]


def test_period_question_exclamation_and_semicolon_split() -> None:
    source = "Canō. Quid est? Vēnit! Abiit; rediit."
    assert _texts(source) == ["Canō.", "Quid est?", "Vēnit!", "Abiit;", "rediit."]


def test_macrons_stay_in_the_sentence_text() -> None:
    source = "Arma virumque canō. Trōiae quī prīmus ab ōrīs."
    sentences = split_sentences(source)
    assert sentences[0].text == "Arma virumque canō."
    assert sentences[1].text == "Trōiae quī prīmus ab ōrīs."
    assert source[sentences[0].start : sentences[0].end] == sentences[0].text
    assert source[sentences[1].start : sentences[1].end] == sentences[1].text


def test_line_breaks_are_sentences_and_blank_lines_are_skipped() -> None:
    source = "LIBER I\n\nArma virumque canō.\nTrōiae quī prīmus ab ōrīs\n"
    assert _texts(source) == [
        "LIBER I",
        "Arma virumque canō.",
        "Trōiae quī prīmus ab ōrīs",
    ]


def test_roman_name_and_etc_do_not_split_a_line() -> None:
    assert _texts("M. Tullius Cicerō dīxit. Vēnit.") == [
        "M. Tullius Cicerō dīxit.",
        "Vēnit.",
    ]
    assert _texts("Cn. Pompeius magnus erat.") == ["Cn. Pompeius magnus erat."]
    assert _texts("Vēnit etc. deinde abiit.") == ["Vēnit etc. deinde abiit."]


def test_abbreviation_at_end_of_line_still_ends_the_sentence() -> None:
    assert _texts("Vēnit etc.\nDeinde abiit.") == ["Vēnit etc.", "Deinde abiit."]


def test_numbered_item_stays_with_the_line_and_decimals_stay_intact() -> None:
    assert _texts("1. Arma virumque canō.") == ["1. Arma virumque canō."]
    assert _texts("1.\nArma virumque canō.") == ["1.", "Arma virumque canō."]
    assert _texts("Annō 3.14 vēnit.") == ["Annō 3.14 vēnit."]


def test_ellipsis_and_closing_quote_belong_to_the_sentence() -> None:
    assert _texts('Dixit "Veni." Deinde abiit.') == ['Dixit "Veni."', "Deinde abiit."]
    assert _texts("Vēnit… Deinde abiit.") == ["Vēnit…", "Deinde abiit."]
    assert _texts("Vēnit... Deinde abiit.") == ["Vēnit...", "Deinde abiit."]


def test_empty_and_whitespace_have_no_sentences() -> None:
    assert split_sentences("") == []
    assert split_sentences(" \n\t") == []
    assert sentence_index_at([], 0) == 0


def test_click_position_maps_to_the_sentence_and_the_gap_belongs_to_the_next() -> None:
    source = "Aaa. Bbb. Ccc."
    sentences = split_sentences(source)
    assert sentence_index_at(sentences, 0) == 0
    assert sentence_index_at(sentences, source.index(".")) == 0
    gap = source.index(" ") 
    assert sentence_index_at(sentences, gap) == 1
    assert sentence_index_at(sentences, source.index("Ccc")) == 2
    assert sentence_index_at(sentences, len(source) + 5) == 2


def test_shift_anchor_tracks_an_insertion_before_the_sentence() -> None:
    old = "Aaa. Bbb."
    new = "XAaa. Bbb."
    anchor = old.index("B")
    assert shift_anchor(old, new, anchor) == new.index("B")


def test_shift_anchor_stays_put_when_the_edit_is_after_it() -> None:
    old = "Aaa. Bbb."
    new = "Aaa. Bbb. Extra."
    anchor = old.index("A")
    assert shift_anchor(old, new, anchor) == 0


def test_shift_anchor_lands_at_the_replacement_when_the_character_is_deleted() -> None:
    old = "Aaa. Bbb."
    new = "Aaa. bb."
    anchor = old.index("B")
    assert shift_anchor(old, new, anchor) == new.index("b")


def test_qstring_indexes_match_python_for_macrons() -> None:
    text = "canō"
    assert python_index_to_qstring(text, 0) == 0
    assert python_index_to_qstring(text, len(text)) == len(text)
    assert qstring_index_to_python(text, 3) == 3


def test_qstring_indexes_count_a_non_bmp_character_as_two_units() -> None:
    text = "ā😀x"
    assert python_index_to_qstring(text, 1) == 1
    assert python_index_to_qstring(text, 2) == 3
    assert python_index_to_qstring(text, 3) == 4
    assert qstring_index_to_python(text, 3) == 2
    assert qstring_index_to_python(text, 2) == 1
