"""Read one message's text and its Premium (custom) emoji, for the chat-broadcast importer.

A direct gateway function rather than a ``TelegramReadAction`` (the action union has no room
left, and nothing here is an operator-visible, loggable read): the operator pastes a link to
a post that carries Premium emoji and gets its text back with the emoji spans. It rides
:func:`core.telegram_client._read.read_on_client`, so the account lookup, the pooled client
and the flood / RPC / pool error translation are the ones every other read has. Read-only:
it never touches a running campaign. The message text is never logged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from telethon.tl.types import MessageEntityCustomEmoji

from core.telegram_client._channels import ChannelGatewayError
from core.telegram_client._read import read_on_client
from core.telegram_client._read_chat import peer_reference
from schemas.telegram_actions_broadcast import BroadcastCustomEmoji, MessageCustomEmojiResult

if TYPE_CHECKING:
    from telethon import TelegramClient

# One stable code for every shape of "this account cannot see that message": an unknown
# chat, a chat it is not in, a message that is gone (same word as ``_read_chat``).
_NOT_FOUND = "chat_not_found"


async def read_message_custom_emoji(
    account_id: str, channel: str, message_id: int
) -> MessageCustomEmojiResult:
    """The text of ``channel``'s message ``message_id`` and its custom-emoji spans.

    ``channel`` is as ``core.channel_tokens.parse_message_link`` returns it: a username, or
    the all-digit raw id of a private chat. Raises ``TelegramReadError`` (flood wait, RPC,
    pool, or ``chat_not_found`` for an unreachable chat or a missing message) and
    ``TelegramAccountNotFoundError``.
    """

    async def _read(client: TelegramClient) -> MessageCustomEmojiResult:
        try:
            message = await client.get_messages(peer_reference(channel), ids=message_id)
        except ValueError as exc:
            raise ChannelGatewayError(_NOT_FOUND) from exc
        if message is None:
            raise ChannelGatewayError(_NOT_FOUND)
        entities = getattr(message, "entities", None) or []
        return MessageCustomEmojiResult(
            text=str(getattr(message, "message", None) or ""),
            custom_emoji=[
                BroadcastCustomEmoji(
                    offset=entity.offset, length=entity.length, document_id=entity.document_id
                )
                for entity in entities
                if isinstance(entity, MessageEntityCustomEmoji)
                and entity.length > 0
                and entity.document_id > 0
            ],
        )

    return await read_on_client(account_id, _read)
