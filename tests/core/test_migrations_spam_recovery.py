"""Migration 127 — the ``chat_broadcast_spam_recovery`` table, and its ``create_all`` parity."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

import core.repositories.chat_broadcast._tables  # noqa: F401 - registers the tables
from core.db import _metadata
from core.migration_steps_chat_broadcast import _add_chat_broadcast_spam_recovery
from core.migrations import MIGRATIONS
from tests.core.test_migrations_scheduled_posts import _shape

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Engine

    _EngineFactory = Callable[[str], Engine]

_TABLE = "chat_broadcast_spam_recovery"
_STEP = _add_chat_broadcast_spam_recovery


@pytest.fixture
def created_engine(legacy_engine: _EngineFactory) -> Engine:
    engine = legacy_engine("created.db")
    _metadata.create_all(engine)
    return engine


@pytest.fixture
def migrated_engine(legacy_engine: _EngineFactory) -> Engine:
    engine = legacy_engine("migrated.db")
    with engine.begin() as connection:
        _STEP(connection)
    return engine


def test_the_registry_carries_the_migration_last_exactly_once_and_in_order() -> None:
    entries = [entry for entry in MIGRATIONS if entry[2] is _STEP]
    assert entries == [(127, "add_chat_broadcast_spam_recovery", _STEP)]
    assert MIGRATIONS[-1][0] == 127
    versions = [entry[0] for entry in MIGRATIONS]
    assert versions == sorted(versions)
    assert len(versions) == len(set(versions))


def test_created_and_migrated_tables_match(created_engine: Engine, migrated_engine: Engine) -> None:
    assert _shape(created_engine, _TABLE) == _shape(migrated_engine, _TABLE)


def test_the_migration_is_idempotent_and_keeps_its_rows(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO chat_broadcast_spam_recovery (account_id, started_at_unix)"
            " VALUES ('a1', 5)"
        )
    before = _shape(migrated_engine, _TABLE)

    with migrated_engine.begin() as connection:
        _STEP(connection)

    assert _shape(migrated_engine, _TABLE) == before
    with migrated_engine.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT account_id, started_at_unix FROM chat_broadcast_spam_recovery"
        ).all()
    assert [tuple(row) for row in rows] == [("a1", 5)]
