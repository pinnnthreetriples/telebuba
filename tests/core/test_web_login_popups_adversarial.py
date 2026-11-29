"""The popup dressing order holds on the real CdpSession framing, and leaks no task error."""

from __future__ import annotations

import asyncio
import gc
import json
from typing import Any

import pytest

from core.web_login import _targets
from core.web_login._cdp import CdpError, CdpSession
from core.web_login._targets import TargetDriver
from core.web_login.fingerprint import fingerprint_for

_FP = fingerprint_for("acct-1", "DE")


class _SlowWriter:
    """A StreamWriter stand-in whose drain yields, recording each frame's command."""

    def __init__(self) -> None:
        self.methods: list[str] = []
        self.sessions: list[str | None] = []

    def write(self, data: bytes) -> None:
        length = data[1] & 0x7F
        offset = 2
        if length == 126:
            length = int.from_bytes(data[2:4], "big")
            offset = 4
        mask = data[offset : offset + 4]
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(data[offset + 4 :]))
        assert len(body) == length
        msg = json.loads(body)
        self.methods.append(msg["method"])
        self.sessions.append(msg.get("sessionId"))

    async def drain(self) -> None:
        await asyncio.sleep(0.001)

    def close(self) -> None: ...

    async def wait_closed(self) -> None: ...


@pytest.mark.asyncio
async def test_real_session_frames_leave_in_step_order_with_resume_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writer = _SlowWriter()
    session = CdpSession(asyncio.StreamReader(), writer)  # ty: ignore[invalid-argument-type]
    driver = TargetDriver(session, _FP, page_scripts=("1", "2", "3"))
    monkeypatch.setattr(_targets, "_DRESS_RETRY_TIMEOUT", 0.2)
    with pytest.raises(TimeoutError):
        await driver._dress_popup("P2")
    assert writer.methods == [
        "Target.setAutoAttach",
        "Emulation.setUserAgentOverride",
        "Emulation.setTimezoneOverride",
        "Emulation.setLocaleOverride",
        "Page.enable",
        "Page.addScriptToEvaluateOnNewDocument",
        "Page.addScriptToEvaluateOnNewDocument",
        "Page.addScriptToEvaluateOnNewDocument",
        "Page.addScriptToEvaluateOnNewDocument",
        "Runtime.runIfWaitingForDebugger",
    ]


@pytest.mark.asyncio
async def test_no_task_exception_is_left_unretrieved() -> None:
    """Every step refused at once: the first error is raised, the others are not leaked."""
    seen: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: seen.append(ctx))

    class _Refusing:
        closed = False

        async def send_command(self, method: str, *_args: object, **_kwargs: object) -> None:
            await asyncio.sleep(0)
            raise CdpError(method)

    driver = TargetDriver(_Refusing(), _FP)  # ty: ignore[invalid-argument-type]
    with pytest.raises(CdpError):
        await driver._dress_popup("P2")
    await asyncio.sleep(0.05)
    gc.collect()
    await asyncio.sleep(0.01)
    assert seen == []
