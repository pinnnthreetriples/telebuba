"""A page another page opened (a link, ``window.open``) is dressed, then runs — not frozen.

The @SpamBot appeal's "verify you are human" link is one: it opens
``telegram.org/captcha`` in a new tab. Measured on Chrome 148, such a target answers
no ``Emulation`` command while it is paused on start — the commands are queued and only
run once the target is resumed. Dressing it like any other page (each command awaited
before the resume) therefore burned both dressing deadlines and the tab was closed or
left frozen on "Loading...". CDP runs one session's commands in arrival order, so the
dressing is SENT in full, the resume last, and only then are the answers awaited.

The fake below plays Chrome's part: commands to a paused popup are held until its
resume arrives, then answered in order.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from core.web_login import _targets
from core.web_login._cdp import CdpError
from core.web_login._targets import TargetDriver
from core.web_login.fingerprint import fingerprint_for

_FINGERPRINT = fingerprint_for("acct-1", "DE")
_RESUME = "Runtime.runIfWaitingForDebugger"
_CLOSE_TARGET = "Target.closeTarget"
_LOCALE = "Emulation.setLocaleOverride"
_LOCALE_IN_EFFECT = "CDP command failed (-32000): Another locale override is already in effect"
_DRESSING = [
    "Target.setAutoAttach",
    "Emulation.setUserAgentOverride",
    "Emulation.setTimezoneOverride",
    _LOCALE,
    "Page.enable",
    "Page.addScriptToEvaluateOnNewDocument",
]


def attached(session_id: str, *, opener: str | None = None) -> dict[str, Any]:
    info: dict[str, Any] = {"type": "page", "targetId": session_id}
    if opener is not None:
        info["openerId"] = opener
    return {
        "method": "Target.attachedToTarget",
        "params": {"sessionId": session_id, "targetInfo": info, "waitingForDebugger": True},
    }


class _ChromeSession:
    """Records commands in arrival order; a paused popup answers only once resumed.

    ``fail`` refuses a method on the popups only: the launch's own page has no sibling.
    """

    def __init__(
        self,
        events: list[dict[str, Any]],
        *,
        popups: frozenset[str] = frozenset(),
        fail: dict[str, str] | None = None,
        never_answer: frozenset[str] = frozenset(),
    ) -> None:
        self.commands: list[tuple[str, dict[str, object], str | None]] = []
        self._events = list(events)
        self._popups = popups
        self._paused = set(popups)
        self._resumed: dict[str, asyncio.Event] = {sid: asyncio.Event() for sid in popups}
        self._fail = fail or {}
        self._never = never_answer
        self.closed = False
        self._in_flight = 0

    @property
    def idle(self) -> bool:
        return self._in_flight == 0

    async def send_command(
        self,
        method: str,
        params: dict[str, object] | None = None,
        *,
        session_id: str | None = None,
    ) -> dict[str, object]:
        self.commands.append((method, params or {}, session_id))
        self._in_flight += 1
        try:
            return await self._answer(method, session_id)
        finally:
            self._in_flight -= 1

    async def _answer(self, method: str, session_id: str | None) -> dict[str, object]:
        if session_id in self._never:
            await asyncio.Event().wait()
        if session_id in self._paused:
            if method == _RESUME:
                self._paused.discard(session_id)
                self._resumed[session_id].set()
            else:
                await self._resumed[session_id].wait()
        if method in self._fail and session_id in self._popups:
            raise CdpError(self._fail[method])
        return {"result": {}}

    async def next_target_event(self, wait_seconds: float) -> dict[str, Any] | None:
        if self._events:
            return self._events.pop(0)
        await asyncio.sleep(min(wait_seconds, 0.02))
        return None

    def methods_for(self, session_id: str) -> list[str]:
        return [m for m, _p, s in self.commands if s == session_id]


async def _open_popup(session: _ChromeSession, popup: str = "P2") -> None:
    """Launch on P1, then let the background driver meet ``popup`` until it settles.

    Settled = the popup was closed, or it was resumed and every command sent to it has
    been answered (the fake records a command when it arrives, so arrival alone is not it).
    """
    driver = TargetDriver(session, _FINGERPRINT)  # ty: ignore[invalid-argument-type]
    await driver.first_page_session()
    driver.start()
    try:
        session._events.append(attached(popup, opener="P1"))
        for _ in range(300):
            await asyncio.sleep(0.01)
            if _closed(session) or (_RESUME in session.methods_for(popup) and session.idle):
                break
        await asyncio.sleep(0.05)
    finally:
        await driver.aclose()


def _closed(session: _ChromeSession) -> list[dict[str, object]]:
    return [p for m, p, _s in session.commands if m == _CLOSE_TARGET]


@pytest.fixture(autouse=True)
def _short_deadlines(monkeypatch: pytest.MonkeyPatch) -> None:
    # Short enough that the old await-then-resume order would visibly time out here.
    monkeypatch.setattr(_targets, "_DRESS_TIMEOUT", 0.1)
    monkeypatch.setattr(_targets, "_DRESS_RETRY_TIMEOUT", 0.2)


@pytest.mark.asyncio
async def test_a_page_opened_by_a_page_is_dressed_then_resumed_not_closed() -> None:
    session = _ChromeSession([attached("P1")], popups=frozenset({"P2"}))

    await _open_popup(session)

    assert session.methods_for("P2") == [*_DRESSING, _RESUME]
    assert _closed(session) == []


@pytest.mark.asyncio
async def test_every_override_reaches_the_popup_before_its_resume() -> None:
    """Order is the safety: an override behind the resume would land after page code ran."""
    session = _ChromeSession([attached("P1")], popups=frozenset({"P2"}))

    await _open_popup(session)

    methods = session.methods_for("P2")
    assert methods.count(_RESUME) == 1
    assert methods[-1] == _RESUME


@pytest.mark.asyncio
async def test_a_popup_whose_dressing_is_refused_is_closed_at_once() -> None:
    """The accepted trade-off of sending the resume up front: a refusal closes the page.

    The resume is already queued behind the refused command, so the page cannot be held;
    it is closed on the first refusal instead of after the deadline.
    """
    session = _ChromeSession(
        [attached("P1")],
        popups=frozenset({"P2"}),
        fail={"Emulation.setTimezoneOverride": "refused"},
    )

    await _open_popup(session)

    assert _closed(session) == [{"targetId": "P2"}]


@pytest.mark.asyncio
async def test_a_popup_that_never_answers_is_closed_within_the_bound() -> None:
    session = _ChromeSession(
        [attached("P1")], popups=frozenset({"P2"}), never_answer=frozenset({"P2"})
    )
    started = time.monotonic()

    await _open_popup(session)

    assert time.monotonic() - started < 2.0
    assert _closed(session) == [{"targetId": "P2"}]


@pytest.mark.asyncio
async def test_a_page_with_no_opener_is_still_dressed_before_it_is_resumed() -> None:
    """The launch's own page keeps the strict order: nothing runs before it is dressed."""
    session = _ChromeSession([attached("P1")])

    await TargetDriver(session, _FINGERPRINT).first_page_session()  # ty: ignore[invalid-argument-type]

    assert session.methods_for("P1") == [*_DRESSING, _RESUME]


@pytest.mark.asyncio
async def test_a_locale_already_in_effect_in_a_shared_renderer_counts_as_dressed() -> None:
    """A same-site tab can share its opener's renderer, where the locale is per process.

    Every page of one window carries the same locale, so the override already in effect
    is this window's own: the page is dressed, not closed.
    """
    session = _ChromeSession(
        [attached("P1")], popups=frozenset({"P2"}), fail={_LOCALE: _LOCALE_IN_EFFECT}
    )

    await _open_popup(session)

    assert session.methods_for("P2") == [*_DRESSING, _RESUME]
    assert _closed(session) == []
