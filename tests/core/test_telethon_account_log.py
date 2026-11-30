"""Every Telethon log line names its account, so the operator can attribute it."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest

from core.config import settings
from core.logging import reset_logging_for_tests, setup_logging
from core.telegram_client import create_telegram_client
from schemas.device_fingerprint import DeviceFingerprint, TelegramClientProfile

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(settings.logging, "path", tmp_path / "debug.log")
    monkeypatch.setattr(settings.logging, "sentry_dsn", "")
    monkeypatch.setattr(settings.telegram, "session_dir", tmp_path / "sessions")
    monkeypatch.setattr(settings.telegram, "api_id", 111)
    monkeypatch.setattr(settings.telegram, "api_hash", "desktop-hash")
    reset_logging_for_tests()
    setup_logging()
    yield
    reset_logging_for_tests()


def _client(tmp_path: Path, account_id: str):
    device = DeviceFingerprint(
        account_id=account_id,
        platform="windows",
        device_model="Desktop",
        system_version="Windows 11",
        app_version="5.6.3 x64",
        lang_code="en",
        system_lang_code="en-US",
    )
    profile = TelegramClientProfile(
        account_id=account_id,
        session_path=str(tmp_path / f"{account_id}_session"),
        receive_updates=False,
        device=device,
    )
    return create_telegram_client(profile)


def test_a_client_logs_through_loggers_named_after_its_account(tmp_path: Path) -> None:
    client = _client(tmp_path, "acc-42")
    try:
        # Telethon fills ``_log`` lazily, one logger per module it logs from.
        names = {client._log[key].name for key in ("network", "client", "extensions")}
        assert all(name.startswith("telethon.acc-42") for name in names)
    finally:
        client.session.close()


def test_a_telethon_warning_on_the_console_shows_the_account(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = _client(tmp_path, "acc-42")
    try:
        client._log["network"].warning("Server closed the connection: 0 bytes read")
    finally:
        client.session.close()
    err = capsys.readouterr().err
    assert "telethon.acc-42" in err
    assert "Server closed the connection" in err


def test_other_loggers_keep_their_console_line(capsys: pytest.CaptureFixture[str]) -> None:
    logging.getLogger("core.x").warning("plain line")
    assert capsys.readouterr().err.strip() == "plain line"
