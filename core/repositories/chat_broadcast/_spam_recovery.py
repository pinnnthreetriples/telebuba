"""When an account's recovery from a spam block began — per account, shared by every campaign."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from core.db import _get_engine
from core.repositories.chat_broadcast._tables import _chat_broadcast_spam_recovery

if TYPE_CHECKING:
    from collections.abc import Iterable

_TABLE = _chat_broadcast_spam_recovery


def _mark(account_id: str, started_at_unix: int) -> None:
    statement = sqlite_insert(_TABLE).values(account_id=account_id, started_at_unix=started_at_unix)
    statement = statement.on_conflict_do_update(
        index_elements=[_TABLE.c.account_id], set_={"started_at_unix": started_at_unix}
    )
    with _get_engine().begin() as connection:
        connection.execute(statement)


async def mark_spam_recovery(account_id: str, started_at_unix: int) -> None:
    """Recovery began at ``started_at_unix``; a block that comes back starts it over."""
    await asyncio.to_thread(_mark, account_id, started_at_unix)


def _fetch(account_ids: list[str]) -> dict[str, int]:
    statement = select(_TABLE.c.account_id, _TABLE.c.started_at_unix).where(
        _TABLE.c.account_id.in_(account_ids)
    )
    with _get_engine().connect() as connection:
        return {str(key): int(value) for key, value in connection.execute(statement).all()}


async def fetch_spam_recovery(account_id: str) -> int | None:
    """When the account's recovery began, or ``None`` when it never had one."""
    return (await asyncio.to_thread(_fetch, [account_id])).get(account_id)


async def list_spam_recovery(account_ids: Iterable[str]) -> dict[str, int]:
    """The start of the recovery of each of ``account_ids`` that has one."""
    return await asyncio.to_thread(_fetch, list(account_ids))
