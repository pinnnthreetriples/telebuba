"""An account back from a spam block recovers like a patient: quarantine, then a lighter load.

@SpamBot saying "clean" (or the operator pressing Start after a ``spam_block`` halt) begins:

* **Quarantine** (``spam_quarantine_hours``, default 24) — the account sends nothing and joins
  nothing. It is a rest with its own reason, so a chat is lent to an account that can write,
  and nothing runs ``meanwhile`` the way it does on the account's own limit.
* **Recovery** (``spam_recovery_days``, default 3) — its hourly and daily caps are divided by
  ``settings.chat_broadcast.spam_comeback_divisor``, even when the campaign's own limit is off.
* Then the campaign's limits as before.

When it began is kept per ACCOUNT, because a spam block is the account's: a second campaign
that holds the same account rests it through ``limit_ends`` / ``spare_sends`` all the same.
Both settings at 0 switch the whole thing off.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from core.config import settings
from core.logging import log_event
from core.repositories import chat_broadcast as repository
from services.chat_broadcast import _seams

if TYPE_CHECKING:
    from schemas.chat_broadcast import ChatBroadcastSettings
    from schemas.chat_broadcast_records import RosterAccount
    from services.chat_broadcast._context import RunContext

QUARANTINE_REASON: Final = "spam_quarantine"
_HOUR = 3600
_DAY = 86_400

Phase = Literal["quarantine", "recovering"]


class Caps(NamedTuple):
    """What the account may do now: ``quarantine_until`` set = nothing; ``None`` caps = no limit."""

    quarantine_until: int | None
    per_hour: int | None
    per_day: int | None


def phase(
    started_at_unix: int, now_unix: int, quarantine_hours: int, recovery_days: int
) -> tuple[Phase, int] | None:
    """Where the recovery that began at ``started_at_unix`` stands, and when that part ends."""
    quarantine_end = started_at_unix + quarantine_hours * _HOUR
    if now_unix < quarantine_end:
        return "quarantine", quarantine_end
    recovery_end = quarantine_end + recovery_days * _DAY
    if now_unix < recovery_end:
        return "recovering", recovery_end
    return None


def switched_off(campaign: ChatBroadcastSettings) -> bool:
    return campaign.spam_quarantine_hours == 0 and campaign.spam_recovery_days == 0


async def current(campaign: ChatBroadcastSettings, account_id: str) -> tuple[Phase, int] | None:
    """The account's phase by the campaign's settings, ``None`` outside any recovery."""
    if switched_off(campaign):
        return None
    started = await repository.fetch_spam_recovery(account_id)
    if started is None:
        return None
    return phase(started, _seams.now(), campaign.spam_quarantine_hours, campaign.spam_recovery_days)


async def caps(ctx: RunContext, account_id: str) -> Caps:
    """The send caps the account is held to now (quarantine, a share of them, or the campaign's)."""
    campaign = ctx.settings
    stage = await current(campaign, account_id)
    if stage is not None and stage[0] == "quarantine":
        return Caps(stage[1], None, None)
    if stage is not None:
        divisor = settings.chat_broadcast.spam_comeback_divisor
        return Caps(None, max(1, campaign.per_hour // divisor), max(1, campaign.per_day // divisor))
    if not campaign.account_limit:
        return Caps(None, None, None)
    return Caps(None, campaign.per_hour, campaign.per_day)


async def rest_end(ctx: RunContext, item: RosterAccount, stored_until: int) -> int:
    """When the account's rest ends: a quarantine's by the campaign's settings NOW.

    The stored end was drawn from the settings in force when the quarantine began; the
    operator may have changed them since (they take effect at the next Start), and lowering
    the hours — to 0 included — must let a resting account go rather than hold it out.
    """
    if item.rest_reason != QUARANTINE_REASON:
        return stored_until
    started = await repository.fetch_spam_recovery(item.account_id)
    if started is None:
        return stored_until
    return started + ctx.settings.spam_quarantine_hours * _HOUR


async def begin_for(campaign_id: str, campaign: ChatBroadcastSettings, account_id: str) -> bool:
    """Start the recovery; ``True`` = the account now rests in quarantine, keep waiting.

    Nothing happens with both settings at 0. With no quarantine only the lighter caps begin.
    The chats of a quarantined account are lent on by the scheduler's next pass
    (``_rotation.place_resting``).
    """
    if switched_off(campaign):
        return False
    now = _seams.now()
    await repository.mark_spam_recovery(account_id, now)
    if campaign.spam_quarantine_hours == 0:
        return False
    until = now + campaign.spam_quarantine_hours * _HOUR
    await repository.rest_account(campaign_id, account_id, until, QUARANTINE_REASON)
    await log_event(
        "WARNING",
        "chat_broadcast_account_resting",
        account_id=account_id,
        extra={
            "campaign_id": campaign_id,
            "reason": QUARANTINE_REASON,
            "until": until,
            "count": 0,
        },
    )
    return True


async def begin(ctx: RunContext, account_id: str) -> bool:
    return await begin_for(ctx.campaign_id, ctx.settings, account_id)
