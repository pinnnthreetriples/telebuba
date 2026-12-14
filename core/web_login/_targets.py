"""Keep every target of one launched browser wearing the account's fingerprint.

``Target.setAutoAttach`` with ``waitForDebuggerOnStart`` hands us each new page and
worker paused, before a line of its script has run. That pause is the whole point:
WebK builds ``initConnection`` inside its MTProto worker, and a page-level override
never crosses into a worker, so the identity has to be installed on the worker's own
session while it is still frozen.

New targets keep appearing for as long as the window lives — every reload spawns a
fresh worker, and the operator can open another tab — so :meth:`TargetDriver.start`
leaves a task running that dresses each one as it attaches. Two rules matter for the
operator: a paused target is a hung tab, so every attach is resumed even when dressing
it failed; and dressing failures are swallowed rather than killing the driver, because
a dead driver would freeze the next tab the operator opens.

Both rules are worth nothing without a clock on them, so dressing one target has its own
short deadline (:data:`_DRESS_TIMEOUT`). A CDP command that a target simply never answers
would otherwise hold that target paused for the transport's whole 30 s timeout — which is
not a hypothetical: it happened, several times over in one launch, and the login died.

The resume rule has one exception: a dedicated or shared worker that could not be dressed
is never let go, because the MTProto worker is the one that sends ``initConnection`` and an
undressed one shows Telegram the operator's real machine. The whole browser is closed
instead (:meth:`TargetDriver._end_window`) and the operator opens the window again.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import TYPE_CHECKING, cast

from core.web_login._cdp import CdpError
from core.web_login.fingerprint import (
    LocaleRejectedError,
    page_fingerprint_steps,
    worker_init_script,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.web_login._cdp import CdpSession
    from core.web_login.fingerprint import Fingerprint

_PAGE = "page"
# WebK's own service worker is deliberately NOT dressed. Measured on Chrome 148: a
# service_worker target paused on start answers no CDP command at all — not
# Runtime.evaluate, not Network.setUserAgentOverride — so every attempt spent the whole
# dressing deadline and resumed it undressed anyway, ~3 s on every window launch, and
# logged a warning that read like a fault. It serves WebK's media/background cache and
# its own logs; it sends no initConnection, so it is absent from Telegram's session
# record, and its requests still leave through the account's proxy. Resuming it at once
# costs nothing real. If a future Chrome starts answering, put the type back.
_SHARED_WORKER = "shared_worker"
_WORKER_TYPES = frozenset({"worker", _SHARED_WORKER})
# The CDP error for a session that no longer exists (its target detached or was destroyed).
# Live 2026-12-14: WebK's shared worker regularly vanishes between its attach and our
# dressing command, and closing the browser over it cost the operator the window.
_SESSION_GONE = "(-32001)"
_ATTACHED = "Target.attachedToTarget"
_AUTO_ATTACH: dict[str, object] = {
    "autoAttach": True,
    "waitForDebuggerOnStart": True,
    "flatten": True,
}
# How long to wait for the browser to attach its first page, and the idle poll the
# background driver parks on between attaches.
_FIRST_PAGE_TIMEOUT = 20.0
_EVENT_POLL = 1.0
# The whole budget for dressing ONE target, and the reason it exists: the target is
# PAUSED while we dress it, so every second spent here is a second WebK is not loading.
# A CDP command against a paused target on loopback answers in milliseconds — but a
# command a target does not implement can simply never answer, and one that did cost a
# live login its session by burning ``_cdp._COMMAND_TIMEOUT`` (30 s) per worker inside
# the 90 s the drive has to reach a signed-in screen. That global timeout is right for
# what it bounds (a dead browser); this path needs its own, three orders of magnitude
# above a real round trip and still far below anything the operator would notice.
_DRESS_TIMEOUT = 3.0
# A PAGE that could not be dressed in that bound gets one more try with a longer one before
# it is given up on: the first command after an attach is the one most often late (the
# renderer is still starting), and a login that dies on a slow start loses the account's
# window for nothing. Workers get no retry: they are frozen one at a time on the path of
# every page load and the whole browser is closed over them.
_DRESS_RETRY_TIMEOUT = 10.0
# A page ANOTHER page opened (a link with ``target=_blank``, ``window.open``) — @SpamBot's
# "verify you are human" link to ``telegram.org/captcha`` is one. Measured on Chrome 148:
# while such a target is paused on start it answers no ``Emulation`` command at all; the
# commands wait in its queue until it is resumed. Awaited one by one before the resume,
# they burned both deadlines above and the tab was closed or left frozen on "Loading...".
# CDP runs one session's commands in the order they arrive, so such a page gets its whole
# dressing SENT, then the resume, and only then are the answers awaited: every override is
# ahead of the resume, so it is in place before the page runs a line. The price: a command
# Chrome REFUSES no longer holds the page, whose resume is already queued behind it. The
# first refusal closes the page at once (``gather`` raises without waiting for the rest);
# what can run before the close lands is the start of its navigation, and that request
# already carries the account's UA and languages from the launch flags.
_OPENER = "openerId"
_RESUME = "Runtime.runIfWaitingForDebugger"

logger = logging.getLogger(__name__)


class TargetDriver:
    """Dresses every page/worker of one browser in ``fingerprint`` as it attaches."""

    def __init__(
        self,
        session: CdpSession,
        fingerprint: Fingerprint,
        *,
        page_scripts: tuple[str, ...] = (),
    ) -> None:
        self._session = session
        self._fingerprint = fingerprint
        self._page_scripts = page_scripts
        self._worker_script = worker_init_script(fingerprint)
        # Steps of a page's dressing already done, so a retry resumes instead of installing
        # the document-start scripts a second time.
        self._dressed_steps: dict[str, int] = {}
        self._task: asyncio.Task[None] | None = None
        self._locale_rejected: LocaleRejectedError | None = None

    async def first_page_session(self) -> str:
        """Turn on auto-attach and return the session id of the first page target.

        A locale the browser refuses ends the wait at once as :class:`LocaleRejectedError`:
        every page of this window would be refused the same way, so waiting out the
        timeout would only delay the caller's retry in another locale.
        """
        await self._session.send_command("Target.setAutoAttach", _AUTO_ATTACH)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _FIRST_PAGE_TIMEOUT
        while loop.time() < deadline:
            event = await self._session.next_target_event(_EVENT_POLL)
            if event is None:
                continue
            page = await self._handle(event)
            if page is not None:
                return page
            if self._locale_rejected is not None:
                raise self._locale_rejected
        msg = "Browser never attached a page target."
        raise CdpError(msg)

    def start(self) -> None:
        """Keep dressing targets in the background for the window's whole life."""
        self._task = asyncio.create_task(self._run())

    async def aclose(self) -> None:
        """Stop the background driver (the browser itself is left alone)."""
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _run(self) -> None:
        while not self._session.closed:
            event = await self._session.next_target_event(_EVENT_POLL)
            if event is None:
                continue
            with suppress(CdpError, OSError):
                await self._handle(event)

    async def _handle(self, event: dict) -> str | None:
        """Dress one attached target; return its id when it is a page, else ``None``."""
        if event.get("method") != _ATTACHED:
            return None
        params = event.get("params")
        if not isinstance(params, dict):
            return None
        session_id = params.get("sessionId")
        if not isinstance(session_id, str):
            return None
        target_info = params.get("targetInfo")
        kind = target_info.get("type") if isinstance(target_info, dict) else None
        page: str | None = None
        resume = bool(params.get("waitingForDebugger"))
        try:
            if kind == _PAGE:
                resume = await self._dress_a_page(session_id, target_info, paused=resume)
                page = session_id
            elif kind in _WORKER_TYPES:
                await asyncio.wait_for(self._dress_worker(session_id), _DRESS_TIMEOUT)
        except (CdpError, OSError, TimeoutError) as exc:
            # Logged, not swallowed silently: a stall here is invisible from the page,
            # and the last one was only ever found because it was in the log.
            logger.warning("Dressing a %s target failed (%r).", kind, exc)
            if isinstance(exc, LocaleRejectedError):
                self._locale_rejected = exc
            if kind == _SHARED_WORKER and await self._is_gone(target_info, exc):
                # Chrome tore it down before we got to it: nothing is left to run, so
                # there is nothing to fail closed over. It is not resumed either.
                logger.info("A shared worker was gone before it could be dressed.")
                resume = False
                return None
            if kind in _WORKER_TYPES:
                # Fail CLOSED, and harder than for a page: this may be the worker that
                # sends initConnection, so it is never resumed: the browser goes.
                resume = False
                await self._end_window()
                msg = f"An undressed {kind} target closed the browser."
                raise CdpError(msg) from exc
            # Fail CLOSED for a page too: an undressed page is never resumed, because
            # running it would show Telegram the operator's real machine. It is closed
            # instead, and stays paused (running nothing) if even that fails. The launch
            # then waits and refuses; a later tab simply disappears.
            resume = False
            await self._close_target(target_info)
        finally:
            self._dressed_steps.pop(session_id, None)
            await self._let_go(session_id, resume=resume)
        return page

    async def _let_go(self, session_id: str, *, resume: bool) -> None:
        """Resume a paused target, unless the driver is being cancelled.

        A cancellation (``aclose`` while the window goes) is not a dressing failure, so it
        passes the ``except`` above and lands here with ``resume`` still True — with the
        page's overrides cut short. Resuming it would run that half-dressed page as the
        operator's real machine; it stays paused instead, and goes with the window.
        """
        task = asyncio.current_task()
        if not resume or (task is not None and task.cancelling()):
            return
        with suppress(CdpError, OSError):
            await self._session.send_command(_RESUME, session_id=session_id)

    async def _close_target(self, target_info: object) -> None:
        """Close a page that could not be dressed; leave it paused if that fails too."""
        info = cast("dict[str, object]", target_info) if isinstance(target_info, dict) else {}
        target_id = info.get("targetId")
        if not isinstance(target_id, str):
            logger.warning("An undressed page has no target id; leaving it paused.")
            return
        try:
            await asyncio.wait_for(
                self._session.send_command("Target.closeTarget", {"targetId": target_id}),
                _DRESS_TIMEOUT,
            )
        except (CdpError, OSError, TimeoutError) as exc:
            logger.warning(
                "An undressed page could not be closed (%s); leaving it paused.",
                type(exc).__name__,
            )

    async def _is_gone(self, target_info: object, exc: BaseException) -> bool:
        """True only when the target's session is lost AND the browser no longer lists it.

        Anything short of that proof (another error, ``getTargets`` failing, the target
        still listed) is False, so the caller fails closed as before. Only shared workers
        ask: a dedicated worker is never in ``getTargets``, so its absence proves nothing.
        """
        info = cast("dict[str, object]", target_info) if isinstance(target_info, dict) else {}
        target_id = info.get("targetId")
        if not isinstance(exc, CdpError) or _SESSION_GONE not in str(exc) or not target_id:
            return False
        try:
            reply = await asyncio.wait_for(
                self._session.send_command("Target.getTargets"), _DRESS_TIMEOUT
            )
        except (CdpError, OSError, TimeoutError):
            return False
        listed = reply.get("targetInfos")
        if not isinstance(listed, list):
            return False
        return all(isinstance(t, dict) and t.get("targetId") != target_id for t in listed)

    async def _end_window(self) -> None:
        """Close the whole browser rather than let an undressed worker run.

        The worker itself is left paused, so it runs nothing even if this fails. Not
        ``Target.closeTarget`` on the worker: closing is not dependable for a dedicated
        worker's target, and WebK without its MTProto worker is a broken window anyway.
        ``Browser.close`` is the command the startup sweep already relies on; the browser
        may drop the socket before it answers, so its outcome is not awaited past the
        dressing bound.
        """
        logger.warning("A worker could not be dressed; closing the browser so it never runs.")
        with suppress(CdpError, OSError, TimeoutError):
            await asyncio.wait_for(self._session.send_command("Browser.close"), _DRESS_TIMEOUT)

    async def _dress_page_with_retry(self, session_id: str) -> None:
        """Dress a page; on a failure that is not the locale's, once more with more time."""
        try:
            await asyncio.wait_for(self._dress_page(session_id), _DRESS_TIMEOUT)
        except (CdpError, OSError, TimeoutError) as exc:
            if isinstance(exc, LocaleRejectedError):
                raise
            logger.warning("Dressing a page target failed (%r); retrying once.", exc)
            await asyncio.wait_for(self._dress_page(session_id), _DRESS_RETRY_TIMEOUT)

    async def _dress_a_page(self, session_id: str, target_info: object, *, paused: bool) -> bool:
        """Dress a page; return whether the caller still has to resume it.

        A page another page opened sends its resume behind its overrides (see
        :data:`_OPENER`), so nothing is left to resume; if that dressing then fails,
        the caller closes the page.
        """
        if paused and _opened_by_a_page(target_info):
            await self._dress_popup(session_id)
            return False
        await self._dress_page_with_retry(session_id)
        return paused

    async def _dress_popup(self, session_id: str) -> None:
        """Dress a page another page opened: all of it sent, then the resume, then awaited.

        Tasks created in order send in order: each writes its frame before it first yields,
        and the socket's write lock queues the rest first-in, first-out. Any refusal or a
        silence past the deadline raises, and the caller closes the page.
        """
        sends = [
            *(asyncio.ensure_future(step(session_id)) for step in self._page_steps(session_id)),
            asyncio.ensure_future(self._session.send_command(_RESUME, session_id=session_id)),
        ]
        try:
            await asyncio.wait_for(asyncio.gather(*sends), _DRESS_RETRY_TIMEOUT)
        finally:
            for send in sends:
                send.cancel()

    def _page_steps(self, session_id: str) -> list[Callable[[str], Awaitable[object]]]:
        # Cascade first: a page's own dedicated workers attach through ITS session, so
        # auto-attach has to be armed there before the page runs and spawns them.
        return [
            self._arm_workers,
            *(lambda _sid, step=step: step() for step in self._fingerprint_steps(session_id)),
            *(self._page_script(script) for script in self._page_scripts),
        ]

    async def _dress_page(self, session_id: str) -> None:
        # Every CDP command is its own step, so a retry resumes after the last one that was
        # acknowledged. One whose answer was merely late is sent again; the document-start
        # scripts are guarded in the page (``_scripts.once``) so that cannot install twice.
        steps = self._page_steps(session_id)
        for index, step in enumerate(steps):
            if index < self._dressed_steps.get(session_id, 0):
                continue
            await step(session_id)
            self._dressed_steps[session_id] = index + 1

    async def _arm_workers(self, session_id: str) -> None:
        await self._session.send_command(
            "Target.setAutoAttach", _AUTO_ATTACH, session_id=session_id
        )

    def _fingerprint_steps(self, session_id: str) -> list[Callable[[], Awaitable[object]]]:
        return page_fingerprint_steps(self._session, self._fingerprint, session_id=session_id)

    def _page_script(self, script: str) -> Callable[[str], Awaitable[None]]:
        async def install(session_id: str) -> None:
            await self._session.send_command(
                "Page.addScriptToEvaluateOnNewDocument", {"source": script}, session_id=session_id
            )

        return install

    async def _dress_worker(self, session_id: str) -> None:
        """Give a worker the SAME identity the page has, client hints included.

        ONE command, and it is the script: ``navigator.userAgentData`` is dressed inside
        the worker rather than over CDP. ``Emulation`` does not exist on a worker target,
        and ``Network.setUserAgentOverride`` sent to one never answers — a live run
        measured it burning the whole command timeout per worker while that worker sat
        paused on start, which cost the login its budget and the account its session.
        """
        response = await self._session.send_command(
            "Runtime.evaluate",
            {"expression": self._worker_script, "returnByValue": True},
            session_id=session_id,
        )
        # A script that threw is a worker that was NOT dressed, however politely the
        # command itself was answered.
        result = response.get("result")
        if isinstance(result, dict) and result.get("exceptionDetails"):
            msg = "The worker's identity script threw."
            raise CdpError(msg)


def _opened_by_a_page(target_info: object) -> bool:
    """True for a page another page opened: Chrome names the opener in its target info."""
    if not isinstance(target_info, dict):
        return False
    return bool(cast("dict[str, object]", target_info).get(_OPENER))
