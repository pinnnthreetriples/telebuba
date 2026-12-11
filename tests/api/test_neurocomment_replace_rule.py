"""The comment auto-replace rule route — its body is the rule, so its bounds are the route's."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

from core.db import configure_database, create_campaign, fetch_campaign
from schemas.neurocomment import CampaignCreate, CampaignReplaceRule

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi import FastAPI

_URL = "/api/v1/neurocomment/campaigns/c1/replace-rule"


def _client(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def _rule(**overrides: object) -> dict[str, object]:
    return {
        "enabled": True,
        "delay_min_minutes": 5,
        "delay_max_minutes": 15,
        "mode": "template",
        "text": "{Hello|Hi}, see my profile",
    } | overrides


@pytest.mark.asyncio
async def test_the_rule_reaches_the_service_as_sent(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, CampaignReplaceRule]] = []

    async def _fake(campaign_id: str, rule: CampaignReplaceRule) -> None:
        seen.append((campaign_id, rule))

    monkeypatch.setattr("services.neurocomment.update_campaign_replace_rule", _fake)
    async with _client(app) as client:
        resp = await client.put(_URL, json=_rule(mode="variants", text="one\ntwo"))

    assert resp.status_code == 204
    [(campaign_id, rule)] = seen
    assert campaign_id == "c1"
    assert rule == CampaignReplaceRule(
        enabled=True,
        delay_min_minutes=5,
        delay_max_minutes=15,
        mode="variants",
        text="one\ntwo",
    )


@pytest.mark.parametrize(
    "body",
    [
        # The delay range is a range.
        _rule(delay_min_minutes=20, delay_max_minutes=10),
        _rule(delay_min_minutes=0),
        # Past Telegram's edit window the edit could never land.
        _rule(delay_max_minutes=48 * 60),
        # An enabled rule with nothing to send would schedule every comment only to skip it.
        _rule(text="   "),
        _rule(mode="variants", text="\n \n"),
        # Options exist, yet one draw of them is empty.
        _rule(text="{|}"),
        _rule(text="{ |hello}"),
        _rule(mode="rewrite"),
        _rule(text="x" * 4001),
        _rule(surprise=1),
    ],
)
@pytest.mark.asyncio
async def test_a_rule_that_could_not_work_is_refused(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, object],
) -> None:
    async def _fake(campaign_id: str, rule: CampaignReplaceRule) -> None:  # noqa: ARG001
        pytest.fail("an invalid rule reached the service")

    monkeypatch.setattr("services.neurocomment.update_campaign_replace_rule", _fake)
    async with _client(app) as client:
        resp = await client.put(_URL, json=body)

    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_a_switched_off_rule_may_keep_an_empty_text(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake(campaign_id: str, rule: CampaignReplaceRule) -> None:  # noqa: ARG001
        return None

    monkeypatch.setattr("services.neurocomment.update_campaign_replace_rule", _fake)
    async with _client(app) as client:
        resp = await client.put(_URL, json=_rule(enabled=False, text=""))

    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_a_stored_rule_comes_back_on_the_campaign(app: FastAPI, tmp_path: Path) -> None:
    """Route to row to read model: the SPA reads the rule off the campaign it already loads."""
    configure_database(tmp_path / "telebuba.db")
    campaign = await create_campaign(CampaignCreate(name="Promo", prompt="mention X"))
    assert campaign.replace_enabled is False

    async with _client(app) as client:
        resp = await client.put(
            f"/api/v1/neurocomment/campaigns/{campaign.campaign_id}/replace-rule",
            json=_rule(delay_min_minutes=7, delay_max_minutes=9),
        )

    assert resp.status_code == 204
    stored = await fetch_campaign(campaign.campaign_id)
    assert stored is not None
    assert (
        stored.replace_enabled,
        stored.replace_delay_min_minutes,
        stored.replace_delay_max_minutes,
        stored.replace_mode,
        stored.replace_text,
    ) == (True, 7, 9, "template", "{Hello|Hi}, see my profile")
