"""Comment edit dispatch: replace the text of a comment the account already wrote.

Enters through ``_action_families`` (one table row). Classification stays in
``execute``: every Telethon refusal but the one below reaches its ladder and comes back
as a typed ``ActionResult`` carrying the error class name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from telethon import errors

from core.channel_tokens import loggable_ref
from core.telegram_client._action_results import _DispatchResult
from core.telegram_client._read_comments import _resolve_linked_group_entity
from schemas.telegram_actions_comments import EditComment

if TYPE_CHECKING:
    from telethon import TelegramClient

    from schemas.telegram_actions import TelegramAction


async def dispatch_edit_comment(client: TelegramClient, action: TelegramAction) -> _DispatchResult:
    """Edit one comment in the channel's linked discussion group."""
    if not isinstance(action, EditComment):  # pragma: no cover - the family table routes one type
        msg = f"Unsupported comment-edit action_type: {action.action_type}"
        raise TypeError(msg)
    # Comments live in the linked group, not on the broadcast channel, so the id means
    # nothing against ``action.channel`` itself — the same resolution the deletion check uses.
    entity = await _resolve_linked_group_entity(client, action.channel)
    if entity is None:
        # ``ValueError`` so the executor reports a refused write, as the reply path does.
        msg = f"No linked discussion group to edit a comment in for {action.channel!r}"
        raise ValueError(msg)
    try:
        await client.edit_message(entity, action.message_id, action.text)  # ty: ignore[invalid-argument-type]
    except errors.MessageNotModifiedError:
        # The message already reads this way: an earlier attempt landed and only its
        # answer was lost. That is the outcome the caller asked for.
        return _DispatchResult(message_id=action.message_id, log_extra={"unchanged": True})
    return _DispatchResult(message_id=action.message_id)


def edit_comment_log_extra(action: TelegramAction) -> dict[str, object]:
    """Where the edit went — never the text, which is content."""
    if not isinstance(action, EditComment):  # pragma: no cover - the family table routes one type
        return {}
    return {"channel": loggable_ref(action.channel), "message_id": action.message_id}
