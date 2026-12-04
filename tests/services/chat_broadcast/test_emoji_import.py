"""Premium emoji import: a post link in, the post's text with ``<tg-emoji>`` tags out."""

from __future__ import annotations

import pytest

from core.telegram_client import TelegramAccountNotFoundError, TelegramReadError
from schemas.chat_broadcast import ChatBroadcastEmojiImportRequest
from schemas.telegram_actions_broadcast import BroadcastCustomEmoji, MessageCustomEmojiResult
from services import chat_broadcast as service
from services.chat_broadcast import _seams
from services.chat_broadcast._errors import ChatBroadcastInvalidError
from tests.services.chat_broadcast.fakes import seed


def _reads(monkeypatch: pytest.MonkeyPatch, answer: object) -> list[tuple[str, str, int]]:
    asked: list[tuple[str, str, int]] = []

    async def read(account_id: str, channel: str, message_id: int) -> MessageCustomEmojiResult:
        asked.append((account_id, channel, message_id))
        if isinstance(answer, Exception):
            raise answer
        assert isinstance(answer, MessageCustomEmojiResult)
        return answer

    monkeypatch.setattr(_seams, "read_message_custom_emoji", read)
    return asked


def _request(link: str, account_id: str = "a1") -> ChatBroadcastEmojiImportRequest:
    return ChatBroadcastEmojiImportRequest(link=link, account_id=account_id)


@pytest.mark.asyncio
async def test_a_post_with_emoji_comes_back_tagged_and_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed()
    asked = _reads(
        monkeypatch,
        MessageCustomEmojiResult(
            text="Hi 🔥 and 👍",
            custom_emoji=[
                BroadcastCustomEmoji(offset=3, length=2, document_id=11),
                BroadcastCustomEmoji(offset=10, length=2, document_id=22),
            ],
        ),
    )

    result = await service.import_custom_emoji(_request("https://t.me/chan/42"))

    assert result.text == (
        'Hi <tg-emoji emoji-id="11">🔥</tg-emoji> and <tg-emoji emoji-id="22">👍</tg-emoji>'
    )
    assert result.count == 2
    assert asked == [("a1", "chan", 42)]


@pytest.mark.asyncio
async def test_a_private_chat_link_reads_the_raw_chat_id(monkeypatch: pytest.MonkeyPatch) -> None:
    await seed()
    asked = _reads(monkeypatch, MessageCustomEmojiResult(text="x"))

    await service.import_custom_emoji(_request("t.me/c/123456/9"))

    assert asked == [("a1", "123456", 9)]


@pytest.mark.asyncio
async def test_a_post_without_emoji_still_returns_its_text_with_count_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed()
    _reads(monkeypatch, MessageCustomEmojiResult(text="just text"))

    result = await service.import_custom_emoji(_request("t.me/chan/1"))

    assert (result.text, result.count) == ("just text", 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("link", ["t.me/chan", "not a link", "t.me/c/1", "https://example.com/a/1"])
async def test_a_link_that_names_no_message_is_refused_before_any_read(
    monkeypatch: pytest.MonkeyPatch, link: str
) -> None:
    await seed()
    asked = _reads(monkeypatch, MessageCustomEmojiResult(text="x"))

    with pytest.raises(ChatBroadcastInvalidError, match="invalid_post_link"):
        await service.import_custom_emoji(_request(link))

    assert asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (TelegramReadError("chat_not_found"), "post_unavailable"),
        (TelegramReadError("RPC: ChannelPrivateError"), "post_unavailable"),
        (TelegramReadError("RPC: BadRequestError"), "account_unavailable"),
        (TelegramReadError("RPC: AuthKeyUnregisteredError"), "account_unavailable"),
        (TelegramReadError("unavailable: X", kind="unavailable"), "account_unavailable"),
        (TelegramReadError("FloodWait(9s)", kind="flood_wait", seconds=9), "post_flood_wait"),
        (TelegramAccountNotFoundError("gone"), "account_not_found"),
    ],
)
async def test_a_failed_read_maps_to_a_stable_code(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, code: str
) -> None:
    await seed()
    _reads(monkeypatch, failure)

    with pytest.raises(ChatBroadcastInvalidError, match=code):
        await service.import_custom_emoji(_request("t.me/chan/1"))


@pytest.mark.asyncio
async def test_text_that_would_not_fit_the_stored_cap_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed()
    _reads(monkeypatch, MessageCustomEmojiResult(text="x" * 12289))

    with pytest.raises(ChatBroadcastInvalidError, match="text_too_long"):
        await service.import_custom_emoji(_request("t.me/chan/1"))


@pytest.mark.asyncio
async def test_a_literal_tag_in_the_post_is_defused_and_not_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed()
    literal = '<tg-emoji emoji-id="9">'
    text = f"{literal}🔥</tg-emoji> 👍"
    start = text.encode("utf-16-le").index("👍".encode("utf-16-le")) // 2
    _reads(
        monkeypatch,
        MessageCustomEmojiResult(
            text=text, custom_emoji=[BroadcastCustomEmoji(offset=start, length=2, document_id=5)]
        ),
    )

    result = await service.import_custom_emoji(_request("t.me/chan/1"))

    # Only the real span is a tag; the typed one lost its angle brackets (one unit each,
    # so the span's offset still lands on the emoji).
    assert result.count == 1
    assert (
        result.text == '‹tg-emoji emoji-id="9"›🔥‹/tg-emoji› <tg-emoji emoji-id="5">👍</tg-emoji>'
    )
