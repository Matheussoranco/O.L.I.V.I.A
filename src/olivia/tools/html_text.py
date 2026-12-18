
from __future__ import annotations

import html
import re

_DROPPED_ELEMENTS = ("nav", "footer")
"""Ordinary elements whose whole content is chrome rather than text."""

_TEXT_ELEMENTS = frozenset(("textarea", "title"))
_TEXT_END = {
    name: re.compile(rf"</{name}(?=[\s/>])", re.IGNORECASE)
    for name in ("script", "style", "textarea", "title")
}
"""Only the matching end tag is markup inside these elements."""

_TAG_NAME = re.compile(r"[A-Za-z][^\s/>]*")
_TAG_DELIMITER = re.compile(r"[>=]")
_SPACE = re.compile(r"\s*")
_LT_RUN = re.compile(r"<+")
_LONG_DECIMAL_REF = re.compile(r"&#([0-9]{8,})")


def _bounded_ref(match: re.Match[str]) -> str:
    digits = match.group(1).lstrip("0") or "0"
    return "�" if len(digits) > 7 else f"&#{digits}"


def _decode_references(text: str) -> str:
    return html.unescape(_LONG_DECIMAL_REF.sub(_bounded_ref, text))


def _end_of_start_tag(markup: str, pos: int) -> int:
    while found := _TAG_DELIMITER.search(markup, pos):
        if found.group() == ">":
            return found.start()
        value = _SPACE.match(markup, found.end()).end()  # type: ignore[union-attr]
        quote = markup[value : value + 1]
        if quote in ('"', "'"):
            closing = markup.find(quote, value + 1)
            if closing == -1:
                return -1
            pos = closing + 1
        else:
            pos = value
    return -1


def html_to_text(markup: str) -> str:
    parts: list[str] = []
    open_dropped = dict.fromkeys(_DROPPED_ELEMENTS, 0)

    def visible() -> bool:
        return not any(open_dropped.values())

    def emit(chunk: str) -> None:
        if chunk and visible():
            parts.append(_decode_references(chunk) if "&" in chunk else chunk)

    def separate() -> None:
        if visible():
            parts.append(" ")

    pos, end = 0, len(markup)
    while pos < end:
        start = markup.find("<", pos)
        if start == -1:
            emit(markup[pos:])
            break
        emit(markup[pos:start])
        marker = markup[start + 1 : start + 2]

        if markup.startswith("<!--", start):
            closing = markup.find("-->", start + 2)
            if closing == -1:
                break
            pos = closing + 3
        elif marker in ("!", "?", "/"):
            closing = markup.find(">", start + 2)
            if closing == -1:
                break
            name = _TAG_NAME.match(markup, start + 2) if marker == "/" else None
            separate()
            if name and open_dropped.get(name.group().lower()):
                open_dropped[name.group().lower()] -= 1
                separate()
            pos = closing + 1
        elif name := _TAG_NAME.match(markup, start + 1):
            closing = _end_of_start_tag(markup, name.end())
            if closing == -1:
                break
            tag = name.group().lower()
            slash = closing - 1
            self_closing = markup[slash] == "/" and (
                slash == name.end() or markup[slash - 1] in " \t\r\n\f\"'"
            )
            separate()
            pos = closing + 1
            if self_closing:
                continue
            if tag in open_dropped:
                open_dropped[tag] += 1
            elif tag in _TEXT_END:
                found = _TEXT_END[tag].search(markup, pos)
                closing = markup.find(">", found.end()) if found else -1
                if tag in _TEXT_ELEMENTS:
                    emit(markup[pos : found.start()] if found and closing >= 0 else markup[pos:])
                    separate()
                if closing == -1:
                    break
                pos = closing + 1
        else:
            run_end = _LT_RUN.match(markup, start).end()  # type: ignore[union-attr]
            after = max(start + 1, run_end - 1)
            emit(markup[start:after])
            pos = after

    return "".join(parts)
