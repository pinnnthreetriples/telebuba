"""Migration #128 — the comment auto-replace columns on campaigns and comments.

Its own file rather than another case in ``test_schema_migrations.py``: that one is
within a few lines of the 700-line test cap.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.db import _get_engine  # type: ignore[attr-defined]
from core.migration_steps_comment_replace import _add_neurocomment_comment_replace

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

    from tests.core.conftest import _EngineFactory


def _columns(connection: Connection, table: str) -> dict[str, dict[str, object]]:
    return {
        str(row["name"]): dict(row)
        for row in connection.exec_driver_sql(f"PRAGMA table_info({table})").mappings()
    }


def test_migration_128_adds_the_rule_and_the_replacement_columns() -> None:
    engine = _get_engine()
    with engine.connect() as connection:
        campaigns = _columns(connection, "neurocomment_campaigns")
        comments = _columns(connection, "neurocomment_comments")
        versions = {
            int(row[0]) for row in connection.exec_driver_sql("SELECT version FROM schema_version")
        }
        indexes = {
            str(row[0])
            for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'index'",
            )
        }
    # The rule is the operator's stored decision: NOT NULL, and off until they say so.
    assert campaigns["replace_enabled"]["notnull"] == 1
    assert str(campaigns["replace_enabled"]["dflt_value"]).strip("'") == "0"
    assert str(campaigns["replace_delay_min_minutes"]["dflt_value"]).strip("'") == "5"
    assert str(campaigns["replace_delay_max_minutes"]["dflt_value"]).strip("'") == "15"
    assert str(campaigns["replace_mode"]["dflt_value"]).strip("'") == "template"
    # A comment that was never scheduled carries no state at all.
    assert comments["replace_state"]["notnull"] == 0
    assert comments["replace_attempts"]["notnull"] == 1
    assert {
        "replace_due_at",
        "replace_scheduled_at",
        "replace_text",
        "replace_reason",
        "replaced_at",
    } <= set(comments)
    assert "ix_neurocomment_comments_replace_due" in indexes
    assert 128 in versions


def test_migration_128_alters_tables_that_predate_the_columns(
    legacy_engine: _EngineFactory,
) -> None:
    """The only path that runs on the operator's database: existing rows keep working.

    An existing campaign comes out with the rule off, an existing comment unscheduled.
    The second call proves the PRAGMA guard, since a re-run ALTER would raise.
    """
    engine = legacy_engine("campaigns-pre-128.db")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE neurocomment_campaigns ("
            "  campaign_id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL, prompt VARCHAR NOT NULL,"
            "  status VARCHAR NOT NULL, created_at VARCHAR NOT NULL, updated_at VARCHAR NOT NULL"
            ")",
        )
        connection.exec_driver_sql(
            "CREATE TABLE neurocomment_comments ("
            "  channel VARCHAR NOT NULL, post_id INTEGER NOT NULL, campaign_id VARCHAR NOT NULL,"
            "  account_id VARCHAR NOT NULL, status VARCHAR NOT NULL, comment_text VARCHAR,"
            "  comment_msg_id INTEGER, created_at VARCHAR NOT NULL, updated_at VARCHAR NOT NULL,"
            "  PRIMARY KEY (channel, post_id)"
            ")",
        )
        connection.exec_driver_sql(
            "INSERT INTO neurocomment_campaigns VALUES ('c1', 'Promo', 'p', 'active', 't', 't')",
        )
        connection.exec_driver_sql(
            "INSERT INTO neurocomment_comments "
            "VALUES ('news', 7, 'c1', 'acc', 'posted', 'hi', 55, 't', 't')",
        )

        _add_neurocomment_comment_replace(connection)
        _add_neurocomment_comment_replace(connection)  # the "already there" branch.

    with engine.connect() as connection:
        rule = connection.exec_driver_sql(
            "SELECT replace_enabled, replace_delay_min_minutes, replace_delay_max_minutes, "
            "replace_mode, replace_text FROM neurocomment_campaigns",
        ).one()
        comment = connection.exec_driver_sql(
            "SELECT replace_state, replace_due_at, replace_attempts FROM neurocomment_comments",
        ).one()
    assert tuple(rule) == (0, 5, 15, "template", "")
    assert tuple(comment) == (None, None, 0)


def test_migration_128_is_a_no_op_without_the_tables(legacy_engine: _EngineFactory) -> None:
    engine = legacy_engine("empty-pre-128.db")
    with engine.begin() as connection:
        _add_neurocomment_comment_replace(connection)
        tables = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table'",
        ).all()
    assert tables == []
