"""Prefix-routed action families — the one arm ``_dispatch_action`` shares among them.

``_dispatch_action`` sits exactly at the complexity gate (cc 20), so a family that one
sibling module dispatches together enters through this table instead of a new arm;
``_action_log_extra`` reads the same table for its static log fields.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from core.telegram_client._broadcast import broadcast_log_extra, dispatch_broadcast_action
from core.telegram_client._channels import _channel_log_extra, _dispatch_channel_action
from core.telegram_client._comment_edit import dispatch_edit_comment, edit_comment_log_extra
from core.telegram_client._masstagging import dispatch_masstag_action, masstag_log_extra
from core.telegram_client._outreach import dispatch_outreach_action, outreach_log_extra
from core.telegram_client._warm_dispatch import dispatch_warming_action, warm_log_extra

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from telethon import TelegramClient

    from core.telegram_client._action_results import _DispatchResult
    from schemas.telegram_actions import TelegramAction


class _Family(NamedTuple):
    dispatch: Callable[[TelegramClient, TelegramAction], Awaitable[_DispatchResult]]
    log_extra: Callable[[TelegramAction], dict[str, object]]


_FAMILIES: dict[str, _Family] = {
    "channel_": _Family(_dispatch_channel_action, _channel_log_extra),
    "warm_": _Family(dispatch_warming_action, warm_log_extra),
    "broadcast_": _Family(dispatch_broadcast_action, broadcast_log_extra),
    "masstag_": _Family(dispatch_masstag_action, masstag_log_extra),
    "outreach_": _Family(dispatch_outreach_action, outreach_log_extra),
    # A family of one, named whole: ``_dispatch_action`` has no arm left to give it.
    "edit_comment": _Family(dispatch_edit_comment, edit_comment_log_extra),
}


def prefix_family(action_type: str) -> _Family | None:
    return next((f for prefix, f in _FAMILIES.items() if action_type.startswith(prefix)), None)
