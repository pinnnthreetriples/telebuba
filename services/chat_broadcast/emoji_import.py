"""Premium emoji out of a post: the operator pastes a link, the editor gets tagged text.

Operators cannot type emoji ids by hand. Any account may read the post (the SPA sends one
of the draft's accounts); this is a one-off read that never touches a running campaign.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from core.telegram_client import TelegramAccountNotFoundError, TelegramReadError
from schemas.chat_broadcast import (
    MAX_RAW_TEXT,
    ChatBroadcastEmojiImport,
    ChatBroadcastEmojiImportRequest,
)
from services.chat_broadcast import _seams, custom_emoji
from services.chat_broadcast._errors import (
    ACCOUNT_NOT_FOUND,
    ACCOUNT_UNAVAILABLE,
    INVALID_POST_LINK,
    POST_FLOOD_WAIT,
    POST_UNAVAILABLE,
    TEXT_TOO_LONG,
    ChatBroadcastInvalidError,
)
from services.chat_broadcast.links import parse_post

if TYPE_CHECKING:
    from schemas.chat_broadcast import ChatBroadcastRefusalCode

logger = logging.getLogger(__name__)


# Telethon's answers that mean "that chat or message is not reachable by this account".
_UNREACHABLE: Final = frozenset(
    {
        "chat_not_found",
        "RPC: ChannelPrivateError",
        "RPC: ChannelInvalidError",
        "RPC: ChatInvalidError",
        "RPC: PeerIdInvalidError",
        "RPC: MsgIdInvalidError",
        "RPC: UsernameNotOccupiedError",
        "RPC: UsernameInvalidError",
    }
)


def _refusal(exc: TelegramReadError) -> ChatBroadcastRefusalCode:
    if exc.kind == "flood_wait":
        return POST_FLOOD_WAIT
    if exc.reason in _UNREACHABLE:
        return POST_UNAVAILABLE
    # Session, auth, pool, proxy, timeout: the account is the problem, not the post.
    return ACCOUNT_UNAVAILABLE


async def import_custom_emoji(request: ChatBroadcastEmojiImportRequest) -> ChatBroadcastEmojiImport:
    """The linked message's text with its Premium emoji tagged; zero emoji is still an answer."""
    parsed = parse_post(request.link)
    if parsed is None:
        raise ChatBroadcastInvalidError(INVALID_POST_LINK)
    channel, message_id = parsed
    try:
        read = await _seams.read_message_custom_emoji(request.account_id, channel, message_id)
    except TelegramAccountNotFoundError as exc:
        raise ChatBroadcastInvalidError(ACCOUNT_NOT_FOUND) from exc
    except TelegramReadError as exc:
        # The reason is content-free by contract, but the link is the operator's: not logged.
        logger.warning("premium emoji import failed: %s", exc.reason)
        raise ChatBroadcastInvalidError(_refusal(exc)) from exc
    # A literal tag in the post must not count as, or pair into, a real one; the swap keeps
    # every UTF-16 offset valid (one BMP unit for one).
    tagged = custom_emoji.to_tagged(custom_emoji.neutralize(read.text), read.custom_emoji)
    if len(tagged) > MAX_RAW_TEXT:
        raise ChatBroadcastInvalidError(TEXT_TOO_LONG)
    return ChatBroadcastEmojiImport(text=tagged, count=custom_emoji.count(tagged))
