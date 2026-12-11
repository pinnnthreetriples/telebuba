"""Comment auto-replace: a posted comment is later edited into the operator's own text.

The same account makes the edit, once a per-comment delay drawn from the campaign's rule
has run out.

Three moves, all on the comment row itself (``core.repositories.neurocomment._replace``):

* :func:`schedule` — called once per delivered comment; draws the delay from the
  campaign's rule and writes the due time. The queue is those rows, so a restart loses
  nothing.
* :func:`review_due_replacements` — one pass over the rows whose delay has run out.
* :func:`replace_loop` — the pass on its own short tick, because the five-minute sweep
  would smear a "5 to 15 minutes" rule by another five.

The edit is safe to repeat. The text is chosen once and stored BEFORE it is sent, so an
attempt whose answer was lost goes out again with the same text, and the gateway reports
a message that already reads that way as a success. That is why a replacement needs no
"in flight" state: ``pending`` rows are simply tried again until they settle.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from core.config import settings
from core.db import fetch_campaign, fetch_comment
from core.logging import log_event
from core.repositories.neurocomment import (
    begin_comment_replace_attempt,
    defer_comment_replace,
    list_due_comment_replacements,
    list_unscheduled_comment_replacements,
    mark_comment_replace_skipped,
    mark_comment_replaced,
    schedule_comment_replace,
)
from schemas._neurocomment_replace import GROUP_RE, replace_options
from schemas.telegram_actions import EditComment
from services.neurocomment import _seams, _state
from services.neurocomment._outcomes import _COOLDOWN_STATUSES, _apply_cooldown

if TYPE_CHECKING:
    import random
    from collections.abc import AsyncIterator

    from schemas.neurocomment import (
        CommentRecord,
        NeurocommentCampaign,
        ReplaceMode,
        ReplaceSkipReason,
    )
    from schemas.telegram_actions import ActionResult

# Stdlib sink for full third-party text — see ``core.proxy_check._failed_result``.
logger = logging.getLogger(__name__)

# How far back the pass looks for a delivered comment whose scheduling write was lost.
# Short on purpose: it also bounds how many comments posted just before a rule was
# switched on get swept into it.
_UNSCHEDULED_LOOKBACK = timedelta(minutes=10)

# Telegram refusals that will never turn into a success, by what they mean for the row.
# Everything else is retried: ``core.telegram_client._actions`` funnels every unmapped
# error into one ``failed``, so only a named class may end a replacement for good.
_TERMINAL_ERRORS: dict[str, ReplaceSkipReason] = {
    "MessageEditTimeExpiredError": "edit_window_expired",
    "MessageIdInvalidError": "message_gone",
    "MessageAuthorRequiredError": "not_allowed",
    "ChatWriteForbiddenError": "not_allowed",
    "ChatGuestSendForbiddenError": "not_allowed",
    "ChatAdminRequiredError": "not_allowed",
    "UserBannedInChannelError": "not_allowed",
    "ChannelPrivateError": "not_allowed",
    "UserNotParticipantError": "not_allowed",
    "AccountNotFound": "account_gone",
}


def render_replace_text(mode: ReplaceMode, text: str, rng: random.Random) -> str | None:
    """One text to send under this rule, or ``None`` when the rule yields nothing.

    ``variants`` sends a line exactly as written; only ``template`` reads ``{a|b}``, so a
    ready text that happens to contain braces is never rewritten.
    """
    options = replace_options(mode, text)
    if not options:
        return None
    chosen = rng.choice(options)
    if mode == "template":
        while (match := GROUP_RE.search(chosen)) is not None:
            option = rng.choice(match.group(1).split("|"))
            chosen = chosen[: match.start()] + option + chosen[match.end() :]
    return chosen.strip() or None


async def _schedule(channel: str, post_id: int) -> None:
    record = await fetch_comment(channel, post_id)
    if record is None or record.status != "posted" or record.comment_msg_id is None:
        return
    campaign = await fetch_campaign(record.campaign_id)
    if campaign is None or not campaign.replace_enabled:
        return
    if not replace_options(campaign.replace_mode, campaign.replace_text):
        return
    minutes = _seams.rng.uniform(
        campaign.replace_delay_min_minutes,
        campaign.replace_delay_max_minutes,
    )
    due_at = datetime.now(UTC) + timedelta(minutes=minutes)
    await schedule_comment_replace(channel, post_id, due_at.isoformat())


async def schedule(channel: str, post_id: int) -> None:
    """Schedule the replacement of a comment that was just delivered, if its campaign asks.

    Never raises: the comment is already live, and a fault here must cost the
    replacement only — not turn a delivered comment into a failed post.
    """
    try:
        await _schedule(channel, post_id)
    except Exception as exc:  # noqa: BLE001 - see the docstring.
        await log_event(
            "WARNING",
            "neurocomment_replace_schedule_failed",
            extra={"channel": channel, "post_id": post_id, "error_type": type(exc).__name__},
        )


async def _skip(row: CommentRecord, reason: ReplaceSkipReason) -> None:
    if await mark_comment_replace_skipped(row.channel, row.post_id, reason):
        await log_event(
            "WARNING",
            "neurocomment_comment_replace_skipped",
            account_id=row.account_id,
            extra={"channel": row.channel, "post_id": row.post_id, "reason": reason},
        )


async def _defer(
    row: CommentRecord,
    now: datetime,
    seconds: float | None = None,
    *,
    count_attempt: bool = False,
) -> None:
    """Try the row again later. Only a failed edit spends a retry; a wait is free.

    Waits are bounded by the edit window instead, so an account that is busy or rate
    limited for an hour still gets its comment replaced afterwards.
    """
    retry = settings.neurocomment.replace_retry_seconds
    wait = max(seconds or 0.0, retry)
    await defer_comment_replace(
        row.channel,
        row.post_id,
        (now + timedelta(seconds=wait)).isoformat(),
        count_attempt=count_attempt,
    )


def _precheck(
    row: CommentRecord,
    campaign: NeurocommentCampaign | None,
    now: datetime,
) -> ReplaceSkipReason | None:
    """Why this due row must not be attempted at all, or ``None`` to go ahead."""
    nc = settings.neurocomment
    if row.deleted_at is not None:
        return "comment_deleted"
    if campaign is None or not campaign.replace_enabled:
        return "rule_disabled"
    # Aged from the scheduling write, which follows the delivery: the claim (``created_at``)
    # can be two hours older in reply mode and would end a long delay before its edit.
    age = now - datetime.fromisoformat(row.replace_scheduled_at or row.created_at)
    if age >= timedelta(hours=nc.replace_edit_window_hours):
        return "edit_window_expired"
    if row.replace_attempts >= nc.replace_max_attempts:
        return "retries_exhausted"
    return None


async def _settle(row: CommentRecord, result: ActionResult, now: datetime) -> None:
    """Turn one edit's answer into the row's next state."""
    if result.status == "ok":
        if await mark_comment_replaced(row.channel, row.post_id):
            await log_event(
                "INFO",
                "neurocomment_comment_replaced",
                account_id=row.account_id,
                extra={"channel": row.channel, "post_id": row.post_id},
            )
        return
    if result.status in _COOLDOWN_STATUSES:
        # The same parking a refused comment earns: an account Telegram is rate-limiting
        # must not be picked for the next post either. Slow mode is per chat.
        scope = row.channel if result.status == "slow_mode_wait" else None
        await _apply_cooldown(row.account_id, result.flood_wait_seconds, scope)
        await _defer(row, now, result.flood_wait_seconds)
        return
    reason = _TERMINAL_ERRORS.get(result.error_type or "")
    if reason is not None:
        await _skip(row, reason)
        return
    # No connection is a wait; only an edit Telegram itself refused spends a retry.
    await _defer(row, now, count_attempt=result.status == "failed")


async def _replace_one(
    row: CommentRecord,
    campaign: NeurocommentCampaign | None,
    now: datetime,
) -> None:
    reason = _precheck(row, campaign, now)
    if reason is not None or campaign is None or row.comment_msg_id is None:
        await _skip(row, reason or "message_gone")
        return
    if campaign.status != "active" or _state.in_cooldown(row.account_id, now, row.channel):
        # A paused campaign makes no Telegram calls, and an account Telegram is rate
        # limiting must not be pushed further. Both wait; the edit window bounds them.
        await _defer(row, now)
        return
    text = row.replace_text or render_replace_text(
        campaign.replace_mode,
        campaign.replace_text,
        _seams.rng,
    )
    if text is None:
        await _skip(row, "rule_disabled")
        return
    stored = await begin_comment_replace_attempt(row.channel, row.post_id, text)
    if stored is None:
        return
    action = EditComment(channel=row.channel, message_id=row.comment_msg_id, text=stored)
    try:
        result = await _seams.execute(row.account_id, action)
    except _seams.NeurocommentAccountDeletedError:
        await _skip(row, "account_gone")
        return
    except (_seams.NeurocommentAccountUnavailableError, _seams.NeurocommentPreDispatchError):
        # Busy elsewhere (a warming cycle) or refused before anything was sent: later.
        await _defer(row, now)
        return
    await _settle(row, result, now)


async def review_due_replacements(now: datetime) -> None:
    """Edit every comment whose replacement delay has run out; one bounded batch.

    A revoked runtime lease propagates (the caller stops); any other fault on one row is
    logged and costs that row a retry, so one bad comment cannot starve the rest.
    """
    limit = settings.neurocomment.replace_batch_size
    since = (now - _UNSCHEDULED_LOOKBACK).isoformat()
    for missed in (await list_unscheduled_comment_replacements(since, limit)).comments:
        await schedule(missed.channel, missed.post_id)
    rows = (await list_due_comment_replacements(now.isoformat(), limit)).comments
    campaigns: dict[str, NeurocommentCampaign | None] = {}
    for row in rows:
        if row.campaign_id not in campaigns:
            campaigns[row.campaign_id] = await fetch_campaign(row.campaign_id)
        try:
            await _replace_one(row, campaigns[row.campaign_id], now)
        except _seams.NeurocommentLeaseRevokedError:
            raise
        except Exception as exc:  # one row must not abort the batch.
            logger.exception("neurocomment comment replace failed")
            await log_event(
                "WARNING",
                "neurocomment_comment_replace_failed",
                account_id=row.account_id,
                extra={
                    "channel": row.channel,
                    "post_id": row.post_id,
                    "error_type": type(exc).__name__,
                },
            )
            await _defer(row, now, count_attempt=True)


async def replace_loop() -> None:
    """Run the replace pass on its own tick until the runtime that owns it stops."""
    interval = settings.neurocomment.replace_tick_seconds
    while True:
        await asyncio.sleep(interval)
        try:
            await review_due_replacements(datetime.now(UTC))
        except _seams.NeurocommentLeaseRevokedError:
            return
        except Exception as exc:  # the loop must outlive a locked database.
            logger.exception("neurocomment replace pass failed")
            await log_event(
                "WARNING",
                "neurocomment_sweep_failed",
                extra={"stage": "comment_replace", "error_type": type(exc).__name__},
            )


@asynccontextmanager
async def running() -> AsyncIterator[None]:
    """Keep the replace loop alive for exactly as long as the body runs.

    The body is the deletion sweep: one owner, one lease, one start and one stop for
    both. The loop is a task of its own so a slow sweep tick cannot delay an edit, and it
    is created inside the sweep's generation scope, which it therefore inherits.
    ``replace_tick_seconds = 0`` switches the loop off.
    """
    if settings.neurocomment.replace_tick_seconds <= 0:
        yield
        return
    task = asyncio.create_task(replace_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
