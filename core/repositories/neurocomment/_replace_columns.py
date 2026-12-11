"""Comment auto-replace columns (migration #128) — split from ``_tables`` for its size cap.

Functions, not module-level tuples: a SQLAlchemy ``Column`` belongs to exactly one
``Table``, so each table definition has to be handed objects of its own.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Column, Integer, String

if TYPE_CHECKING:
    from sqlalchemy.sql.schema import SchemaItem


def campaign_replace_columns() -> tuple[SchemaItem, ...]:
    """The operator's rule on ``neurocomment_campaigns``.

    Off by default. The delay is drawn per comment from the min..max range, and
    ``replace_mode`` says how ``replace_text`` is read — one ``{a|b}`` template, or one
    ready text per line.
    """
    return (
        Column("replace_enabled", Boolean, nullable=False, server_default="0"),
        Column("replace_delay_min_minutes", Integer, nullable=False, server_default="5"),
        Column("replace_delay_max_minutes", Integer, nullable=False, server_default="15"),
        Column("replace_mode", String, nullable=False, server_default="template"),
        Column("replace_text", String, nullable=False, server_default=""),
    )


def comment_replace_columns() -> tuple[SchemaItem, ...]:
    """One comment's replacement on ``neurocomment_comments``.

    NULL ``replace_state`` = never scheduled. ``replace_text`` is chosen and stored
    ahead of the edit, so a retry after a crash sends the same text.
    """
    return (
        Column("replace_state", String, nullable=True),
        Column("replace_due_at", String, nullable=True),
        Column("replace_scheduled_at", String, nullable=True),
        Column("replace_text", String, nullable=True),
        Column("replace_attempts", Integer, nullable=False, server_default="0"),
        Column("replace_reason", String, nullable=True),
        Column("replaced_at", String, nullable=True),
        CheckConstraint(
            "replace_state IS NULL OR replace_state IN ('pending', 'replaced', 'skipped')",
            name="ck_neurocomment_comments_replace_state",
        ),
    )
