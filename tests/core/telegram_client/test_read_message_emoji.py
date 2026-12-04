"""``read_message_custom_emoji``: a message's text with only its Premium-emoji spans."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from telethon import errors
from telethon.tl.types import (
    MessageEntityBold,
    MessageEntityCustomEmoji,
    MessageEntityUrl,
)

from core.telegram_client import (
    TelegramAccountNotFoundError,
    TelegramReadError,
    read_message_custom_emoji,
)
from schemas.telegram_actions_broadcast import BroadcastCustomEmoji
from tests.core.telegram_client.helpers import patch_read_client as _patch_client


class _Client:
    def __init__(self, answer: object) -> None:
        self.answer = answer
        self.asked: list[tuple[object, object]] = []

    async def get_messages(self, peer: object, *, ids: object) -> object:
        self.asked.append((peer, ids))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _message(text: str | None, entities: list[object] | None) -> SimpleNamespace:
    return SimpleNamespace(message=text, entities=entities)


@pytest.mark.asyncio
async def test_only_custom_emoji_entities_come_back_with_their_spans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client(
        _message(
            "Hi 🔥 and 👍 http://x.io",
            [
                MessageEntityBold(offset=0, length=2),
                MessageEntityCustomEmoji(offset=3, length=2, document_id=11),
                MessageEntityUrl(offset=11, length=11),
                MessageEntityCustomEmoji(offset=10, length=2, document_id=22),
            ],
        )
    )
    _patch_client(monkeypatch, client)

    result = await read_message_custom_emoji("acc-1", "channel", 5)

    assert result.text == "Hi 🔥 and 👍 http://x.io"
    assert result.custom_emoji == [
        BroadcastCustomEmoji(offset=3, length=2, document_id=11),
        BroadcastCustomEmoji(offset=10, length=2, document_id=22),
    ]
    assert client.asked == [("channel", 5)]


@pytest.mark.asyncio
@pytest.mark.parametrize("entities", [None, []])
async def test_a_message_without_entities_has_no_emoji(
    monkeypatch: pytest.MonkeyPatch, entities: list[object] | None
) -> None:
    _patch_client(monkeypatch, _Client(_message("plain", entities)))

    result = await read_message_custom_emoji("acc-1", "channel", 5)

    assert (result.text, result.custom_emoji) == ("plain", [])


@pytest.mark.asyncio
async def test_a_media_message_without_a_caption_reads_as_empty_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_client(monkeypatch, _Client(_message(None, None)))

    result = await read_message_custom_emoji("acc-1", "channel", 5)

    assert result.text == ""


@pytest.mark.asyncio
async def test_a_private_chat_reference_is_read_as_a_raw_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client(_message("x", None))
    _patch_client(monkeypatch, client)

    await read_message_custom_emoji("acc-1", "123456", 7)

    assert client.asked == [(123456, 7)]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [None, ValueError("Could not find the input entity")])
async def test_a_missing_message_or_unreachable_chat_is_chat_not_found(
    monkeypatch: pytest.MonkeyPatch, answer: object
) -> None:
    _patch_client(monkeypatch, _Client(answer))

    with pytest.raises(TelegramReadError, match="chat_not_found"):
        await read_message_custom_emoji("acc-1", "channel", 5)


@pytest.mark.asyncio
async def test_a_flood_wait_keeps_its_kind_and_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_client(monkeypatch, _Client(errors.FloodWaitError(request=None, capture=30)))

    with pytest.raises(TelegramReadError) as caught:
        await read_message_custom_emoji("acc-1", "channel", 5)

    assert (caught.value.kind, caught.value.seconds) == ("flood_wait", 30)


@pytest.mark.asyncio
async def test_an_unknown_account_raises_account_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_fetch(_account_id: str) -> None:
        return None

    monkeypatch.setattr("core.telegram_client._read.fetch_account", fake_fetch)

    with pytest.raises(TelegramAccountNotFoundError):
        await read_message_custom_emoji("ghost", "channel", 5)
