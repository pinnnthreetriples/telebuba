"""The Premium emoji tag: plain text, UTF-16 spans, the inverse, and what counts as broken."""

from __future__ import annotations

import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schemas.telegram_actions_broadcast import BroadcastCustomEmoji
from services.chat_broadcast import custom_emoji as ce
from services.chat_broadcast.links import render

_ASTRAL = ["🔥", "👍🏽", "🇺🇦", "👨‍👩‍👧", "😀", "❤️"]


def _tag(document_id: int, fallback: str) -> str:
    return f'<tg-emoji emoji-id="{document_id}">{fallback}</tg-emoji>'


def test_strip_tags_gives_plain_text_and_utf16_spans() -> None:
    text = f"Привет 🔥 {_tag(5368324170671202286, '👍')}!{_tag(7, '🇺🇦')}"

    plain, spans = ce.strip_tags(text)

    assert plain == "Привет 🔥 👍!🇺🇦"
    # "Привет " is 7 units, the fire emoji 2, a space 1: the first tag starts at 10.
    assert spans == [
        BroadcastCustomEmoji(offset=10, length=2, document_id=5368324170671202286),
        BroadcastCustomEmoji(offset=13, length=4, document_id=7),
    ]
    assert ce.plain_text(text) == plain
    assert ce.tag_pairs(text) == [(5368324170671202286, "👍"), (7, "🇺🇦")]
    assert ce.count(text) == 2
    assert not ce.malformed(text)


def test_text_without_tags_is_untouched() -> None:
    assert ce.strip_tags("{a|b} {group_title}") == ("{a|b} {group_title}", [])
    assert not ce.malformed("a < b > c")


@pytest.mark.parametrize(
    "text",
    [
        '<tg-emoji emoji-id="1">👍',  # never closed
        '<TG-EMOJI emoji-id="1">👍</tg-emoji>',  # wrong case still counts as a tag attempt
        '<tg-emoji emoji-id="abc">👍</tg-emoji>',  # id not digits
        '<tg-emoji emoji-id="0">👍</tg-emoji>',  # id out of range
        f'<tg-emoji emoji-id="{2**63}">👍</tg-emoji>',
        '<tg-emoji emoji-id="1"> </tg-emoji>',  # blank fallback
        '<tg-emoji emoji-id="١٢٣">👍</tg-emoji>',  # Arabic-Indic digits
        '<tg-emoji emoji-id="１２３">👍</tg-emoji>',  # full-width digits
        '<tg-emoji emoji-id="1">\n</tg-emoji>',
        '<tg-emoji emoji-id="1">\N{NO-BREAK SPACE}</tg-emoji>',
        '<tg-emoji emoji-id="1">\N{ZERO WIDTH NO-BREAK SPACE}</tg-emoji>',  # BOM
        '<tg-emoji emoji-id="1">👍 </tg-emoji>',  # trailing space
        '<tg-emoji emoji-id="1">a\N{LINE SEPARATOR}b</tg-emoji>',
        '<tg-emoji emoji-id="1"></tg-emoji>',  # empty fallback
        f'<tg-emoji emoji-id="1">{"x" * 17}</tg-emoji>',  # fallback too long
        '<tg-emoji emoji-id="1"><b>👍</b></tg-emoji>',  # markup inside
        '<tg-emoji emoji-id="1"><tg-emoji emoji-id="2">👍</tg-emoji></tg-emoji>',  # nested
        '<tg-emoji  emoji-id="1">👍</tg-emoji>',
    ],
)
def test_a_broken_tag_is_malformed_and_goes_literally(text: str) -> None:
    assert ce.malformed(text)
    # Whatever is not a whole tag stays in the plain text as it is.
    assert "<tg-emoji" in ce.plain_text(text).lower()


def test_the_longest_fallback_is_sixteen_characters() -> None:
    assert not ce.malformed(_tag(1, "x" * 16))
    assert ce.count(_tag(1, "x" * 16)) == 1


def test_a_tag_may_sit_inside_a_spintax_option() -> None:
    text = "{" + _tag(5, "🔥") + "|😀}"

    assert ce.count(text) == 1
    assert not ce.malformed(text)


def test_to_tagged_wraps_each_span_by_utf16_units() -> None:
    spans = [
        BroadcastCustomEmoji(offset=3, length=2, document_id=11),
        BroadcastCustomEmoji(offset=0, length=1, document_id=12),
    ]
    assert ce.to_tagged("a🔥b", [BroadcastCustomEmoji(offset=1, length=2, document_id=1)]) == (
        f"a{_tag(1, '🔥')}b"
    )
    assert ce.to_tagged("Ж b🔥!", spans) == f"{_tag(12, 'Ж')} b{_tag(11, '🔥')}!"


@pytest.mark.parametrize(
    "span",
    [
        BroadcastCustomEmoji(offset=1, length=1, document_id=1),  # splits a surrogate pair
        BroadcastCustomEmoji(offset=0, length=9, document_id=1),  # past the end
        BroadcastCustomEmoji(offset=0, length=1, document_id=2**63),  # id out of range
    ],
)
def test_to_tagged_leaves_an_unusable_span_as_plain_text(span: BroadcastCustomEmoji) -> None:
    assert ce.to_tagged("🔥 hi", [span]) == "🔥 hi"


def test_to_tagged_leaves_markup_blank_long_and_overlapping_spans_plain() -> None:
    assert ce.to_tagged("a<b", [BroadcastCustomEmoji(offset=1, length=1, document_id=1)]) == "a<b"
    assert ce.to_tagged("a b", [BroadcastCustomEmoji(offset=1, length=1, document_id=1)]) == "a b"
    long = "x" * 17
    assert ce.to_tagged(long, [BroadcastCustomEmoji(offset=0, length=17, document_id=1)]) == long
    overlapping = [
        BroadcastCustomEmoji(offset=0, length=2, document_id=1),
        BroadcastCustomEmoji(offset=1, length=2, document_id=2),
    ]
    assert ce.to_tagged("🔥🔥", overlapping) == f"{_tag(1, '🔥')}🔥"


_TEXT = st.lists(
    st.one_of(
        st.sampled_from(_ASTRAL),
        st.text(alphabet="абвгдеёж ЯЫ{}|@abc.,!", min_size=0, max_size=6),
    ),
    max_size=12,
)


@given(chunks=_TEXT, data=st.data())
def test_round_trip_and_utf16_offsets(chunks: list[str], data: st.DataObject) -> None:
    """Tag any whole emoji chunks of a text; strip must give the text and spans back."""
    text = "".join(chunks)
    spans: list[BroadcastCustomEmoji] = []
    offset = 0
    for chunk in chunks:
        length = len(chunk.encode("utf-16-le")) // 2
        if chunk in _ASTRAL and data.draw(st.booleans()):
            spans.append(
                BroadcastCustomEmoji(
                    offset=offset, length=length, document_id=data.draw(st.integers(1, 2**63 - 1))
                )
            )
        offset += length

    tagged = ce.to_tagged(text, spans)

    assert ce.strip_tags(tagged) == (text, spans)
    assert not ce.malformed(tagged)
    for span in spans:
        unit = text.encode("utf-16-le")[span.offset * 2 : (span.offset + span.length) * 2]
        assert unit.decode("utf-16-le") in _ASTRAL


_ZWJ = "\N{ZERO WIDTH JOINER}"
_LEFT = "\N{SINGLE LEFT-POINTING ANGLE QUOTATION MARK}"
_RIGHT = "\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"
_FAMILY = f"👨{_ZWJ}👩{_ZWJ}👧"


@pytest.mark.parametrize(
    "fallback", [_FAMILY, "👍🏽", "❤\N{VARIATION SELECTOR-16}", "🇺🇦", "x" * 16]
)
def test_emoji_built_from_joiners_and_selectors_are_a_valid_fallback(fallback: str) -> None:
    text = _tag(1, fallback)

    assert not ce.malformed(text)
    assert ce.plain_text(text) == fallback
    assert ce.tag_pairs(text) == [(1, fallback)]


def test_the_fallback_limit_counts_code_points() -> None:
    assert ce.count(_tag(1, "🔥" * 16)) == 1
    assert ce.malformed(_tag(1, "🔥" * 17))


@pytest.mark.parametrize(
    "inner", ["\n", "\N{NO-BREAK SPACE}", "\N{ZERO WIDTH NO-BREAK SPACE}", "a b", "<", "x" * 17]
)
def test_to_tagged_wraps_only_what_the_grammar_accepts(inner: str) -> None:
    length = len(inner.encode("utf-16-le")) // 2
    span = BroadcastCustomEmoji(offset=0, length=length, document_id=1)

    assert ce.to_tagged(inner, [span]) == inner


def test_to_tagged_wraps_a_joined_emoji() -> None:
    length = len(_FAMILY.encode("utf-16-le")) // 2
    span = BroadcastCustomEmoji(offset=0, length=length, document_id=3)

    assert ce.to_tagged(_FAMILY, [span]) == _tag(3, _FAMILY)


def test_neutralize_defuses_only_a_tag_marker() -> None:
    assert ce.neutralize('<tg-emoji emoji-id="7">x') == f'{_LEFT}tg-emoji emoji-id="7"{_RIGHT}x'
    assert ce.neutralize("</TG-EMOJI>") == f"{_LEFT}/TG-EMOJI{_RIGHT}"
    assert ce.neutralize("I <3 cats > dogs") == "I <3 cats > dogs"


@pytest.mark.parametrize("fallback", ["{group_title}", "{a|b}", "|", "{"])
def test_a_variable_or_spintax_inside_a_tag_is_refused(fallback: str) -> None:
    """Rendered into the tag it would break it and the raw markup would reach the chat."""
    assert ce.malformed(_tag(5, fallback))


def test_a_rendered_variable_cannot_hide_in_a_valid_tag() -> None:
    rng = random.Random(1)  # noqa: S311 - deterministic test choice
    rendered = render(_tag(5, "{group_title}"), title="My Chat", username=None, rng=rng)
    assert ce.strip_tags(rendered)[1] == []
    assert ce.malformed(_tag(5, "{group_title}"))  # so save refuses it first


def test_the_open_marker_folds_ascii_case_only() -> None:
    # Python's IGNORECASE alone would fold the dotted capital I; the SPA does not.
    assert not ce.malformed("<tg-emoj\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}")
