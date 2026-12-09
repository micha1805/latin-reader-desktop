"""Split reader text into sentences and map a caret to one of them.

Offsets are Python string indexes into the original text (Unicode code points).
Latin macrons sit in the Basic Multilingual Plane, so those indexes match Qt's
UTF-16 cursor positions. :func:`python_index_to_qstring` covers the rare
non-BMP character anyway.

A sentence ends at ``.``, ``?``, ``!``, ``;``, ``:``, or an ellipsis (``…``
or ``...``). A closing quote or bracket after that mark stays with the
sentence. A blank line (two or more newlines) also ends a sentence, and the
blank line is skipped. A single newline, with any spaces or tabs around it,
is a soft wrap: it stays inside the sentence so the highlight covers every
wrapped line, and :func:`spoken_text` reads it as a space.

A period after a single letter, a number, or a short abbreviation (``M.``,
``etc.``, ``1.``) does not end a sentence when more text follows in the same
paragraph.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

_CLOSERS = frozenset("\"'”’»›)]}")

# Folded (lower case, macrons removed). A single letter is always treated as
# an abbreviation, so Roman praenomina such as M. and P. are not listed here.
_ABBREVIATIONS = frozenset(
    {
        "aed",
        "al",
        "ann",
        "ap",
        "approx",
        "aug",
        "ca",
        "cap",
        "cf",
        "ch",
        "chap",
        "circa",
        "cit",
        "cn",
        "col",
        "cos",
        "coss",
        "dr",
        "ed",
        "eds",
        "esp",
        "etc",
        "ff",
        "fig",
        "fl",
        "frag",
        "fr",
        "gen",
        "gr",
        "ib",
        "ibid",
        "idem",
        "imp",
        "jr",
        "kal",
        "lat",
        "lib",
        "ll",
        "loc",
        "mam",
        "mil",
        "mr",
        "mrs",
        "ms",
        "mss",
        "nb",
        "nn",
        "no",
        "nos",
        "op",
        "phd",
        "pl",
        "pp",
        "prof",
        "qv",
        "repr",
        "rev",
        "sc",
        "scil",
        "scilicet",
        "sec",
        "seq",
        "ser",
        "sex",
        "sp",
        "sq",
        "sr",
        "st",
        "sv",
        "ti",
        "trans",
        "tr",
        "trib",
        "viz",
        "vol",
        "vols",
        "vs",
        "vv",
    }
)


@dataclass(frozen=True, slots=True)
class Sentence:
    """One speakable span. ``start`` is inclusive and ``end`` is exclusive."""

    start: int
    end: int
    text: str


def split_sentences(text: str) -> list[Sentence]:
    """Return the sentences in ``text``, in order.

    ``Sentence.start`` and ``Sentence.end`` are offsets into ``text`` after
    newlines are normalized to ``\\n``. A soft wrap stays inside those offsets.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    sentences: list[Sentence] = []
    length = len(text)
    index = _skip_space(text, 0, length)
    start = index
    while index < length:
        char = text[index]
        if char == "\n":
            if _paragraph_break_at(text, index):
                _emit(text, start, index, sentences)
                index = _skip_space(text, index, length)
                start = index
                continue
            index += 1
            continue
        if char in "?!;:…" or (char == "." and _is_ellipsis(text, index)):
            index = _consume_ellipsis(text, index) if char == "." else index + 1
            index = _consume_closers(text, index, length)
            _emit(text, start, index, sentences)
            index = _skip_space(text, index, length)
            start = index
            continue
        if char == "." and _period_ends_sentence(text, index):
            index = _consume_closers(text, index + 1, length)
            _emit(text, start, index, sentences)
            index = _skip_space(text, index, length)
            start = index
            continue
        index += 1
    _emit(text, start, length, sentences)
    return sentences


def spoken_text(text: str) -> str:
    """The words to synthesize. A soft line break is one space.

    Highlight offsets stay on the original characters. This only changes the
    string sent to the voice.
    """
    return " ".join(text.split())


def sentence_index_at(sentences: list[Sentence], position: int) -> int:
    """Index of the sentence that contains ``position``.

    A position in the whitespace between two sentences belongs to the
    following sentence. Positions past the end belong to the last sentence.
    """
    if not sentences:
        return 0
    if position < 0:
        position = 0
    for index, sentence in enumerate(sentences):
        if position < sentence.end:
            return index
    return len(sentences) - 1


def shift_anchor(old: str, new: str, anchor: int) -> int:
    """Keep a playback anchor on the same character across an edit.

    ``anchor`` is an index into ``old``. The result is an index into ``new``.
    An edit before the anchor shifts it. An edit inside the anchor's character
    leaves the anchor at the start of the replacement.
    """
    if anchor < 0:
        anchor = 0
    if anchor > len(old):
        anchor = len(old)
    if old == new:
        return min(anchor, len(new))

    prefix = 0
    limit = min(len(old), len(new))
    while prefix < limit and old[prefix] == new[prefix]:
        prefix += 1

    suffix = 0
    old_length = len(old)
    new_length = len(new)
    while (
        suffix < old_length - prefix
        and suffix < new_length - prefix
        and old[old_length - 1 - suffix] == new[new_length - 1 - suffix]
    ):
        suffix += 1

    edit_end_in_old = old_length - suffix
    if anchor >= edit_end_in_old:
        updated = anchor + (new_length - old_length)
    elif anchor <= prefix:
        updated = anchor
    else:
        updated = prefix
    if updated < 0:
        return 0
    if updated > new_length:
        return new_length
    return updated


def python_index_to_qstring(text: str, index: int) -> int:
    """Convert a Python index to a Qt UTF-16 cursor position."""
    if index <= 0:
        return 0
    if index > len(text):
        index = len(text)
    return sum(2 if ord(char) > 0xFFFF else 1 for char in text[:index])


def qstring_index_to_python(text: str, qt_index: int) -> int:
    """Convert a Qt UTF-16 cursor position to a Python index.

    A position in the middle of a non-BMP character resolves to that character.
    """
    if qt_index <= 0:
        return 0
    units = 0
    for index, char in enumerate(text):
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > qt_index:
            return index
        units += width
        if units == qt_index:
            return index + 1
    return len(text)


def _skip_space(text: str, index: int, length: int) -> int:
    while index < length and text[index].isspace():
        index += 1
    return index


def _emit(text: str, start: int, end: int, sentences: list[Sentence]) -> None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if start < end:
        sentences.append(Sentence(start, end, text[start:end]))


def _consume_closers(text: str, index: int, length: int) -> int:
    while index < length and text[index] in _CLOSERS:
        index += 1
    return index


def _is_ellipsis(text: str, index: int) -> bool:
    return index + 1 < len(text) and text[index + 1] == "."


def _consume_ellipsis(text: str, index: int) -> int:
    length = len(text)
    while index < length and text[index] == ".":
        index += 1
    return index


def _period_ends_sentence(text: str, index: int) -> bool:
    if _is_decimal(text, index):
        return False
    token = _token_before(text, index)
    if _is_abbreviation_token(token) and _more_text_in_paragraph(text, index + 1):
        return False
    return True


def _is_decimal(text: str, index: int) -> bool:
    return (
        index > 0
        and text[index - 1].isdigit()
        and index + 1 < len(text)
        and text[index + 1].isdigit()
    )


def _token_before(text: str, index: int) -> str:
    end = index
    start = index - 1
    while start >= 0 and (text[start].isalnum() or text[start] in "'’"):
        start -= 1
    return text[start + 1 : end]


def _is_abbreviation_token(token: str) -> bool:
    if not token:
        return False
    if token.isdigit():
        return True
    folded = _fold(token)
    if not folded:
        return False
    return len(folded) == 1 or folded in _ABBREVIATIONS


def _paragraph_break_at(text: str, index: int) -> bool:
    """True when the newline at ``index`` belongs to a blank line.

    Two or more newlines, with only whitespace between them, end a paragraph.
    One newline is a soft wrap.
    """
    if index >= len(text) or text[index] != "\n":
        return False
    newlines = 0
    cursor = index
    length = len(text)
    while cursor < length and text[cursor].isspace():
        if text[cursor] == "\n":
            newlines += 1
            if newlines >= 2:
                return True
        cursor += 1
    return False


def _more_text_in_paragraph(text: str, index: int) -> bool:
    """True when more sentence text follows before a blank line.

    A single newline counts as a space. Closing quotes after the period do
    not count as that text.
    """
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t" or char in _CLOSERS:
            index += 1
            continue
        if char == "\n":
            if _paragraph_break_at(text, index):
                return False
            index += 1
            continue
        return True
    return False


def _fold(token: str) -> str:
    token = token.casefold().replace("æ", "ae").replace("œ", "oe")
    decomposed = unicodedata.normalize("NFD", token)
    return "".join(
        char for char in decomposed if unicodedata.category(char) != "Mn" and char.isalpha()
    )
