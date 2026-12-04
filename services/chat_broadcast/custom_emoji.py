"""Premium (custom) emoji inside a chat-broadcast text: the one tag format and its maths.

An operator writes ``<tg-emoji emoji-id="5368324170671202286">👍</tg-emoji>`` (the Bot
API HTML form) where a Telegram Premium emoji should go; the fallback between the tags is
the plain emoji a non-Premium sender, or a client that cannot show it, falls back to.
Telegram wants the text WITHOUT the tags and the emoji as ``MessageEntityCustomEmoji``
spans in UTF-16 code units, which is what :func:`strip_tags` produces and
:func:`to_tagged` turns back. Pure: no I/O.

"Plain text" is the text with every tag replaced by its fallback; every Telegram length
limit and every other length the code reasons about applies to it.
"""

from __future__ import annotations

import re
from typing import Final

from schemas.telegram_actions_broadcast import BroadcastCustomEmoji

# Telegram's ceiling on custom emoji in one message.
MAX_CUSTOM_EMOJI: Final = 100
_MAX_ID: Final = 2**63 - 1
# The tag grammar, written identically in the SPA (``customEmoji.ts``): an ASCII id and a
# fallback of 1..16 code points that is not markup, holds no ``{`` ``}`` ``|`` (a variable
# or spintax there would be rendered into the tag and break it) and no whitespace or control
# character (ZWJ and variation selectors stay allowed: emoji are built from them).
_FALLBACK: Final = (
    r"[^<>{}|\x00-\x20\x7f-\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]{1,16}"
)
_TAG_RE: Final = re.compile(rf'<tg-emoji emoji-id="([0-9]{{1,19}})">({_FALLBACK})</tg-emoji>')
_FALLBACK_RE: Final = re.compile(_FALLBACK)
_TAG_MARKER_RE: Final = re.compile(r"</?tg-emoji", re.IGNORECASE | re.ASCII)
_LEFT: Final = chr(0x2039)
_RIGHT: Final = chr(0x203A)
_OPEN_RE: Final = re.compile(r"<tg-emoji", re.IGNORECASE | re.ASCII)


def _utf16_len(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _valid_id(document_id: int) -> bool:
    return 0 < document_id <= _MAX_ID


def strip_tags(text: str) -> tuple[str, list[BroadcastCustomEmoji]]:
    """The plain text and one span per well-formed tag, in text order (UTF-16 units)."""
    parts: list[str] = []
    spans: list[BroadcastCustomEmoji] = []
    offset = 0
    last = 0
    for match in _TAG_RE.finditer(text):
        document_id, fallback = int(match.group(1)), match.group(2)
        if not _valid_id(document_id):
            continue
        before = text[last : match.start()]
        parts.extend((before, fallback))
        offset += _utf16_len(before)
        length = _utf16_len(fallback)
        spans.append(BroadcastCustomEmoji(offset=offset, length=length, document_id=document_id))
        offset += length
        last = match.end()
    parts.append(text[last:])
    return "".join(parts), spans


def plain_text(text: str) -> str:
    return strip_tags(text)[0]


def tag_pairs(text: str) -> list[tuple[int, str]]:
    """``(document id, fallback)`` of every well-formed tag, in text order (repeats kept)."""
    return [
        (int(match.group(1)), match.group(2))
        for match in _TAG_RE.finditer(text)
        if _valid_id(int(match.group(1)))
    ]


def neutralize(value: str) -> str:
    """Defuse a ``<tg-emoji`` / ``</tg-emoji`` in text that is not the operator's.

    A chat title or a post may carry one; left alone it could pair with the operator's own
    tag around it. Only then the angle brackets become single guillemets: one BMP code unit
    for one, so UTF-16 offsets into the text stay valid. Ordinary ``<`` stays as it is.
    """
    if _TAG_MARKER_RE.search(value) is None:
        return value
    return value.replace("<", _LEFT).replace(">", _RIGHT)


def count(text: str) -> int:
    return len(strip_tags(text)[1])


def malformed(text: str) -> bool:
    """Some ``<tg-emoji`` that is not part of a whole, well-formed tag."""
    return len(_OPEN_RE.findall(text)) > count(text)


def to_tagged(text: str, spans: list[BroadcastCustomEmoji]) -> str:
    """The inverse of :func:`strip_tags`: wrap each span's substring in a tag.

    A span that cannot be a tag is left as plain text: empty or past the end, splitting a
    surrogate pair, a substring that is not a valid fallback (markup, whitespace or control
    characters, over 16 characters), a document id out of range, or one that overlaps an
    earlier span.
    """
    raw = text.encode("utf-16-le")
    parts: list[str] = []
    cursor = 0  # in UTF-16 units
    for span in sorted(spans, key=lambda item: item.offset):
        start, end = span.offset, span.offset + span.length
        if start < cursor or end * 2 > len(raw) or not _valid_id(span.document_id):
            continue
        try:
            before = raw[cursor * 2 : start * 2].decode("utf-16-le")
            inner = raw[start * 2 : end * 2].decode("utf-16-le")
        except UnicodeDecodeError:
            continue
        if _FALLBACK_RE.fullmatch(inner) is None:
            continue
        parts.extend((before, f'<tg-emoji emoji-id="{span.document_id}">{inner}</tg-emoji>'))
        cursor = end
    parts.append(raw[cursor * 2 :].decode("utf-16-le"))
    return "".join(parts)
