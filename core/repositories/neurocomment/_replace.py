"""Comment auto-replace persistence: the campaign's rule and one comment's replacement.

A replacement is a small ladder on the comment row itself — ``pending`` (scheduled, with
its due time) to ``replaced`` or ``skipped`` — and every write below is conditional on
``pending``, so a terminal row is never moved again and a second caller simply loses.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from sqlalchemy import func, select, update

from core.db import _get_engine, _now_iso
from core.repositories.neurocomment._tables import (
    _neurocomment_campaigns,
    _neurocomment_comments,
)
from schemas.neurocomment import CommentList, CommentRecord

if TYPE_CHECKING:
    from sqlalchemy import ColumnElement

    from schemas.neurocomment import CampaignReplaceRule, ReplaceSkipReason


def _update_campaign_replace_rule(campaign_id: str, rule: CampaignReplaceRule) -> None:
    with _get_engine().begin() as connection:
        connection.execute(
            update(_neurocomment_campaigns)
            .where(_neurocomment_campaigns.c.campaign_id == campaign_id)
            .values(
                replace_enabled=rule.enabled,
                replace_delay_min_minutes=rule.delay_min_minutes,
                replace_delay_max_minutes=rule.delay_max_minutes,
                replace_mode=rule.mode,
                replace_text=rule.text,
                updated_at=_now_iso(),
            ),
        )


async def update_campaign_replace_rule(campaign_id: str, rule: CampaignReplaceRule) -> None:
    """Store a campaign's comment auto-replace rule."""
    await asyncio.to_thread(_update_campaign_replace_rule, campaign_id, rule)


def _is_comment(channel: str, post_id: int) -> ColumnElement[bool]:
    return (_neurocomment_comments.c.channel == channel) & (
        _neurocomment_comments.c.post_id == post_id
    )


def _is_pending(channel: str, post_id: int) -> ColumnElement[bool]:
    return _is_comment(channel, post_id) & (_neurocomment_comments.c.replace_state == "pending")


def _schedule_comment_replace(channel: str, post_id: int, due_at: str) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_neurocomment_comments)
            .where(
                _is_comment(channel, post_id)
                # Only a delivered comment we can address, and only once: a row that
                # already has a state keeps it, whatever it is.
                & (_neurocomment_comments.c.status == "posted")
                & _neurocomment_comments.c.comment_msg_id.is_not(None)
                & _neurocomment_comments.c.replace_state.is_(None),
            )
            .values(
                replace_state="pending",
                replace_due_at=due_at,
                replace_scheduled_at=_now_iso(),
            ),
        )
    return result.rowcount > 0


async def schedule_comment_replace(channel: str, post_id: int, due_at: str) -> bool:
    """Schedule a posted comment's replacement for ``due_at``; ``False`` if it cannot be."""
    return await asyncio.to_thread(_schedule_comment_replace, channel, post_id, due_at)


def _list_due_comment_replacements(now_iso: str, limit: int) -> CommentList:
    statement = (
        select(_neurocomment_comments)
        .where(
            (_neurocomment_comments.c.replace_state == "pending")
            & (_neurocomment_comments.c.replace_due_at <= now_iso),
        )
        # Longest overdue first, so a backlog after a stop drains in the order it built up.
        .order_by(_neurocomment_comments.c.replace_due_at.asc())
        .limit(limit)
    )
    with _get_engine().connect() as connection:
        rows = connection.execute(statement).mappings().all()
    return CommentList(comments=[CommentRecord.model_validate(dict(row)) for row in rows])


async def list_due_comment_replacements(now_iso: str, limit: int) -> CommentList:
    """Pending replacements whose delay has run out, oldest due first."""
    return await asyncio.to_thread(_list_due_comment_replacements, now_iso, limit)


def _begin_comment_replace_attempt(channel: str, post_id: int, text: str) -> str | None:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_neurocomment_comments)
            .where(_is_pending(channel, post_id))
            .values(
                # First writer wins: a retry must send the text the first attempt chose.
                replace_text=func.coalesce(_neurocomment_comments.c.replace_text, text),
            ),
        )
        if result.rowcount == 0:
            return None
        stored = connection.execute(
            select(_neurocomment_comments.c.replace_text).where(_is_comment(channel, post_id)),
        ).scalar_one()
    return str(stored)


async def begin_comment_replace_attempt(channel: str, post_id: int, text: str) -> str | None:
    """Pin the text to send and return it; ``None`` if the row is not pending.

    The text is stored BEFORE the edit goes out and never re-chosen, so an attempt whose
    outcome was lost (a crash, a dropped socket) is retried with the same text — which
    Telegram answers as "not modified" if the first one did land.
    """
    return await asyncio.to_thread(_begin_comment_replace_attempt, channel, post_id, text)


def _defer_comment_replace(channel: str, post_id: int, due_at: str, spent: int) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_neurocomment_comments)
            .where(_is_pending(channel, post_id))
            .values(
                replace_due_at=due_at,
                replace_attempts=_neurocomment_comments.c.replace_attempts + spent,
            ),
        )
    return result.rowcount > 0


async def defer_comment_replace(
    channel: str,
    post_id: int,
    due_at: str,
    *,
    count_attempt: bool = False,
) -> bool:
    """Push a pending replacement's due time out.

    ``count_attempt`` spends one of the row's retries: for an edit Telegram answered
    with a failure, never for a wait (a busy account, a cooldown, a paused campaign).
    """
    return await asyncio.to_thread(
        _defer_comment_replace, channel, post_id, due_at, int(count_attempt)
    )


def _list_unscheduled_comment_replacements(since_iso: str, limit: int) -> CommentList:
    statement = (
        select(_neurocomment_comments)
        .join(
            _neurocomment_campaigns,
            _neurocomment_campaigns.c.campaign_id == _neurocomment_comments.c.campaign_id,
        )
        .where(
            (_neurocomment_comments.c.status == "posted")
            & _neurocomment_comments.c.comment_msg_id.is_not(None)
            & _neurocomment_comments.c.replace_state.is_(None)
            & _neurocomment_comments.c.deleted_at.is_(None)
            & (_neurocomment_comments.c.updated_at >= since_iso)
            & _neurocomment_campaigns.c.replace_enabled,
        )
        .order_by(_neurocomment_comments.c.updated_at.asc())
        .limit(limit)
    )
    with _get_engine().connect() as connection:
        rows = connection.execute(statement).mappings().all()
    return CommentList(comments=[CommentRecord.model_validate(dict(row)) for row in rows])


async def list_unscheduled_comment_replacements(since_iso: str, limit: int) -> CommentList:
    """Recently delivered comments of rule-carrying campaigns that were never scheduled.

    The scheduling write follows the delivery commit, so a locked database or a stop
    between the two leaves a comment with no state; this is how the pass finds it again.
    """
    return await asyncio.to_thread(_list_unscheduled_comment_replacements, since_iso, limit)


def _finish_comment_replace(
    channel: str,
    post_id: int,
    reason: ReplaceSkipReason | None,
) -> bool:
    values: dict[str, object] = (
        {"replace_state": "replaced", "replaced_at": _now_iso()}
        if reason is None
        else {"replace_state": "skipped", "replace_reason": reason}
    )
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_neurocomment_comments).where(_is_pending(channel, post_id)).values(**values),
        )
    return result.rowcount > 0


async def mark_comment_replaced(channel: str, post_id: int) -> bool:
    """Settle a pending replacement as done; ``False`` if it was no longer pending."""
    return await asyncio.to_thread(_finish_comment_replace, channel, post_id, None)


async def mark_comment_replace_skipped(
    channel: str,
    post_id: int,
    reason: ReplaceSkipReason,
) -> bool:
    """Settle a pending replacement as given up; ``False`` if it was no longer pending."""
    return await asyncio.to_thread(_finish_comment_replace, channel, post_id, reason)
