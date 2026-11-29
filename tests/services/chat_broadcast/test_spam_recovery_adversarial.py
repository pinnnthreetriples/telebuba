"""Edge probes of the spam-block recovery: a second block, Start mid-quarantine, edited settings."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from core.repositories import chat_broadcast as repository
from services.chat_broadcast import _rotation, _runtime, _seams, _spam_recovery
from tests.services.chat_broadcast.layout import chat, setup

if TYPE_CHECKING:
    from tests.services.chat_broadcast.fakes import Clock

_HOUR = 3600
_DAY = 86_400
_QUARANTINE = _spam_recovery.QUARANTINE_REASON


async def _clean(_account_id: str) -> str:
    return "clean"


@pytest.mark.asyncio
async def test_a_second_block_during_recovery_starts_a_fresh_quarantine(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await setup(("a1",), [chat("c0", "a1", "a1")])
    old = clock.now() - 30 * _HOUR  # in the recovery stage of the FIRST block
    await repository.mark_spam_recovery("a1", old)
    await repository.rest_account(campaign_id, "a1", clock.now() + 10, "peer_flood")
    monkeypatch.setattr(_seams, "spam_verdict", _clean)
    rests: list[tuple[str, int]] = []
    original = repository.rest_account

    async def _spy(campaign: str, account: str, until: int, reason: str) -> None:
        rests.append((reason, until))
        await original(campaign, account, until, reason)

    monkeypatch.setattr(repository, "rest_account", _spy)

    assert await _rotation.sit_out(ctx, "a1")

    assert [reason for reason, _until in rests] == [_QUARANTINE]
    marked = await repository.fetch_spam_recovery("a1")
    assert marked is not None
    assert marked > old
    assert rests[0][1] == marked + 24 * _HOUR


@pytest.mark.asyncio
async def test_start_while_the_account_is_mid_quarantine_does_not_restart_it(
    clock: Clock,
) -> None:
    campaign_id, _ctx = await setup(("a1",), [chat("c0", "a1", "a1")])
    began = clock.now()
    await repository.mark_spam_recovery("a1", began)
    await repository.rest_account(campaign_id, "a1", began + 24 * _HOUR, _QUARANTINE)
    clock.advance(10 * _HOUR)

    await _runtime._revive(campaign_id)

    item = (await repository.list_roster(campaign_id))[0]
    assert (item.state, item.resting_until_unix, item.rest_reason) == (
        "active",
        began + 24 * _HOUR,
        _QUARANTINE,
    )
    assert await repository.fetch_spam_recovery("a1") == began


@pytest.mark.asyncio
async def test_the_account_wakes_at_the_exact_second_of_the_quarantine_end(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await setup(("a1",), [chat("c0", "a1", "a1")])
    began = clock.now()
    await repository.mark_spam_recovery("a1", began)
    await repository.rest_account(campaign_id, "a1", began + 24 * _HOUR, _QUARANTINE)
    monkeypatch.setattr(_seams, "spam_verdict", _clean)

    assert await _rotation.sit_out(ctx, "a1")

    # Woken at the end, and the same second is already "recovering", not quarantine again.
    assert clock.now() <= began + 24 * _HOUR + 60
    assert await _rotation.limit_ends(ctx, "a1") is None
    assert (await _spam_recovery.caps(ctx, "a1")).per_hour == 6


@pytest.mark.asyncio
async def test_lowering_the_quarantine_hours_to_zero_releases_an_account_resting_in_it(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_id, ctx = await setup(
        ("a1",), [chat("c0", "a1", "a1")], spam_quarantine_hours=0, spam_recovery_days=3
    )
    began = clock.now()
    await repository.mark_spam_recovery("a1", began)
    await repository.rest_account(campaign_id, "a1", began + 24 * _HOUR, _QUARANTINE)
    monkeypatch.setattr(_seams, "spam_verdict", _clean)

    assert await _rotation.sit_out(ctx, "a1")

    assert clock.now() < began + 24 * _HOUR  # the operator turned quarantine off: no 24 h wait
