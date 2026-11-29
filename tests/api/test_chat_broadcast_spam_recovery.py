"""The two spam-recovery settings travel through the campaign settings API and are bounded."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

if TYPE_CHECKING:
    from fastapi import FastAPI

_BASE = "/api/v1/chat-broadcast/campaigns"


def _client(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.asyncio
async def test_the_recovery_settings_default_save_and_read_back(app: FastAPI) -> None:
    async with _client(app) as client:
        created = (await client.post(_BASE, json={"name": "Crypto"})).json()
        cid = created["campaign_id"]
        before = (await client.get(f"{_BASE}/{cid}/settings")).json()
        saved = await client.put(
            f"{_BASE}/{cid}/settings",
            json={
                "expected_updated_at": before["updated_at"],
                "name": "Crypto",
                "settings": {"spam_quarantine_hours": 48, "spam_recovery_days": 7},
            },
        )
        after = (await client.get(f"{_BASE}/{cid}/settings")).json()

    defaults = (
        before["settings"]["spam_quarantine_hours"],
        before["settings"]["spam_recovery_days"],
    )
    assert defaults == (24, 3)
    assert saved.status_code == 200
    kept = (after["settings"]["spam_quarantine_hours"], after["settings"]["spam_recovery_days"])
    assert kept == (48, 7)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"spam_quarantine_hours": 0, "spam_recovery_days": 0}, 200),
        ({"spam_quarantine_hours": 720, "spam_recovery_days": 60}, 200),
        ({"spam_quarantine_hours": 721}, 422),
        ({"spam_quarantine_hours": -1}, 422),
        ({"spam_recovery_days": 61}, 422),
        ({"spam_recovery_days": -1}, 422),
    ],
)
async def test_the_recovery_settings_are_bounded(
    app: FastAPI, fields: dict[str, int], status: int
) -> None:
    async with _client(app) as client:
        cid = (await client.post(_BASE, json={"name": "Crypto"})).json()["campaign_id"]
        stamp = (await client.get(f"{_BASE}/{cid}/settings")).json()["updated_at"]
        saved = await client.put(
            f"{_BASE}/{cid}/settings",
            json={"expected_updated_at": stamp, "name": "Crypto", "settings": fields},
        )

    assert saved.status_code == status
