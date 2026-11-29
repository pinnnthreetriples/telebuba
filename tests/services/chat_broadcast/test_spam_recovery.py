"""An account back from a spam block recovers like a patient: quarantine, lighter load, normal.

Quarantine (default 24 h) sends and joins nothing; recovery (default 3 days) divides the hourly and
daily caps by three; both are per campaign settings, and when it began is kept per ACCOUNT, so a
second campaign that holds the same account respects it too. Both settings at 0 = as before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

import pytest

from core.config import settings
from core.repositories import chat_broadcast as repository
from services import chat_broadcast as service
from services.chat_broadcast import _rotation, _runtime, _seams, _spam_recovery
from tests.services.chat_broadcast.fakes import run_to_end, seed
from tests.services.chat_broadcast.layout import chat, setup

if TYPE_CHECKING:
    from services.chat_broadcast._context import RunContext
    from tests.services.chat_broadcast.fakes import Clock, FakeTelegram

_HOUR = 3600
_DAY = 86_400
_QUARANTINE = _spam_recovery.QUARANTINE_REASON


@pytest.mark.parametrize(
    ("now", "hours", "days", "expected"),
    [
        (1000, 24, 3, ("quarantine", 1000 + 24 * _HOUR)),
        (1000 + 24 * _HOUR - 1, 24, 3, ("quarantine", 1000 + 24 * _HOUR)),
        (1000 + 24 * _HOUR, 24, 3, ("recovering", 1000 + 24 * _HOUR + 3 * _DAY)),
        (1000 + 24 * _HOUR + 3 * _DAY - 1, 24, 3, ("recovering", 1000 + 24 * _HOUR + 3 * _DAY)),
        (1000 + 24 * _HOUR + 3 * _DAY, 24, 3, None),
        (1000, 0, 3, ("recovering", 1000 + 3 * _DAY)),  # no quarantine: straight to recovery
        (1000 + 3 * _DAY - 1, 0, 3, ("recovering", 1000 + 3 * _DAY)),
        (1000 + 3 * _DAY, 0, 3, None),
        (1000 + 24 * _HOUR - 1, 24, 0, ("quarantine", 1000 + 24 * _HOUR)),  # no recovery
        (1000 + 24 * _HOUR, 24, 0, None),
        (1000, 0, 0, None),  # both off
    ],
)
def test_the_phase_boundaries_are_exact_to_the_second(
    now: int, hours: int, days: int, expected: tuple[str, int] | None
) -> None:
    assert _spam_recovery.phase(1000, now, hours, days) == expected


class Ask(NamedTuple):
    at: int
    reason: str | None
    marked: int | None


def _answers(
    monkeypatch: pytest.MonkeyPatch, clock: Clock, campaign_id: str, *script: str
) -> list[Ask]:
    """@SpamBot answers from ``script`` (the last repeats); every ask records what it found."""
    queue = list(script)
    asks: list[Ask] = []

    async def _verdict(account_id: str) -> str:
        item = (await repository.list_roster(campaign_id))[0]
        asks.append(
            Ask(clock.now(), item.rest_reason, await repository.fetch_spam_recovery(account_id))
        )
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(_seams, "spam_verdict", _verdict)
    return asks


async def _resting(
    clock: Clock, *, reason: str = "peer_flood", **overrides: object
) -> tuple[str, RunContext]:
    campaign_id, ctx = await setup(("a1",), [chat("c0", "a1", "a1")], **overrides)
    await repository.rest_account(campaign_id, "a1", clock.now() + 10, reason)
    return campaign_id, ctx


@pytest.mark.asyncio
async def test_a_clean_spam_rest_end_starts_the_quarantine_and_marks_the_account(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await _resting(clock)
    asks = _answers(monkeypatch, clock, campaign_id, "clean")
    ended = clock.now() + 10

    assert await _rotation.sit_out(ctx, "a1")

    first, second = asks
    assert (first.reason, first.marked) == ("peer_flood", None)
    # The second look is at the end of the quarantine, which the first clean answer began.
    assert second.reason == _QUARANTINE
    assert second.marked is not None
    assert second.marked >= ended
    assert second.at >= second.marked + 24 * _HOUR
    assert await repository.fetch_spam_recovery("a1") == second.marked  # not begun a second time
    item = (await repository.list_roster(campaign_id))[0]
    assert (item.state, item.resting_until_unix, item.rest_reason) == ("active", None, None)


@pytest.mark.asyncio
async def test_the_quarantine_is_a_rest_of_its_own_with_the_hours_of_the_campaign(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await _resting(clock, spam_quarantine_hours=5)
    rests: list[tuple[str, int]] = []
    original = repository.rest_account

    async def _spy(campaign: str, account: str, until: int, reason: str) -> None:
        rests.append((reason, until - clock.now()))
        await original(campaign, account, until, reason)

    monkeypatch.setattr(repository, "rest_account", _spy)
    _answers(monkeypatch, clock, campaign_id, "clean")

    assert await _rotation.sit_out(ctx, "a1")

    assert rests == [(_QUARANTINE, 5 * _HOUR)]


@pytest.mark.asyncio
async def test_a_block_still_standing_at_the_end_of_the_quarantine_halts_the_account(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await _resting(clock)
    asks = _answers(monkeypatch, clock, campaign_id, "clean", "limited")

    assert not await _rotation.sit_out(ctx, "a1")

    assert [ask.reason for ask in asks] == ["peer_flood", _QUARANTINE]
    item = (await repository.list_roster(campaign_id))[0]
    assert (item.state, item.halted_reason) == ("halted", "spam_block")


@pytest.mark.asyncio
@pytest.mark.parametrize("no_answer", ["unknown", "deferred", "refused"])
async def test_no_reading_at_the_end_of_the_quarantine_keeps_it_resting(
    clock: Clock, monkeypatch: pytest.MonkeyPatch, no_answer: str
) -> None:
    campaign_id, ctx = await _resting(clock)
    asks = _answers(monkeypatch, clock, campaign_id, "clean", no_answer, no_answer, "clean")

    assert await _rotation.sit_out(ctx, "a1")

    assert [ask.reason for ask in asks] == ["peer_flood", _QUARANTINE, _QUARANTINE, _QUARANTINE]
    assert len({ask.marked for ask in asks[1:]}) == 1  # the quarantine is not begun again
    item = (await repository.list_roster(campaign_id))[0]
    assert (item.state, item.halted_reason) == ("active", None)


@pytest.mark.asyncio
async def test_nothing_runs_meanwhile_during_a_quarantine_but_does_on_the_accounts_own_limit(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await _resting(clock, reason=_QUARANTINE)
    _answers(monkeypatch, clock, campaign_id, "clean")
    joined: list[str] = []

    async def _meanwhile() -> None:
        joined.append("joined")

    assert await _rotation.sit_out(ctx, "a1", meanwhile=_meanwhile)
    assert joined == []

    await repository.rest_account(campaign_id, "a1", clock.now() + 10, "hour_limit")
    assert await _rotation.sit_out(ctx, "a1", meanwhile=_meanwhile)
    assert joined  # the limit rest still joins ahead (#673)
    assert _QUARANTINE not in _rotation.LIMIT_REASONS


@pytest.mark.asyncio
async def test_with_both_settings_at_zero_a_clean_spam_rest_just_wakes_the_account(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await _resting(clock, spam_quarantine_hours=0, spam_recovery_days=0)
    asks = _answers(monkeypatch, clock, campaign_id, "clean")

    assert await _rotation.sit_out(ctx, "a1")

    assert len(asks) == 1
    assert await repository.fetch_spam_recovery("a1") is None
    assert await _rotation.limit_ends(ctx, "a1") is None


@pytest.mark.asyncio
async def test_with_no_quarantine_hours_only_the_lighter_caps_begin(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await _resting(clock, spam_quarantine_hours=0)
    asks = _answers(monkeypatch, clock, campaign_id, "clean")

    assert await _rotation.sit_out(ctx, "a1")

    assert len(asks) == 1
    assert await repository.fetch_spam_recovery("a1") == clock.now()
    assert (await _spam_recovery.caps(ctx, "a1")).per_hour == 20 // 3


def _sends(monkeypatch: pytest.MonkeyPatch, clock: Clock, count: int) -> None:
    """The account has ``count`` sends in the last minute, whatever the window asked."""

    async def _times(_account_id: str, _since: int) -> list[int]:
        return [clock.now() - 60] * count

    monkeypatch.setattr(repository, "list_account_send_times_since", _times)


@pytest.mark.asyncio
async def test_recovery_divides_the_caps_by_three_and_then_they_are_normal_again(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _campaign_id, ctx = await setup(("a1",), [chat("c0", "a1", "a1")], per_hour=20, per_day=120)
    await repository.mark_spam_recovery("a1", clock.now() - 24 * _HOUR)  # quarantine just over
    _sends(monkeypatch, clock, 5)

    caps = await _spam_recovery.caps(ctx, "a1")
    assert (caps.per_hour, caps.per_day) == (6, 40)  # 20 // 3, 120 // 3
    assert await _rotation.spare_sends(ctx, "a1") == 1  # 6 - 5
    assert await _rotation.limit_ends(ctx, "a1") is None

    _sends(monkeypatch, clock, 6)
    assert await _rotation.limit_ends(ctx, "a1") == (clock.now() - 60 + _HOUR, "hour_limit")
    assert await _rotation.spare_sends(ctx, "a1") == 0

    clock.advance(3 * _DAY)  # the recovery is over
    _sends(monkeypatch, clock, 6)
    assert await _rotation.limit_ends(ctx, "a1") is None
    assert await _rotation.spare_sends(ctx, "a1") == 14  # 20 - 6: the campaign's own caps


@pytest.mark.asyncio
async def test_recovery_caps_hold_even_when_the_campaigns_own_limit_is_off(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _campaign_id, ctx = await setup(
        ("a1",), [chat("c0", "a1", "a1")], account_limit=False, per_hour=20, per_day=120
    )
    assert await _rotation.spare_sends(ctx, "a1") is None  # not recovering: no limit at all

    await repository.mark_spam_recovery("a1", clock.now() - 24 * _HOUR)
    _sends(monkeypatch, clock, 6)

    assert await _rotation.spare_sends(ctx, "a1") == 0
    assert await _rotation.limit_ends(ctx, "a1") is not None


@pytest.mark.asyncio
async def test_a_third_of_a_small_cap_is_never_less_than_one(clock: Clock) -> None:
    _campaign_id, ctx = await setup(("a1",), [chat("c0", "a1", "a1")], per_hour=2, per_day=1)
    await repository.mark_spam_recovery("a1", clock.now() - 24 * _HOUR)

    caps = await _spam_recovery.caps(ctx, "a1")

    assert (caps.per_hour, caps.per_day) == (1, 1)


@pytest.mark.asyncio
async def test_the_divisor_is_the_configured_one(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings.chat_broadcast, "spam_comeback_divisor", 2)
    _campaign_id, ctx = await setup(("a1",), [chat("c0", "a1", "a1")], per_hour=20, per_day=120)
    await repository.mark_spam_recovery("a1", clock.now() - 24 * _HOUR)

    caps = await _spam_recovery.caps(ctx, "a1")

    assert (caps.per_hour, caps.per_day) == (10, 60)


@pytest.mark.asyncio
async def test_a_quarantine_marked_by_another_campaign_stops_this_one_sending(
    clock: Clock,
) -> None:
    _campaign_id, ctx = await setup(("a1", "a2"), [chat("c0", "a1", "a1")])
    marked = clock.now() - _HOUR
    await repository.mark_spam_recovery("a1", marked)

    assert await _rotation.limit_ends(ctx, "a1") == (marked + 24 * _HOUR, _QUARANTINE)
    assert await _rotation.spare_sends(ctx, "a1") == 0
    assert await _rotation.limit_ends(ctx, "a2") is None  # the mark is a1's alone


@pytest.mark.asyncio
async def test_a_second_campaign_rests_the_quarantined_account_without_joining_or_sending(
    telegram: FakeTelegram, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id = await seed(accounts=("a1",), targets=("@alpha", "@beta"), messages=("Hi",))
    marked = clock.now() - _HOUR
    await repository.mark_spam_recovery("a1", marked)
    telegram.spam["a1"] = "clean"
    seen: list[tuple[int, int, str | None]] = []
    original = _seams.spam_verdict

    async def _spy(account_id: str) -> _seams.SpamVerdict:
        item = (await repository.list_roster(campaign_id))[0]
        seen.append((len(telegram.joins), len(telegram.sent), item.rest_reason))
        return await original(account_id)

    monkeypatch.setattr(_seams, "spam_verdict", _spy)

    await run_to_end(campaign_id)

    assert seen == [(0, 0, _QUARANTINE)]  # asked at the quarantine's end, nothing done before it
    assert clock.now() >= marked + 24 * _HOUR
    assert len(telegram.sent) == 2  # and then it worked, within the recovery's lighter caps
    assert await repository.fetch_spam_recovery("a1") == marked


@pytest.mark.asyncio
async def test_start_after_a_spam_block_begins_the_quarantine(clock: Clock) -> None:
    campaign_id, _ctx = await setup(("a1", "a2"), [chat("c0", "a1", "a1")])
    await repository.halt_account(campaign_id, "a1", "spam_block")
    await repository.halt_account(campaign_id, "a2", "errors_in_a_row")

    await _runtime._revive(campaign_id)

    roster = {item.account_id: item for item in await repository.list_roster(campaign_id)}
    assert (roster["a1"].state, roster["a1"].rest_reason) == ("active", _QUARANTINE)
    assert roster["a1"].resting_until_unix == clock.now() + 24 * _HOUR
    assert await repository.fetch_spam_recovery("a1") == clock.now()
    # A halt for anything else is only revived, as before.
    assert (roster["a2"].state, roster["a2"].rest_reason) == ("active", None)
    assert await repository.fetch_spam_recovery("a2") is None


@pytest.mark.asyncio
async def test_start_after_a_spam_block_with_both_settings_at_zero_is_as_before() -> None:
    campaign_id, _ctx = await setup(
        ("a1",), [chat("c0", "a1", "a1")], spam_quarantine_hours=0, spam_recovery_days=0
    )
    await repository.halt_account(campaign_id, "a1", "spam_block")

    await _runtime._revive(campaign_id)

    item = (await repository.list_roster(campaign_id))[0]
    assert (item.state, item.resting_until_unix) == ("active", None)
    assert await repository.fetch_spam_recovery("a1") is None


@pytest.mark.asyncio
async def test_pressing_start_on_a_spam_halted_account_quarantines_it_then_it_works(
    telegram: FakeTelegram, clock: Clock
) -> None:
    campaign_id = await seed(accounts=("a1",), targets=("@alpha", "@beta"), messages=("Hi",))
    await repository.halt_account(campaign_id, "a1", "spam_block")
    telegram.spam["a1"] = "clean"
    started = clock.now()

    await run_to_end(campaign_id)

    assert telegram.spam_checks == ["a1"]  # only at the end of the quarantine
    assert clock.now() >= started + 24 * _HOUR
    assert len(telegram.sent) == 2
    record = await repository.fetch_campaign(campaign_id)
    assert record is not None
    assert record.status == "done"


@pytest.mark.asyncio
async def test_the_board_shows_the_stage_and_when_it_ends(clock: Clock) -> None:
    campaign_id, _ctx = await setup(("a1", "a2", "a3"), [chat("c0", "a1", "a1")])
    now = clock.now()
    await repository.mark_spam_recovery("a1", now - _HOUR)  # in quarantine
    await repository.mark_spam_recovery("a2", now - 25 * _HOUR)  # in recovery
    await repository.mark_spam_recovery("a3", now - 5 * _DAY)  # recovered

    board = await service.load_board(campaign_id)

    assert board is not None
    by_id = {account.account_id: account for account in board.accounts}
    assert by_id["a1"].spam_recovery == "quarantine"
    assert by_id["a1"].spam_recovery_until is not None
    assert int(by_id["a1"].spam_recovery_until.timestamp()) == now + 23 * _HOUR
    assert by_id["a2"].spam_recovery == "recovering"
    assert by_id["a2"].spam_recovery_until is not None
    assert int(by_id["a2"].spam_recovery_until.timestamp()) == now + 3 * _DAY - _HOUR
    assert (by_id["a3"].spam_recovery, by_id["a3"].spam_recovery_until) == (None, None)


@pytest.mark.asyncio
async def test_the_board_does_not_show_a_recovery_on_a_halted_account(clock: Clock) -> None:
    campaign_id, _ctx = await setup(("a1",), [chat("c0", "a1", "a1")])
    await repository.mark_spam_recovery("a1", clock.now())
    await repository.halt_account(campaign_id, "a1", "spam_block")

    board = await service.load_board(campaign_id)

    assert board is not None
    assert board.accounts[0].spam_recovery is None


@pytest.mark.asyncio
async def test_the_mark_is_kept_per_account_and_starts_over_when_marked_again() -> None:
    assert await repository.fetch_spam_recovery("a1") is None
    await repository.mark_spam_recovery("a1", 100)
    await repository.mark_spam_recovery("a2", 200)
    await repository.mark_spam_recovery("a1", 300)

    assert await repository.fetch_spam_recovery("a1") == 300
    assert await repository.list_spam_recovery(["a1", "a2", "a3"]) == {"a1": 300, "a2": 200}
    assert await repository.list_spam_recovery([]) == {}
