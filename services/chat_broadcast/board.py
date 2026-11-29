"""The board: one row per chat with its account, progress, status and history.

Everything is read in one pass — the campaign, roster, chats, the run's journal and the
history — and composed here; the SPA only words the codes. The order of the rows is the
SPA's to fix (by importance, once per load), so this returns the run's own order.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal

from core.config import settings
from core.repositories import chat_broadcast as repository
from schemas.chat_broadcast_board import (
    ChatBroadcastBoard,
    ChatBroadcastBoardAccount,
    ChatBroadcastBoardRow,
    ChatBroadcastCounters,
    ChatBroadcastHistoryEntry,
    ChatBroadcastPhase,
)
from services.chat_broadcast import _moves, _schedule, _seams, _spam_recovery
from services.chat_broadcast._context import usable_chain
from services.chat_broadcast.campaigns import busy_owners, settings_of, to_campaign

if TYPE_CHECKING:
    from schemas.chat_broadcast import ChatBroadcastSettings
    from schemas.chat_broadcast_board import ChatBroadcastBusyOwner
    from schemas.chat_broadcast_records import (
        CampaignRecord,
        EventRecord,
        JournalRecord,
        RosterAccount,
        TargetRecord,
    )

_DELIVERED: Final = frozenset({"sent", "unconfirmed", "deleted"})
_JOINING: Final = frozenset({"joining", "captcha", "pending_approval"})


def _at(unix: int | None) -> datetime | None:
    return None if unix is None else datetime.fromtimestamp(unix, UTC)


def _kept(target: TargetRecord) -> bool:
    """Skipped for a deleted message but kept by the operator: back next round."""
    return target.state == "skipped" and target.skip_reason == "deleted" and target.ignore_deleted


async def load_board(campaign_id: str) -> ChatBroadcastBoard | None:
    record = await repository.fetch_campaign(campaign_id)
    if record is None:
        return None
    parsed = settings_of(record)
    chain_length = len(usable_chain(parsed))
    rounds = None if parsed.loop and parsed.rounds == 0 else (parsed.rounds if parsed.loop else 1)
    roster = await repository.list_roster(campaign_id)
    busy = await busy_owners(campaign_id, [item.account_id for item in roster])
    targets = await repository.list_targets(campaign_id)
    journal = await repository.list_journal(campaign_id, record.run_id) if record.run_id else []
    events = await repository.list_events(campaign_id)
    marks = await repository.list_spam_recovery(item.account_id for item in roster)
    accounts = [_account(item, busy, _recovery_of(item, marks, parsed)) for item in roster]
    phase = _phase(record, targets)
    return ChatBroadcastBoard(
        campaign=to_campaign(record).model_copy(
            update={
                "round": _schedule.current_round(targets, record.round),
                "rest_until": _at(_rest_until(phase, targets)),
            }
        ),
        phase=phase,
        chain_length=chain_length,
        started_at=_at(record.started_unix),
        resumed_at=_at(record.resumed_unix),
        finished_at=_at(record.finished_unix),
        accounts=accounts,
        counters=_counters(accounts, targets, journal, chain_length, rounds),
        rows=_rows(record, targets, journal, events, chain_length * rounds if rounds else None),
    )


def _recovery_of(
    item: RosterAccount, marks: dict[str, int], parsed: ChatBroadcastSettings
) -> tuple[_spam_recovery.Phase, int] | None:
    """Where the account's recovery from a spam block stands, by this campaign's settings."""
    if item.state == "halted" or item.account_id not in marks:
        return None
    return _spam_recovery.phase(
        marks[item.account_id],
        _seams.now(),
        parsed.spam_quarantine_hours,
        parsed.spam_recovery_days,
    )


def _account(
    item: RosterAccount,
    busy: dict[str, ChatBroadcastBusyOwner],
    recovery: tuple[_spam_recovery.Phase, int] | None,
) -> ChatBroadcastBoardAccount:
    state: Literal["active", "resting", "halted", "busy"] = "active"
    if item.state == "halted":
        state = "halted"
    elif item.account_id in busy:
        state = "busy"
    elif item.resting_until_unix is not None:
        state = "resting"
    return ChatBroadcastBoardAccount(
        account_id=item.account_id,
        state=state,
        halted_reason=item.halted_reason,
        busy_owner=busy.get(item.account_id),
        resting_until=_at(item.resting_until_unix) if state == "resting" else None,
        rest_reason=item.rest_reason if state == "resting" else None,
        spam_recovery=None if recovery is None else recovery[0],
        spam_recovery_until=None if recovery is None else _at(recovery[1]),
    )


def _counters(
    accounts: list[ChatBroadcastBoardAccount],
    targets: list[TargetRecord],
    journal: list[JournalRecord],
    chain_length: int,
    rounds: int | None,
) -> ChatBroadcastCounters:
    chats = [t for t in targets if t.skip_reason != "removed"]
    return ChatBroadcastCounters(
        accounts=len(accounts),
        accounts_working=sum(1 for account in accounts if account.state == "active"),
        chats=len(chats),
        joined=sum(1 for t in chats if t.member_account_id is not None),
        pending_approval=sum(1 for t in chats if t.state == "pending_approval"),
        waiting=sum(1 for t in chats if t.state == "waiting"),
        sent=sum(1 for row in journal if row.status in _DELIVERED),
        skipped=sum(1 for t in chats if t.state == "skipped"),
        handed=sum(1 for t in chats if t.handed_from_account_id is not None),
        planned=len(chats) * chain_length * rounds if rounds else None,
        rounds=rounds,
    )


def _unfinished(targets: list[TargetRecord]) -> list[TargetRecord]:
    return [t for t in targets if t.skip_reason != "removed" and t.state in _moves.OPEN_STATES]


def _phase(record: CampaignRecord, targets: list[TargetRecord]) -> ChatBroadcastPhase:
    """The campaign's phase. Chats keep their own rounds: it rests only when ALL of them do."""
    if record.status != "running":
        return record.status
    unfinished = _unfinished(targets)
    if unfinished and all(t.state == "round_done" for t in unfinished):
        return "resting"
    if _schedule.current_round(targets, record.round) <= 1 and any(
        t.state in _JOINING or (t.state == "queued" and t.member_account_id is None)
        for t in targets
    ):
        return "joining"
    return "running"


def _rest_until(phase: ChatBroadcastPhase, targets: list[TargetRecord]) -> int | None:
    """While every chat rests: when the first of them is back in play.

    ``None`` when that moment has passed already: the chats are only waiting for the
    scheduler to open their rounds, and a countdown to the past would read as a stuck run.
    """
    if phase != "resting":
        return None
    ends = [t.next_action_unix for t in _unfinished(targets) if t.next_action_unix is not None]
    soonest = min(ends, default=None)
    return soonest if soonest is not None and soonest > _seams.now() else None


def _rows(
    record: CampaignRecord,
    targets: list[TargetRecord],
    journal: list[JournalRecord],
    events: list[EventRecord],
    planned: int | None,
) -> list[ChatBroadcastBoardRow]:
    by_chat: dict[str, list[ChatBroadcastHistoryEntry]] = defaultdict(list)
    delivered: dict[str, list[JournalRecord]] = defaultdict(list)
    for row in journal:
        if row.status == "pending":
            continue
        if row.status in _DELIVERED:
            delivered[row.chat_key].append(row)
        by_chat[row.chat_key].append(
            ChatBroadcastHistoryEntry(
                at=datetime.fromtimestamp(row.sent_unix or row.created_unix, UTC),
                account_id=row.account_id,
                round=row.round,
                kind=row.status,
                text=row.text,
                detail=row.error_type if row.status == "failed" else None,
            )
        )
    for event in events:
        by_chat[event.chat_key].append(
            ChatBroadcastHistoryEntry(
                at=datetime.fromtimestamp(event.at_unix, UTC),
                account_id=event.account_id,
                round=event.round,
                kind=event.kind,
                detail=event.detail,
            )
        )
    limit = settings.chat_broadcast.history_per_chat
    finished = record.status == "done"
    rows: list[ChatBroadcastBoardRow] = []
    for target in targets:
        if target.skip_reason == "removed":
            continue
        history = sorted(by_chat[target.chat_key], key=lambda entry: entry.at, reverse=True)
        sent = delivered[target.chat_key]
        last = sent[-1] if sent else None
        rows.append(
            ChatBroadcastBoardRow(
                chat_key=target.chat_key,
                raw=target.raw,
                title=target.title,
                kind=target.kind,
                account_id=target.assigned_account_id,
                handed_from=target.handed_from_account_id,
                state=target.state,
                skip_reason=target.skip_reason,
                round=target.round,
                sent_total=len(sent),
                planned_total=planned,
                next_action_at=_at(target.next_action_unix),
                requested_at=_at(target.requested_unix),
                last_text=None if last is None else last.text,
                last_sent_at=None if last is None else _at(last.sent_unix or last.created_unix),
                message_deleted=target.message_deleted,
                ignore_deleted=target.ignore_deleted,
                active=not finished and (target.state not in {"done", "skipped"} or _kept(target)),
                history=history[:limit],
            )
        )
    return rows
