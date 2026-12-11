"""Comment auto-replace: scheduling a delivered comment and editing it once it is due."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast

import pytest

from core.config import settings
from core.db import _get_engine, fetch_comment, mark_comments_deleted  # type: ignore[attr-defined]
from core.repositories.neurocomment import (
    begin_comment_replace_attempt,
    set_campaign_status,
    update_campaign_replace_rule,
)
from schemas.neurocomment import CampaignReplaceRule
from schemas.telegram_actions import ActionResult, EditComment, NewPostEvent
from services.neurocomment import _replace, _runtime, _seams, _state, engine
from tests.services.neurocomment.engine_support import (
    _CommentStub,
    _FixedRng,
    _GenStub,
    _make_campaign,
)
from tests.services.neurocomment.reply_wait_support import _logged

if TYPE_CHECKING:
    import random

    from schemas.neurocomment import CommentRecord, ReplaceMode
    from schemas.telegram_actions import TelegramAction

pytestmark = pytest.mark.usefixtures("isolate_engine")

# The engine stub stands in for the stdlib generator the service is typed against.
_RNG = cast("random.Random", _FixedRng())
# ``isolate_engine`` stubs ``asyncio.sleep`` module-wide; the loop tests need the real one.
_REAL_SLEEP = asyncio.sleep
_CHANNEL = "@chan"
_POST = 10


class _EditStub(_CommentStub):
    """Delivers the comment, then answers each ``EditComment`` from a canned queue.

    The last answer repeats, so a test about one refusal does not have to count passes.
    """

    def __init__(self, *edits: ActionResult | Exception) -> None:
        super().__init__(status="ok", message_id=555)
        self._edits = list(edits)

    @property
    def edits(self) -> list[tuple[str, EditComment]]:
        return [(acc, action) for acc, action in self.calls if isinstance(action, EditComment)]

    async def execute(self, account_id: str, action: TelegramAction) -> ActionResult:
        if action.action_type != "edit_comment":
            return await super().execute(account_id, action)
        self.calls.append((account_id, action))
        answer = self._edits.pop(0) if len(self._edits) > 1 else self._edits[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def _edit_result(status: str = "ok", **fields: object) -> ActionResult:
    return ActionResult.model_validate(
        {"status": status, "action_type": "edit_comment", "account_id": "acc-1"} | fields,
    )


async def _set_rule(
    campaign_id: str,
    *,
    enabled: bool = True,
    mode: ReplaceMode = "template",
    text: str = "{Hello|Hi}, see my profile",
) -> None:
    rule = CampaignReplaceRule(
        enabled=enabled,
        delay_min_minutes=5,
        delay_max_minutes=15,
        mode=mode,
        text=text,
    )
    await update_campaign_replace_rule(campaign_id, rule)


async def _post_comment(monkeypatch: pytest.MonkeyPatch, stub: _EditStub) -> str:
    """Deliver one comment through the real pipeline, with the rule already on."""
    campaign_id = await _make_campaign(_CHANNEL, "acc-1")
    await _set_rule(campaign_id)
    monkeypatch.setattr(_seams, "execute", stub.execute)
    monkeypatch.setattr(_seams, "rng", _RNG)
    monkeypatch.setattr(_seams, "generate_text", _GenStub("a nice comment").generate_text)
    await engine.handle_new_post(NewPostEvent(channel=_CHANNEL, post_id=_POST, text="hello"))
    return campaign_id


async def _row() -> CommentRecord:
    record = await fetch_comment(_CHANNEL, _POST)
    assert record is not None
    return record


async def _due_clock() -> datetime:
    """A clock one second past the moment the comment's replacement falls due."""
    due_at = (await _row()).replace_due_at
    assert due_at is not None
    return datetime.fromisoformat(due_at) + timedelta(seconds=1)


# --------------------------------------------------------------------------- #
# Choosing the text
# --------------------------------------------------------------------------- #


def test_template_takes_one_option_from_every_group() -> None:
    text = _replace.render_replace_text("template", "{Hello|Hi}, {see {my|the} bio|dm me}", _RNG)

    assert text == "Hello, see my bio"


def test_variants_send_a_line_exactly_as_written() -> None:
    """A ready text is never rewritten, even when it happens to look like a group."""
    text = _replace.render_replace_text("variants", "\n  keep {this|that}  \nsecond\n", _RNG)

    assert text == "keep {this|that}"


def test_braces_without_a_choice_are_ordinary_text() -> None:
    assert _replace.render_replace_text("template", "Hi {name}, {a|b}", _RNG) == "Hi {name}, a"


def test_only_a_newline_separates_variants() -> None:
    text = "one\x0btwo\u2028three\r\nfour"
    assert _replace.render_replace_text("variants", text, _RNG) == "one\x0btwo\u2028three"


@pytest.mark.parametrize(
    ("mode", "text"), [("template", "   "), ("variants", "\n \n"), ("template", "{|}")]
)
def test_a_rule_that_yields_nothing_has_no_text(mode: ReplaceMode, text: str) -> None:
    assert _replace.render_replace_text(mode, text, _RNG) is None


# --------------------------------------------------------------------------- #
# Scheduling
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_a_delivered_comment_is_scheduled_inside_the_rule_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = datetime.now(UTC)
    await _post_comment(monkeypatch, _EditStub(_edit_result()))

    row = await _row()
    assert row.status == "posted"
    assert row.replace_state == "pending"
    assert row.replace_due_at is not None
    # The fixed rng draws the low bound of the 5..15 minute rule.
    delay = datetime.fromisoformat(row.replace_due_at) - before
    assert timedelta(minutes=5) <= delay < timedelta(minutes=5, seconds=30)
    # Nothing is chosen or sent until the delay has run out.
    assert row.replace_text is None


@pytest.mark.asyncio
async def test_a_campaign_without_the_rule_schedules_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_edit_result())
    campaign_id = await _make_campaign(_CHANNEL, "acc-1")
    await _set_rule(campaign_id, enabled=False)
    monkeypatch.setattr(_seams, "execute", stub.execute)
    monkeypatch.setattr(_seams, "rng", _FixedRng())
    monkeypatch.setattr(_seams, "generate_text", _GenStub("a nice comment").generate_text)

    await engine.handle_new_post(NewPostEvent(channel=_CHANNEL, post_id=_POST, text="hello"))

    row = await _row()
    assert row.status == "posted"
    assert row.replace_state is None


@pytest.mark.asyncio
async def test_a_scheduling_fault_is_logged_and_never_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _boom(_channel: str, _post_id: int) -> None:
        raise RuntimeError

    monkeypatch.setattr(_replace, "fetch_comment", _boom)

    await _replace.schedule(_CHANNEL, _POST)

    assert await _logged("neurocomment_replace_schedule_failed") == {
        "channel": _CHANNEL,
        "post_id": _POST,
        "error_type": "RuntimeError",
    }


# --------------------------------------------------------------------------- #
# The pass
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_a_comment_is_left_alone_until_its_delay_runs_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_edit_result())
    await _post_comment(monkeypatch, stub)

    await _replace.review_due_replacements(datetime.now(UTC))

    assert stub.edits == []
    assert (await _row()).replace_state == "pending"


@pytest.mark.asyncio
async def test_a_due_comment_is_edited_by_its_author_into_the_rule_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_edit_result())
    await _post_comment(monkeypatch, stub)

    await _replace.review_due_replacements(await _due_clock())

    [(account_id, action)] = stub.edits
    assert account_id == "acc-1"
    assert (action.channel, action.message_id, action.text) == (
        _CHANNEL,
        555,
        "Hello, see my profile",
    )
    row = await _row()
    assert row.replace_state == "replaced"
    assert row.replaced_at is not None
    assert row.replace_text == "Hello, see my profile"
    # What was first sent stays on record beside what it became.
    assert row.comment_text == "a nice comment"
    assert await _logged("neurocomment_comment_replaced") == {"channel": _CHANNEL, "post_id": _POST}


@pytest.mark.asyncio
async def test_a_settled_comment_is_never_edited_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _EditStub(_edit_result())
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    await _replace.review_due_replacements(clock)
    await _replace.review_due_replacements(clock + timedelta(hours=1))

    assert len(stub.edits) == 1


@pytest.mark.asyncio
async def test_a_retry_sends_the_text_the_first_attempt_chose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The edit whose answer was lost may have landed, so the retry must not re-choose."""
    stub = _EditStub(_edit_result("unavailable"), _edit_result())
    campaign_id = await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    await _replace.review_due_replacements(clock)
    row = await _row()
    assert row.replace_state == "pending"
    # No connection is a wait, not a refusal: it costs no retry.
    assert row.replace_attempts == 0
    retry_at = datetime.fromisoformat(row.replace_due_at or "")
    assert retry_at == clock + timedelta(seconds=settings.neurocomment.replace_retry_seconds)

    # The operator rewrites the rule between the two attempts.
    await _set_rule(campaign_id, text="something else entirely")
    await _replace.review_due_replacements(retry_at)

    assert [action.text for _account, action in stub.edits] == [
        "Hello, see my profile",
        "Hello, see my profile",
    ]
    assert (await _row()).replace_state == "replaced"


@pytest.mark.parametrize(
    ("error_type", "reason"),
    [
        ("MessageEditTimeExpiredError", "edit_window_expired"),
        ("MessageIdInvalidError", "message_gone"),
        ("ChatWriteForbiddenError", "not_allowed"),
        ("UserBannedInChannelError", "not_allowed"),
        ("AccountNotFound", "account_gone"),
    ],
)
@pytest.mark.asyncio
async def test_a_refusal_that_cannot_change_gives_the_replacement_up(
    monkeypatch: pytest.MonkeyPatch,
    error_type: str,
    reason: str,
) -> None:
    stub = _EditStub(_edit_result("failed", error_type=error_type))
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    await _replace.review_due_replacements(clock)
    await _replace.review_due_replacements(clock + timedelta(hours=1))

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", reason)
    assert len(stub.edits) == 1
    assert await _logged("neurocomment_comment_replace_skipped") == {
        "channel": _CHANNEL,
        "post_id": _POST,
        "reason": reason,
    }


@pytest.mark.asyncio
async def test_an_unnamed_failure_is_retried_until_the_attempts_run_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings.neurocomment, "replace_max_attempts", 2)
    stub = _EditStub(_edit_result("failed", error_type="SomethingNewError"))
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    for hour in range(3):
        await _replace.review_due_replacements(clock + timedelta(hours=hour))

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", "retries_exhausted")
    assert len(stub.edits) == 2


@pytest.mark.asyncio
async def test_a_flood_wait_parks_the_account_and_waits_it_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_edit_result("flood_wait", flood_wait_seconds=900))
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    await _replace.review_due_replacements(clock)

    row = await _row()
    assert row.replace_state == "pending"
    assert datetime.fromisoformat(row.replace_due_at or "") == clock + timedelta(seconds=900)
    # A rate-limited account must not be picked for the next post either.
    assert _state.in_cooldown("acc-1", datetime.now(UTC) + timedelta(seconds=60))
    # Waiting out a flood costs no retry, and the cooled account is not asked again.
    await _replace.review_due_replacements(datetime.now(UTC) + timedelta(seconds=600))
    assert len(stub.edits) == 1
    assert (await _row()).replace_attempts == 0


@pytest.mark.asyncio
async def test_slow_mode_cools_only_that_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _EditStub(_edit_result("slow_mode_wait", flood_wait_seconds=300))
    await _post_comment(monkeypatch, stub)

    await _replace.review_due_replacements(await _due_clock())

    soon = datetime.now(UTC) + timedelta(seconds=60)
    assert _state.in_cooldown("acc-1", soon, _CHANNEL)
    assert not _state.in_cooldown("acc-1", soon)


@pytest.mark.asyncio
async def test_a_rule_switched_off_meanwhile_cancels_the_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_edit_result())
    campaign_id = await _post_comment(monkeypatch, stub)
    await _set_rule(campaign_id, enabled=False)

    await _replace.review_due_replacements(await _due_clock())

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", "rule_disabled")
    assert stub.edits == []


@pytest.mark.asyncio
async def test_a_rule_left_without_text_cancels_the_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _EditStub(_edit_result())
    campaign_id = await _post_comment(monkeypatch, stub)
    # The route refuses such a rule; a row written before that check must still not
    # make the pass send nothing.
    empty = CampaignReplaceRule.model_construct(
        enabled=True, delay_min_minutes=5, delay_max_minutes=15, mode="template", text="{|}"
    )
    await update_campaign_replace_rule(campaign_id, empty)

    await _replace.review_due_replacements(await _due_clock())

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", "rule_disabled")
    assert stub.edits == []


@pytest.mark.asyncio
async def test_a_deleted_comment_is_not_edited(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _EditStub(_edit_result())
    await _post_comment(monkeypatch, stub)
    await mark_comments_deleted(_CHANNEL, [555])

    await _replace.review_due_replacements(await _due_clock())

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", "comment_deleted")
    assert stub.edits == []


@pytest.mark.asyncio
async def test_a_comment_past_the_edit_window_is_not_tried(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _EditStub(_edit_result())
    await _post_comment(monkeypatch, stub)

    await _replace.review_due_replacements(datetime.now(UTC) + timedelta(hours=48))

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", "edit_window_expired")
    assert stub.edits == []


@pytest.mark.asyncio
async def test_the_edit_window_starts_at_the_delivery_not_at_the_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reply mode can hold a post two hours before commenting; that wait is not age."""
    stub = _EditStub(_edit_result())
    await _post_comment(monkeypatch, stub)
    row = await _row()
    assert row.replace_scheduled_at is not None
    delivered = datetime.fromisoformat(row.replace_scheduled_at)
    claimed = delivered - timedelta(hours=2)
    with _get_engine().begin() as connection:
        connection.exec_driver_sql(
            "UPDATE neurocomment_comments SET created_at = ?", (claimed.isoformat(),)
        )

    # 47 hours after the delivery is 49 after the claim: still inside Telegram's window.
    await _replace.review_due_replacements(delivered + timedelta(hours=47))

    assert (await _row()).replace_state == "replaced"


@pytest.mark.asyncio
async def test_a_deleted_account_gives_the_replacement_up(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _EditStub(_seams.NeurocommentAccountDeletedError("acc-1"))
    await _post_comment(monkeypatch, stub)

    await _replace.review_due_replacements(await _due_clock())

    row = await _row()
    assert (row.replace_state, row.replace_reason) == ("skipped", "account_gone")


@pytest.mark.parametrize(
    "busy",
    [_seams.NeurocommentAccountUnavailableError("acc-1"), _seams.NeurocommentPreDispatchError()],
)
@pytest.mark.asyncio
async def test_an_account_busy_elsewhere_is_tried_again_later(
    monkeypatch: pytest.MonkeyPatch,
    busy: Exception,
) -> None:
    stub = _EditStub(busy, _edit_result())
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    await _replace.review_due_replacements(clock)
    row = await _row()
    assert (row.replace_state, row.replace_attempts) == ("pending", 0)

    await _replace.review_due_replacements(clock + timedelta(hours=1))
    assert (await _row()).replace_state == "replaced"


@pytest.mark.asyncio
async def test_a_busy_account_never_runs_the_retries_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings.neurocomment, "replace_max_attempts", 2)
    stub = _EditStub(_seams.NeurocommentAccountUnavailableError("acc-1"))
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    for hour in range(6):
        await _replace.review_due_replacements(clock + timedelta(hours=hour))

    assert (await _row()).replace_state == "pending"


@pytest.mark.asyncio
async def test_a_paused_campaign_holds_its_edits_until_it_runs_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_edit_result())
    campaign_id = await _post_comment(monkeypatch, stub)
    clock = await _due_clock()
    await set_campaign_status(campaign_id, "paused")

    await _replace.review_due_replacements(clock)
    assert stub.edits == []
    assert (await _row()).replace_state == "pending"

    await set_campaign_status(campaign_id, "active")
    await _replace.review_due_replacements(clock + timedelta(hours=1))
    assert (await _row()).replace_state == "replaced"


@pytest.mark.asyncio
async def test_a_comment_whose_scheduling_was_lost_is_picked_up_by_the_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _lost(_channel: str, _post_id: int) -> None:
        return None

    stub = _EditStub(_edit_result())
    real = _replace.schedule
    monkeypatch.setattr(_replace, "schedule", _lost)
    await _post_comment(monkeypatch, stub)
    monkeypatch.setattr(_replace, "schedule", real)
    assert (await _row()).replace_state is None

    await _replace.review_due_replacements(datetime.now(UTC))

    row = await _row()
    assert row.replace_state == "pending"
    assert row.replace_due_at is not None


@pytest.mark.asyncio
async def test_two_attempts_with_different_texts_keep_the_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _post_comment(monkeypatch, _EditStub(_edit_result()))

    first = await begin_comment_replace_attempt(_CHANNEL, _POST, "first")
    second = await begin_comment_replace_attempt(_CHANNEL, _POST, "second")

    assert (first, second) == ("first", "first")


@pytest.mark.asyncio
async def test_a_stopped_runtime_ends_the_pass_and_keeps_the_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(_seams.NeurocommentLeaseRevokedError())
    await _post_comment(monkeypatch, stub)

    with pytest.raises(_seams.NeurocommentLeaseRevokedError):
        await _replace.review_due_replacements(await _due_clock())

    # Still owed: the next start picks it up with the text already chosen.
    row = await _row()
    assert row.replace_state == "pending"
    assert row.replace_text == "Hello, see my profile"


@pytest.mark.asyncio
async def test_an_unexpected_fault_costs_the_row_a_retry_not_the_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _EditStub(ValueError("boom"), _edit_result())
    await _post_comment(monkeypatch, stub)
    clock = await _due_clock()

    await _replace.review_due_replacements(clock)

    assert (await _row()).replace_state == "pending"
    assert await _logged("neurocomment_comment_replace_failed") == {
        "channel": _CHANNEL,
        "post_id": _POST,
        "error_type": "ValueError",
    }
    await _replace.review_due_replacements(clock + timedelta(hours=1))
    assert (await _row()).replace_state == "replaced"


# --------------------------------------------------------------------------- #
# The loop
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_the_loop_outlives_a_failed_pass_and_ends_with_its_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    faults: list[Exception] = [RuntimeError(), _seams.NeurocommentLeaseRevokedError()]
    passes = 0

    async def _pass(_now: datetime) -> None:
        nonlocal passes
        passes += 1
        raise faults.pop(0)

    monkeypatch.setattr(_replace, "review_due_replacements", _pass)

    await _replace.replace_loop()

    assert passes == 2
    assert await _logged("neurocomment_sweep_failed") == {
        "stage": "comment_replace",
        "error_type": "RuntimeError",
    }


@pytest.mark.asyncio
async def test_the_loop_runs_only_while_its_owner_does(monkeypatch: pytest.MonkeyPatch) -> None:
    started = asyncio.Event()
    cancelled = False

    async def _pass(_now: datetime) -> None:
        nonlocal cancelled
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled = True
            raise

    monkeypatch.setattr(_replace, "review_due_replacements", _pass)

    async with _replace.running():
        await started.wait()
        assert not cancelled

    assert cancelled


@pytest.mark.asyncio
async def test_a_zero_tick_switches_the_loop_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings.neurocomment, "replace_tick_seconds", 0.0)
    passes = 0

    async def _pass(_now: datetime) -> None:
        nonlocal passes
        passes += 1

    monkeypatch.setattr(_replace, "review_due_replacements", _pass)

    async with _replace.running():
        await asyncio.to_thread(lambda: None)

    assert passes == 0


@pytest.mark.asyncio
async def test_the_sweep_owner_runs_the_replace_loop_for_as_long_as_the_sweep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings.neurocomment, "replace_tick_seconds", 0.01)
    sweep_may_end = asyncio.Event()
    replaced = asyncio.Event()
    leased: list[bool] = []

    async def _sweep() -> None:
        await sweep_may_end.wait()

    async def _pass(_now: datetime) -> None:
        # The loop inherits the sweep's lease: a seam call made here is fenced by it.
        leased.append(_seams._GENERATION_CURRENT.get() is not None)
        replaced.set()

    monkeypatch.setattr(_runtime, "_sweep_loop", _sweep)
    monkeypatch.setattr(_replace, "review_due_replacements", _pass)
    monkeypatch.setattr(_replace.asyncio, "sleep", _REAL_SLEEP)

    owner = asyncio.create_task(_runtime._run_owned_sweep("acc-1", 1))
    await asyncio.wait_for(replaced.wait(), timeout=5.0)
    sweep_may_end.set()
    await asyncio.wait_for(owner, timeout=5.0)

    assert leased[0] is True
    passes = len(leased)
    await _REAL_SLEEP(0.05)
    assert len(leased) == passes
