"""The suite runs on the settings defaults, whatever ``<SECTION>__*`` the shell exports."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import dotenv

from core.config import Settings, settings
from tests._hermetic_env import drop_ambient_settings, settings_env_prefixes

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_the_scanned_prefixes_are_the_ones_the_settings_sections_read() -> None:
    declared = {
        type(getattr(settings, name)).model_config["env_prefix"].upper()
        for name in Settings.model_fields
    }

    assert settings_env_prefixes() == declared


def test_only_settings_variables_are_dropped() -> None:
    env = {
        "EMULATOR__ENABLED": "true",
        "chat_broadcast__enabled": "true",
        "PATH": "/bin",
        "EMULATORS": "kept",
    }

    dropped = drop_ambient_settings(env)

    assert sorted(dropped) == ["EMULATOR__ENABLED", "chat_broadcast__enabled"]
    assert env == {"PATH": "/bin", "EMULATORS": "kept"}


def test_no_settings_variable_reaches_the_suite() -> None:
    prefixes = tuple(settings_env_prefixes())

    assert [name for name in os.environ if name.upper().startswith(prefixes)] == []


def test_a_dotenv_file_is_not_loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EMULATOR__ENABLED", raising=False)
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("EMULATOR__ENABLED=true\n", encoding="utf-8")

    dotenv.load_dotenv(dotenv_file, override=True)

    assert "EMULATOR__ENABLED" not in os.environ
