"""Turn a document into searchable passages, and a question into a safe search."""

from __future__ import annotations

import codecs
import unicodedata

MAX_FILE_BYTES = 5_000_000
PASSAGE_LENGTH = 800
MAX_QUESTION_LENGTH = 500
MAX_QUESTION_WORDS = 32

MIME_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".markdown": "text/markdown"}

# Left out of a search unless the question has no other words.
_COMMON_WORDS = frozenset(
    "a about an and are as at be by can did do does find for from had has have how i in is it"
    " me my of on or our show tell that the their there they this to was we were what when"
    " where which who why will with you your".split()
)


# The same letter typed on an Arabic, a Persian and an Urdu keyboard.
_ARABIC_TO_PERSIAN = str.maketrans({"\u0643": "\u06a9", "\u064a": "\u06cc", "\u06c1": "\u0647"})
_ARABIC_TO_URDU = str.maketrans({"\u0643": "\u06a9", "\u064a": "\u06cc", "\u0647": "\u06c1"})
_URDU_TO_ARABIC = str.maketrans(
    {"\u06a9": "\u0643", "\u06cc": "\u064a", "\u06c1": "\u0647", "\u06be": "\u0647"}
)
_JOINERS = "\u200c\u200d"  # part of words in Urdu, Persian and Hindi
_UNSPACED = ("CJK", "HIRAGANA", "KATAKANA", "THAI", "LAO", "KHMER", "MYANMAR")


def decode(data: bytes) -> str | None:
    """Read UTF-8, or UTF-16 with its marker. ``None`` means this is not readable text."""
    encoding = "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        return None
    if "\x00" in text:
        return None
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))


def split_passages(text: str) -> list[str]:
    """Cut text into pieces of at most ``PASSAGE_LENGTH``. Joined, they give the text back."""
    passages = []
    start = 0
    while start < len(text):
        end = start + PASSAGE_LENGTH
        if end < len(text):
            end = _good_break(text, start, end)
        passages.append(text[start:end])
        start = end
    return passages


def _good_break(text: str, start: int, end: int) -> int:
    """Prefer a paragraph, then a line, a sentence and a space, in the second half."""
    middle = start + PASSAGE_LENGTH // 2
    for mark in ("\n\n", "\n", ". "):
        found = text.rfind(mark, middle, end)
        if found != -1:
            return found + len(mark)
    for place in range(end, middle, -1):
        if text[place - 1].isspace():  # a tab or a wide space counts too
            return place
    return end


def question_words(question: str) -> list[str]:
    """The words to look for, each as a quoted search phrase.

    Quoting removes the search language, so nothing in a question acts as a command.
    """
    words = _words(question)
    wanted = [w for w in words if w.strip(".,;:!?'\"()").lower() not in _COMMON_WORDS]
    unique = dict.fromkeys(wanted or words)
    return [_phrase(word) for word in list(unique)[:MAX_QUESTION_WORDS]]


def unspaced_words(question: str) -> list[str]:
    """The words of a question that are written without spaces around them."""
    found = [
        w
        for w in _words(question)
        if any(unicodedata.name(c, "").startswith(_UNSPACED) for c in w)
    ]
    return list(dict.fromkeys(found))[:MAX_QUESTION_WORDS]


def _words(question: str) -> list[str]:
    question = unicodedata.normalize("NFC", question[:MAX_QUESTION_LENGTH])
    question = "".join(
        " " if unicodedata.category(c)[0] in "CZ" and c not in _JOINERS else c for c in question
    )
    return [w for w in question.split() if any(unicodedata.category(c)[0] in "LN" for c in w)]


def _phrase(word: str) -> str:
    """A word as a quoted phrase, or a choice between its spellings on three keyboards."""
    tables = (_ARABIC_TO_PERSIAN, _ARABIC_TO_URDU, _URDU_TO_ARABIC)
    spellings = dict.fromkeys([word, *(word.translate(table) for table in tables)])
    phrases = ['"' + spelling.replace('"', '""') + '"' for spelling in spellings]
    return phrases[0] if len(phrases) == 1 else f"({' OR '.join(phrases)})"
