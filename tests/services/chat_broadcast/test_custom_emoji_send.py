"""Premium emoji on the way out: save-time refusals and the spans the chat gets."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from core.repositories import chat_broadcast as repository
from schemas.chat_broadcast import (
    ChatBroadcastMessage,
    ChatBroadcastSettings,
    ChatBroadcastSettingsUpdate,
)
from schemas.telegram_actions_broadcast import BroadcastCustomEmoji, BroadcastSendMessage
from services import chat_broadcast as service
from services.chat_broadcast import _send, custom_emoji
from services.chat_broadcast._errors import ChatBroadcastInvalidError
from tests.services.chat_broadcast.fakes import run_to_end, seed

if TYPE_CHECKING:
    from tests.services.chat_broadcast.fakes import FakeTelegram

_TAG = '<tg-emoji emoji-id="5368324170671202286">👍</tg-emoji>'
_PHOTO = {"media_id": "a" * 64 + ".png", "name": "a.png"}


async def _save(campaign_id: str, message: dict[str, object]) -> None:
    current = await service.load_settings(campaign_id)
    assert current is not None
    values = current.settings.model_dump() | {"messages": [message]}
    await service.save_settings(
        campaign_id,
        ChatBroadcastSettingsUpdate(
            expected_updated_at=current.updated_at,
            name="x",
            account_ids=current.account_ids,
            settings=ChatBroadcastSettings.model_validate(values),
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"text": '<tg-emoji emoji-id="1">👍'}, "invalid_custom_emoji"),
        ({"text": f"{_TAG} <tg-emoji>"}, "invalid_custom_emoji"),
        ({"text": _TAG * 101}, "too_many_custom_emoji"),
        ({"text": "x" * 4097}, "text_too_long"),
        ({"text": "x" * 1025, "photo": _PHOTO}, "caption_too_long"),
        # Tags count as their one emoji: 1024 plain characters is the caption limit.
        ({"text": "x" * 1020 + _TAG * 5, "photo": _PHOTO}, "caption_too_long"),
    ],
)
async def test_save_refuses_broken_or_oversized_text(message: dict[str, object], code: str) -> None:
    campaign_id = await seed()

    with pytest.raises(ChatBroadcastInvalidError, match=code):
        await _save(campaign_id, message)


@pytest.mark.asyncio
async def test_save_takes_a_full_message_with_a_hundred_tags_on_top() -> None:
    campaign_id = await seed()
    text = "x" * (4096 - 100) + _TAG * 100

    await _save(campaign_id, {"text": text})

    saved = await service.load_settings(campaign_id)
    assert saved is not None
    assert saved.settings.messages[0].text == text
    assert len(text) > 4096


@pytest.mark.asyncio
async def test_save_takes_a_caption_whose_plain_text_fits() -> None:
    campaign_id = await seed()

    await _save(campaign_id, {"text": "x" * 1019 + _TAG * 5, "photo": _PHOTO})


@pytest.mark.asyncio
async def test_a_variable_before_a_tag_shifts_its_offset(telegram: FakeTelegram) -> None:
    campaign_id = await seed(
        accounts=("a1",), targets=("@alpha",), messages=(f"Hi {{group_username}} 🔥 {_TAG}!",)
    )

    await run_to_end(campaign_id)

    [sent] = telegram.sent
    assert sent.text == "Hi @alpha 🔥 👍!"
    # "Hi @alpha " is 10 units, the fire emoji 2 and a space 1.
    assert sent.custom_emoji == [(13, 2, 5368324170671202286)]


@pytest.mark.asyncio
async def test_a_spintax_option_with_a_tag_is_picked_whole(telegram: FakeTelegram) -> None:
    other = '<tg-emoji emoji-id="9">🔥</tg-emoji>'
    campaign_id = await seed(
        accounts=("a1",), targets=("@alpha",), messages=(f"A {{{_TAG}|{other}}} B",)
    )

    await run_to_end(campaign_id)

    [sent] = telegram.sent
    assert sent.text in {"A 👍 B", "A 🔥 B"}
    [(offset, length, document_id)] = sent.custom_emoji
    assert (offset, length) == (2, 2)
    assert document_id == (5368324170671202286 if "👍" in sent.text else 9)


@pytest.mark.asyncio
async def test_the_journal_keeps_the_text_the_chat_saw(telegram: FakeTelegram) -> None:
    campaign_id = await seed(accounts=("a1",), targets=("@alpha",), messages=(f"Go {_TAG}",))

    await run_to_end(campaign_id)

    assert telegram.texts() == ["Go 👍"]
    rows = await repository.list_journal(campaign_id)
    assert [row.text for row in rows] == ["Go 👍"]


def test_the_spans_survive_the_no_photo_copy() -> None:
    """``_without_photo`` re-sends ``model_copy(photo=None)``: the spans live on the action."""
    action = BroadcastSendMessage(
        chat="1",
        text="x 👍",
        photo=b"p",
        custom_emoji=[BroadcastCustomEmoji(offset=2, length=2, document_id=1)],
    )

    assert action.model_copy(update={"photo": None}).custom_emoji == action.custom_emoji


@pytest.mark.asyncio
async def test_a_send_never_carries_more_spans_than_the_schema_allows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = "".join(f'<tg-emoji emoji-id="{n}">👍</tg-emoji>' for n in range(1, 106))

    async def compose(*_: object) -> tuple[str, bool]:
        return composed, False

    monkeypatch.setattr(_send._rewrite, "compose", compose)
    ctx = cast("Any", SimpleNamespace(settings=SimpleNamespace(typing=False), photos={}))
    target = cast("Any", SimpleNamespace(peer_id=None, username="alpha", raw="alpha"))

    action, text, _ = await _send._action(ctx, 0, ChatBroadcastMessage(text="x"), target)

    assert isinstance(action, BroadcastSendMessage)
    assert len(action.custom_emoji) == custom_emoji.MAX_CUSTOM_EMOJI
    assert text == "👍" * 105
