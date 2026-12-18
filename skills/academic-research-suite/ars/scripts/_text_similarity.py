#!/usr/bin/env python3
from __future__ import annotations

import re
import string
from difflib import SequenceMatcher


_PUNCT_TRANSLATION = str.maketrans({c: " " for c in string.punctuation})

_DOTTED_ACRONYM = re.compile(r"\b(?:[A-Za-z]\.){2,}")


_BACKOFF_SECONDS = 2.0
_MAX_RETRIES = 3


_TITLE_SIMILARITY_THRESHOLD = 0.70


def _normalize_title(s: str) -> str:
    cleaned = s.lower().translate(_PUNCT_TRANSLATION)
    return " ".join(cleaned.split())


def _normalize_title_acronym(s: str) -> str:
    collapsed = _DOTTED_ACRONYM.sub(lambda m: m.group(0).replace(".", ""), s)
    return _normalize_title(collapsed)


_CJK_LO = "一"
_CJK_HI = "鿿"

_CN_WRAPPERS = {
    ("《", "》"), ("「", "」"), ("『", "』"), ("【", "】"),
    ("“", "”"), ("‘", "’"),
}


def _outer_pair_encloses(text: str) -> bool:
    if len(text) < 2 or (text[0], text[-1]) not in _CN_WRAPPERS:
        return False
    opener, closer = text[0], text[-1]
    depth = 0
    for ch in text[1:-1]:
        if ch == opener:
            depth += 1
        elif ch == closer:
            if depth == 0:
                return False
            depth -= 1
    return depth == 0
_CN_TERMINAL_MARKS = "。."
_CN_HAN_ADJACENT_SPACE = re.compile(rf"(?<=[{_CJK_LO}-{_CJK_HI}]) +| +(?=[{_CJK_LO}-{_CJK_HI}])")


def has_cjk(text: str | None) -> bool:
    return any(_CJK_LO <= ch <= _CJK_HI for ch in text or "")


def normalize_cn_title(title: str | None) -> str:
    text = "".join(
        chr(ord(ch) - 0xFEE0) if "！" <= ch <= "～" else " " if ch == "　" else ch
        for ch in (title or "")
    ).strip()

    while text:
        previous = text
        text = text.rstrip(_CN_TERMINAL_MARKS).strip()
        if _outer_pair_encloses(text):
            text = text[1:-1].strip()
        if text == previous:
            break

    text = re.sub(r"\s+", " ", text).strip()
    return _CN_HAN_ADJACENT_SPACE.sub("", text)


def _cjk_titles_match(a: str, b: str) -> bool:
    if not (has_cjk(a) and has_cjk(b)):
        return False
    left, right = normalize_cn_title(a), normalize_cn_title(b)
    return bool(left) and left == right


def _similarity(a: str, b: str) -> float:
    a_base, b_base = _normalize_title(a), _normalize_title(b)
    base = SequenceMatcher(None, a_base, b_base).ratio()
    if _cjk_titles_match(a, b):
        return 1.0
    a_acr, b_acr = _normalize_title_acronym(a), _normalize_title_acronym(b)
    if a_acr == a_base and b_acr == b_base:
        return base
    return max(base, SequenceMatcher(None, a_acr, b_acr).ratio())


def exact_normalized_title(a: str, b: str) -> bool:
    return (
        _normalize_title(a) == _normalize_title(b)
        or _normalize_title_acronym(a) == _normalize_title_acronym(b)
        or _cjk_titles_match(a, b)
    )


_GENERIC_TITLES = frozenset(
    _normalize_title(t)
    for t in (
        "editorial", "guest editorial", "editorial comment", "introduction",
        "preface", "foreword", "letter", "letters", "letter to the editor",
        "letters to the editor", "reply", "comment", "commentary", "response",
        "correspondence", "book review", "book reviews", "review", "news",
        "obituary", "in memoriam", "acknowledgements", "front matter",
        "back matter", "table of contents", "abstracts", "abstract",
        "proceedings", "keynote", "panel discussion", "workshop summary",
        "special issue", "untitled", "note", "notes", "highlights", "errata",
        "erratum", "corrigendum", "addendum", "author correction",
        "publisher correction", "retraction", "expression of concern",
        "short communication", "rapid communication", "brief communication",
        "short report", "brief report", "technical report", "meeting report",
        "conference report", "case report", "case study", "research article",
        "original article", "original research", "short paper", "perspective",
        "perspectives", "viewpoint", "opinion", "discussion", "summary",
        "conclusion", "conclusions", "abstract only", "supplementary material",
    )
)


def generic_title(title: str) -> bool:
    return _normalize_title(title) in _GENERIC_TITLES
