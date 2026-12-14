"""The target driver: every page and worker of a window wears the account identity.

The worker half is the point of the whole mechanism — WebK builds ``initConnection``
inside its MTProto worker, which a page-level override never reaches — so these tests
pin that a worker target is injected on its OWN session, and that a target is resumed
afterwards — a target left paused is a tab that never loads for the operator. The one
exception is a worker that could not be dressed: it is never resumed, and the browser is
closed instead, because it may be the worker that sends ``initConnection``.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from core.web_login import _cdp, _targets
from core.web_login._cdp import CdpError
from core.web_login._targets import TargetDriver
from core.web_login.fingerprint import LocaleRejectedError, fingerprint_for, worker_init_script

_FINGERPRINT = fingerprint_for("acct-1", "DE")
_RESUME = "Runtime.runIfWaitingForDebugger"
_CLOSE = "Browser.close"


def attached(session_id: str, kind: str, *, waiting: bool = True) -> dict[str, Any]:
    return {
        "method": "Target.attachedToTarget",
        "params": {
            "sessionId": session_id,
            "targetInfo": {"type": kind, "targetId": session_id},
            "waitingForDebugger": waiting,
        },
    }


class _Session:
    def __init__(
        self,
        events: list[dict[str, Any]] | None = None,
        fail_methods: frozenset[str] = frozenset(),
        hang_methods: frozenset[str] = frozenset(),
    ) -> None:
        self.commands: list[tuple[str, dict[str, object], str | None]] = []
        self._events = list(events or [])
        self._fail = fail_methods
        self._hang = hang_methods
        self.closed = False

    async def send_command(
        self,
        method: str,
        params: dict[str, object] | None = None,
        *,
        session_id: str | None = None,
    ) -> dict[str, object]:
        if method in self._hang:
            # A real target that never answers: the reply future is simply never
            # resolved, exactly as a paused service worker leaves it.
            await asyncio.Event().wait()
        if method in self._fail:
            msg = f"{method} refused"
            raise CdpError(msg)
        self.commands.append((method, params or {}, session_id))
        return {"result": {}}

    async def next_target_event(self, wait_seconds: float) -> dict[str, Any] | None:
        if self._events:
            return self._events.pop(0)
        await asyncio.sleep(min(wait_seconds, 0.02))
        return None

    def sent(self, method: str) -> list[tuple[dict[str, object], str | None]]:
        return [(p, s) for m, p, s in self.commands if m == method]


def _driver(session: _Session, **kwargs: Any) -> TargetDriver:
    return TargetDriver(session, _FINGERPRINT, **kwargs)  # ty: ignore[invalid-argument-type]


@pytest.mark.asyncio
async def test_first_page_session_arms_auto_attach_and_returns_the_page() -> None:
    session = _Session(events=[attached("P1", "page")])

    page = await _driver(session).first_page_session()

    assert page == "P1"
    auto = session.sent("Target.setAutoAttach")
    # Armed at browser level, then cascaded onto the page so ITS workers pause too.
    assert auto[0][1] is None
    assert auto[1][1] == "P1"
    assert all(params["waitForDebuggerOnStart"] is True for params, _s in auto)
    assert session.sent(_RESUME)[0][1] == "P1"


@pytest.mark.asyncio
async def test_a_refused_locale_ends_the_wait_at_once_and_says_so() -> None:
    """Every page of the window would be refused alike; the caller retries elsewhere.

    Reported as ``LocaleRejectedError``, not the generic "never attached a page"
    after the whole first-page timeout. The page is not resumed (it would run undressed):
    it is closed.
    """
    session = _Session(
        events=[attached("P1", "page")],
        fail_methods=frozenset({"Emulation.setLocaleOverride"}),
    )
    started = time.monotonic()

    with pytest.raises(LocaleRejectedError):
        await _driver(session).first_page_session()

    assert time.monotonic() - started < _targets._FIRST_PAGE_TIMEOUT / 4
    assert session.sent(_RESUME) == []
    assert session.sent("Target.closeTarget") == [({"targetId": "P1"}, None)]


@pytest.mark.asyncio
async def test_a_worker_is_injected_on_its_own_session_then_resumed() -> None:
    session = _Session(events=[attached("W1", "shared_worker"), attached("P1", "page")])

    await _driver(session).first_page_session()

    injected = [
        (params, target) for params, target in session.sent("Runtime.evaluate") if target == "W1"
    ]
    assert injected, "the worker was never dressed"
    assert injected[0][0]["expression"] == worker_init_script(_FINGERPRINT)
    # Injected BEFORE the worker was let go, or its script would already have run.
    methods = [m for m, _p, s in session.commands if s == "W1"]
    assert methods.index("Runtime.evaluate") < methods.index(_RESUME)


@pytest.mark.asyncio
async def test_a_worker_is_dressed_by_the_script_alone_and_no_other_cdp_command() -> None:
    """The client hints reach a worker in script, never over ``Network``.

    Measured on a real browser: a target that is PAUSED on start does not have to answer
    anything. A service worker answers neither ``Network.setUserAgentOverride`` nor
    ``Runtime.evaluate`` — so every extra command on this path is another full transport
    timeout of a paused target inside the login budget, and the round that added the
    ``Network`` one turned a 30 s stall into a 60 s one and cost a live login its session.
    """
    session = _Session(events=[attached("W1", "shared_worker"), attached("P1", "page")])

    await _driver(session).first_page_session()

    worker_methods = [method for method, _p, s in session.commands if s == "W1"]
    assert worker_methods == ["Runtime.evaluate", _RESUME]
    assert session.sent("Network.setUserAgentOverride") == []
    # The hints are in the script instead, so removing the command loses nothing.
    assert "userAgentData" in worker_init_script(_FINGERPRINT)


@pytest.mark.asyncio
async def test_a_worker_that_never_answers_closes_the_browser_within_the_dressing_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A paused worker we cannot dress must cost a moment, and must never run undressed.

    Live, one command that never returned held a paused worker for the transport's whole
    30 s while every later attach queued behind it — the page reached its QR screen 33 s
    late and the 90 s drive deadline fired with no login. The bound keeps that impossible;
    and since the worker may be the one that sends ``initConnection``, running it bare
    would show Telegram the operator's machine, so the browser is closed instead.
    """
    monkeypatch.setattr(_targets, "_DRESS_TIMEOUT", 0.05)
    session = _Session(
        events=[attached("W1", "shared_worker"), attached("P1", "page")],
        hang_methods=frozenset({"Runtime.evaluate"}),
    )

    started = time.monotonic()
    # Bounded here too: a hung test is a worse regression signal than a red one.
    with pytest.raises(CdpError):
        await asyncio.wait_for(_driver(session).first_page_session(), 5.0)
    elapsed = time.monotonic() - started

    assert elapsed < 1.0
    assert session.sent(_CLOSE) == [({}, None)]
    assert all(target != "W1" for _p, target in session.sent(_RESUME))


def test_the_dressing_bound_is_far_below_the_transports_command_timeout() -> None:
    """``_cdp._COMMAND_TIMEOUT`` bounds a dead browser; it is the wrong clock here.

    Dressing runs only against a target that is paused on loopback, where a round trip
    is milliseconds — so the bound can be orders of magnitude tighter than the transport's
    without ever cutting a healthy command short.
    """
    assert _targets._DRESS_TIMEOUT <= 5.0
    assert _targets._DRESS_TIMEOUT * 5 < _cdp._COMMAND_TIMEOUT


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["worker", "shared_worker"])
async def test_every_worker_flavour_is_dressed(kind: str) -> None:
    session = _Session(events=[attached("W1", kind), attached("P1", "page")])

    await _driver(session).first_page_session()

    assert any(target == "W1" for _p, target in session.sent("Runtime.evaluate"))


@pytest.mark.asyncio
async def test_a_service_worker_is_let_go_without_being_dressed() -> None:
    """WebK's own service worker is skipped outright, not attempted and timed out.

    Measured on Chrome 148: a service_worker paused on start answers no CDP command at
    all, so every attempt burned the whole dressing deadline — seconds on each window
    launch — and resumed it undressed regardless. It sends no ``initConnection``, so it
    is absent from Telegram's session record, and its requests still leave through the
    account's proxy. Trying is pure cost, so the attempt is gone; only the resume stays.
    """
    # Two independent hooks, because either one alone passes when the other is broken.
    # The fake blocks a hung method BEFORE recording it, so the command list cannot see
    # an attempt that stalls — only the clock can — while a dressing call that ANSWERS
    # is invisible to the clock and shows up only in the list.
    hung = _Session(
        events=[attached("SW", "service_worker"), attached("P1", "page")],
        hang_methods=frozenset({"Runtime.evaluate", "Network.setUserAgentOverride"}),
    )
    started = time.monotonic()
    page = await asyncio.wait_for(_driver(hung).first_page_session(), 10.0)
    elapsed = time.monotonic() - started

    assert page == "P1"
    # Attempting it would burn the whole dressing deadline here, as it does live.
    assert elapsed < 1.0
    assert [target for _p, target in hung.sent(_RESUME)] == ["SW", "P1"]

    answering = _Session(events=[attached("SW", "service_worker"), attached("P1", "page")])
    await _driver(answering).first_page_session()

    # Nothing at all is addressed to the service worker except letting it go.
    assert [m for m, _p, s in answering.commands if s == "SW"] == [_RESUME]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["worker", "shared_worker"])
async def test_an_undressed_worker_is_never_resumed_and_the_browser_is_closed(kind: str) -> None:
    """The worker sends ``initConnection``; resumed bare, it reports the real machine.

    The launch fails with it (the caller then kills the process it spawned), and nothing
    is addressed to the worker after the failed dressing — above all not the resume.
    """
    session = _Session(
        events=[attached("W1", kind), attached("P1", "page")],
        fail_methods=frozenset({"Runtime.evaluate"}),
    )

    with pytest.raises(CdpError):
        await _driver(session).first_page_session()

    assert session.sent(_CLOSE) == [({}, None)]
    assert [m for m, _p, s in session.commands if s == "W1"] == []


@pytest.mark.asyncio
async def test_the_worker_stays_paused_when_closing_the_browser_also_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A browser that does not answer ``Browser.close`` still never gets the worker run."""
    monkeypatch.setattr(_targets, "_DRESS_TIMEOUT", 0.05)
    session = _Session(
        events=[attached("W1", "worker"), attached("P1", "page")],
        fail_methods=frozenset({"Runtime.evaluate"}),
        hang_methods=frozenset({_CLOSE}),
    )

    with pytest.raises(CdpError):
        await asyncio.wait_for(_driver(session).first_page_session(), 5.0)

    assert session.sent(_RESUME) == []


@pytest.mark.asyncio
async def test_a_later_undressed_worker_closes_the_browser_too() -> None:
    """A reload's fresh worker is held to the same rule by the background driver."""
    session = _Session(
        events=[attached("P1", "page")], fail_methods=frozenset({"Runtime.evaluate"})
    )
    driver = _driver(session)
    await driver.first_page_session()
    driver.start()
    try:
        session._events.append(attached("W2", "worker"))
        for _ in range(50):
            await asyncio.sleep(0.01)
            if session.sent(_CLOSE):
                break
    finally:
        await driver.aclose()

    assert session.sent(_CLOSE) == [({}, None)]
    assert all(target != "W2" for _p, target in session.sent(_RESUME))


@pytest.mark.asyncio
async def test_a_target_that_is_not_waiting_is_not_resumed() -> None:
    session = _Session(events=[attached("P1", "page", waiting=False)])

    await _driver(session).first_page_session()

    assert session.sent(_RESUME) == []


@pytest.mark.asyncio
async def test_page_scripts_are_installed_on_the_page() -> None:
    session = _Session(events=[attached("P1", "page")])

    await _driver(session, page_scripts=("window.__x=1;",)).first_page_session()

    sources = [p.get("source") for p, _s in session.sent("Page.addScriptToEvaluateOnNewDocument")]
    assert "window.__x=1;" in sources


@pytest.mark.asyncio
async def test_the_background_driver_dresses_workers_that_appear_later() -> None:
    session = _Session(events=[attached("P1", "page")])
    driver = _driver(session)
    await driver.first_page_session()
    driver.start()
    try:
        # A reload spawns a fresh worker long after the launch call returned.
        session._events.append(attached("W2", "worker"))
        for _ in range(50):
            await asyncio.sleep(0.01)
            if any(target == "W2" for _p, target in session.sent("Runtime.evaluate")):
                break
    finally:
        await driver.aclose()

    assert any(target == "W2" for _p, target in session.sent("Runtime.evaluate"))


@pytest.mark.asyncio
async def test_first_page_session_raises_when_no_page_ever_attaches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("core.web_login._targets._FIRST_PAGE_TIMEOUT", 0.05)
    session = _Session(events=[attached("W1", "worker")])

    with pytest.raises(CdpError):
        await _driver(session).first_page_session()


@pytest.mark.asyncio
async def test_a_page_whose_dressing_is_cut_short_by_aclose_is_never_resumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing the driver mid-dressing must not let the half-dressed page run.

    The cancellation passes the ``except`` (it is not a dressing failure) and lands in the
    ``finally`` that resumes a paused target — which would run a page whose overrides never
    finished, as the operator's real machine.
    """
    monkeypatch.setattr(_targets, "_DRESS_TIMEOUT", 5.0)
    session = _Session(
        events=[attached("P1", "page")], hang_methods=frozenset({"Emulation.setTimezoneOverride"})
    )
    driver = _driver(session)
    driver.start()
    for _ in range(100):
        await asyncio.sleep(0.01)
        if session.sent("Emulation.setUserAgentOverride"):
            break

    await driver.aclose()

    assert session.sent(_RESUME) == []


class _VanishingWorker(_Session):
    """A shared worker Chrome tore down between attaching it and our dressing command."""

    def __init__(self, kind: str, *, still_listed: bool) -> None:
        super().__init__(events=[attached("W1", kind), attached("P1", "page")])
        self._listed = still_listed

    async def send_command(
        self, method: str, params: dict[str, object] | None = None, *, session_id: str | None = None
    ) -> dict[str, object]:
        if method == "Runtime.evaluate" and session_id == "W1":
            msg = "CDP command failed (-32001): Session with given id not found."
            raise CdpError(msg)
        reply = await super().send_command(method, params, session_id=session_id)
        if method == "Target.getTargets":
            listed = [{"targetId": "W1", "type": "shared_worker"}] if self._listed else []
            return {"targetInfos": [{"targetId": "P1", "type": "page"}, *listed]}
        return reply


@pytest.mark.asyncio
async def test_a_shared_worker_that_is_already_gone_does_not_close_the_window() -> None:
    """Live 2026-12-14: WebK's shared worker vanished before it could be dressed.

    Its session was gone (-32001), so nothing of it can run; closing the browser over it
    only cost the operator the window, on every launch.
    """
    session = _VanishingWorker("shared_worker", still_listed=False)

    page = await _driver(session).first_page_session()

    assert page == "P1"
    assert session.sent(_CLOSE) == []
    assert all(target != "W1" for _p, target in session.sent(_RESUME))


@pytest.mark.asyncio
@pytest.mark.parametrize(("kind", "listed"), [("shared_worker", True), ("worker", False)])
async def test_a_lost_session_closes_the_browser_unless_the_worker_is_provably_gone(
    kind: str, *, listed: bool
) -> None:
    """Still listed, or a dedicated worker (never listed by getTargets): fail closed."""
    session = _VanishingWorker(kind, still_listed=listed)

    with pytest.raises(CdpError):
        await _driver(session).first_page_session()

    assert session.sent(_CLOSE) == [({}, None)]
