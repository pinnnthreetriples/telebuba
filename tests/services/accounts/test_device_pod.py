"""Adding a mobile device never touches its pod, emulator on or off.

The Telethon second-device sign-in is a fake and the container layer the scripted one:
what is pinned is that the device is recorded and nothing is started for it (an open
would sign the app in, a second login code seconds after the first), and that the
pacing stamp of the device's own code stays for the open that follows.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from core.config import settings
from schemas.devices import SecondDeviceResult, SecondDeviceSignIn
from services.accounts import add_account_device
from services.accounts import devices as devices_module
from tests.services.accounts._mobile_support import _account, _Container, _fake_sign_in

if TYPE_CHECKING:
    from schemas.device_fingerprint import DeviceType


@pytest.fixture(autouse=True)
def _mobile_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings.telegram, "mobile_api_id", 6)
    monkeypatch.setattr(settings.telegram, "mobile_api_hash", "mobile-hash")


@pytest.mark.asyncio
@pytest.mark.usefixtures("mobile_enabled")
async def test_a_mobile_device_is_signed_in_and_no_pod_is_started_for_it(
    container: _Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _account(session_device="desktop")
    calls = _fake_sign_in(monkeypatch)

    account = await add_account_device("acc", "mobile")

    assert [c.device_type for c in calls] == ["mobile"]
    assert account.devices == ["desktop", "mobile"]
    assert container.steps == [], "the pod is the operator's open, never the device's"


@pytest.mark.asyncio
@pytest.mark.usefixtures("mobile_enabled", "container")
async def test_the_devices_code_pause_is_left_for_the_open_that_follows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _account(session_device="desktop")
    _fake_sign_in(monkeypatch)
    await add_account_device("acc", "mobile")

    with pytest.raises(devices_module.DeviceRefusedError) as refused:
        devices_module.claim_code_request("acc")

    assert refused.value.code == "device_code_cooldown"
    assert refused.value.retry_after_seconds


@pytest.mark.asyncio
@pytest.mark.usefixtures("mobile_enabled")
async def test_a_device_whose_pod_could_not_start_is_still_added_without_an_error(
    container: _Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No proxy: an open would refuse (``emulator_proxy_missing``), the device does not.
    await _account(session_device="desktop", proxy_type=None)
    _fake_sign_in(monkeypatch)

    account = await add_account_device("acc", "mobile")

    assert account.devices == ["desktop", "mobile"]
    assert container.steps == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("mobile_enabled")
async def test_a_refused_sign_in_adds_nothing(
    container: _Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _account(session_device="desktop")
    _fake_sign_in(monkeypatch, code="device_code_timeout")

    with pytest.raises(devices_module.DeviceRefusedError) as refused:
        await add_account_device("acc", "mobile")

    assert refused.value.code == "device_code_timeout"
    assert container.steps == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("mobile_enabled")
async def test_a_desktop_device_is_signed_in_the_same_way(
    container: _Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _account(session_device="mobile")
    calls: list[DeviceType] = []

    async def signed_in(request: SecondDeviceSignIn) -> SecondDeviceResult:
        calls.append(request.device_type)
        return SecondDeviceResult(account_id=request.account_id, device_type=request.device_type)

    monkeypatch.setattr(devices_module, "authorize_second_device", signed_in)

    await add_account_device("acc", "desktop")

    assert calls == ["desktop"]
    assert container.steps == []
