"""Add a second device to an account: its Telethon sign-in, and nothing else.

A new mobile device's pod is not touched here. Opening it would sign its Telegram app
in, and that asks Telegram for another login code while the one just spent still holds
the per-account pacing: the open would be refused seconds after the device was
recorded, or, on a slow boot, ask for a second code nobody chose to request. The pod is
the operator's own open (``mobile_emulator.open_account_mobile``), which waits out that
pause, or warming's preparation at a mobile stint's start.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from services.accounts.devices import sign_in_account_device

if TYPE_CHECKING:
    from schemas.accounts import AccountRead
    from schemas.device_fingerprint import DeviceType

__all__ = ["add_account_device"]


async def add_account_device(account_id: str, device_type: DeviceType) -> AccountRead:
    """Sign ``device_type`` in as the account's second authorization and record it.

    Only by the operator's explicit request: nothing calls this on its own.
    """
    return await sign_in_account_device(account_id, device_type)
