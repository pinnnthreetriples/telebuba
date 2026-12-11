"""Comment auto-replace migration body — a sibling of ``core.migration_steps``.

Its own module because ``core.migration_steps_neurocomment`` is at the file-size cap.
Idempotent, per the append-only migration contract in ``core.migrations``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.migration_steps import _sqlite_table_exists

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

# The operator's rule, stored on the campaign. NOT NULL with defaults for the reason the
# comment-mode pair is: a NULL switch would leave every reader deciding what "unset" means.
# ``replace_enabled`` defaults to off, which is what makes the upgrade behaviour-neutral.
_CAMPAIGN_COLUMNS = (
    ("replace_enabled", "BOOLEAN NOT NULL DEFAULT 0"),
    ("replace_delay_min_minutes", "INTEGER NOT NULL DEFAULT 5"),
    ("replace_delay_max_minutes", "INTEGER NOT NULL DEFAULT 15"),
    ("replace_mode", "VARCHAR NOT NULL DEFAULT 'template'"),
    ("replace_text", "VARCHAR NOT NULL DEFAULT ''"),
)
# One comment's own replacement. Nullable on purpose: NULL ``replace_state`` is a comment
# that was never scheduled (every row older than this migration, and every comment of a
# campaign with the rule off), and the due-row scan must not have to tell those apart.
_COMMENT_COLUMNS = (
    ("replace_state", "VARCHAR CHECK (replace_state IN ('pending','replaced','skipped'))"),
    ("replace_due_at", "VARCHAR"),
    ("replace_scheduled_at", "VARCHAR"),
    ("replace_text", "VARCHAR"),
    ("replace_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("replace_reason", "VARCHAR"),
    ("replaced_at", "VARCHAR"),
)


def _add_missing_columns(
    connection: Connection,
    table: str,
    columns: tuple[tuple[str, str], ...],
) -> None:
    # ``table`` is one of the two literals below, never caller input.
    rows = connection.exec_driver_sql(f"PRAGMA table_info({table})").mappings().all()
    existing = {str(row["name"]) for row in rows}
    for name, definition in columns:
        if name not in existing:
            connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _add_neurocomment_comment_replace(connection: Connection) -> None:
    if _sqlite_table_exists(connection, "neurocomment_campaigns"):
        _add_missing_columns(connection, "neurocomment_campaigns", _CAMPAIGN_COLUMNS)
    if not _sqlite_table_exists(connection, "neurocomment_comments"):
        return
    _add_missing_columns(connection, "neurocomment_comments", _COMMENT_COLUMNS)
    # Partial: the replace pass asks for the pending rows that are due, every tick, and
    # they are a sliver of an append-only table that keeps a quarter of history.
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_neurocomment_comments_replace_due "
        "ON neurocomment_comments(replace_due_at) WHERE replace_state = 'pending'",
    )
