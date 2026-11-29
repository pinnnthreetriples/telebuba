"""A deleted account's spam-recovery mark must not outlive it (the table carries no FK)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from core.db import configure_database, create_account
from core.repositories import chat_broadcast as repository
from core.repositories.accounts import _delete_account
from schemas.accounts import AccountCreate

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.asyncio
async def test_deleting_an_account_drops_its_spam_recovery_mark(tmp_path: Path) -> None:
    """A re-import under the same id must not inherit a quarantine from its predecessor."""
    configure_database(tmp_path / "telebuba.db")
    for account_id in ("acc-gone", "acc-keep"):
        await create_account(AccountCreate(account_id=account_id))
        await repository.mark_spam_recovery(account_id, 1_000)

    await asyncio.to_thread(_delete_account, "acc-gone")

    assert await repository.fetch_spam_recovery("acc-gone") is None
    assert await repository.fetch_spam_recovery("acc-keep") == 1_000
