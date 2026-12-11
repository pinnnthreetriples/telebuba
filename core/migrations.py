"""Tiny versioned SQLite migration registry.

Every schema change is a numbered, named migration that runs at most once per DB.
State lives in ``schema_version`` (one row per applied migration). Constraints:
no Alembic; each migration MUST be idempotent (``ADD COLUMN`` guarded by a
column-name check); append-only — never edit a migration in place.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from core.migration_steps import (
    _add_account_avatar,
    _add_account_bio,
    _add_account_premium,
    _add_account_proxy_geo,
    _add_account_twofa_password,
    _add_logs_indexes,
    _add_neurocomment_challenges,
    _add_neurocomment_comment_indexes,
    _add_neurocomment_runtime,
    _add_neurocomment_settings,
    _add_neurocomment_tables,
    _add_readiness_banned,
    _add_readiness_human_skipped,
    _add_unique_session_name_index,
    _add_users_table,
    _add_users_token_version,
    _add_warming_join_enabled,
    _add_warming_joined_channels,
    _add_warming_phase_columns,
    _add_warming_settings_gemini_tuning,
    _add_warming_settings_llm_columns,
    _add_warming_state_nc_handed_off,
    _add_warming_state_promoted_to_nc,
    _add_warming_state_reservation_token,
    _add_warming_state_run_id,
    _add_warming_state_runtime_columns,
    _add_warming_state_target_days,
    _add_warming_user_controls,
    _rename_proxy_type_http_to_https,
)
from core.migration_steps_access_reason import _add_readiness_access_lost_reason
from core.migration_steps_account_folders import _add_account_folders
from core.migration_steps_account_limits import _add_neurocomment_account_limits
from core.migration_steps_budget_reset import _reset_overshot_retry_budgets
from core.migration_steps_bulk_runs import _add_bulk_runs
from core.migration_steps_captcha_giveup import _add_readiness_captcha_giveup
from core.migration_steps_channel_activity import _add_campaign_channel_last_post
from core.migration_steps_channel_pause import _add_campaign_channel_pause
from core.migration_steps_channel_search import _add_warming_channel_search
from core.migration_steps_chat_broadcast import (
    _add_chat_broadcast_account_rest,
    _add_chat_broadcast_collections,
    _add_chat_broadcast_ignore_deleted,
    _add_chat_broadcast_pinned,
    _add_chat_broadcast_refusals,
    _add_chat_broadcast_spam_recovery,
    _add_chat_broadcast_tables,
)
from core.migration_steps_comment_mode import _add_neurocomment_settings_comment_mode
from core.migration_steps_comment_replace import _add_neurocomment_comment_replace
from core.migration_steps_console import (
    _add_warming_state_cycle_base,
    _add_warming_state_geo_ack,
    _add_warming_state_nc_start,
)
from core.migration_steps_daily_stats import _add_warming_daily_stats
from core.migration_steps_device_api import _add_device_fingerprint_api_id
from core.migration_steps_devices import _add_account_devices
from core.migration_steps_discovery import (
    _add_discovery_kind_and_seen,
    _add_linked_group_about,
    _add_neurocomment_discovery_candidates,
    _add_warming_settings_telemetr_key,
)
from core.migration_steps_dm_pause import _add_warming_settings_dm_paused_until
from core.migration_steps_flood_memory import _add_warming_flood_memory
from core.migration_steps_foreign_closed import _allow_lifecycle_foreign_closed
from core.migration_steps_foreign_sessions import _allow_lifecycle_foreign_sessions
from core.migration_steps_humanlike import (
    _add_account_registered_at,
    _add_warming_account_character,
    _add_warming_state_visit,
)
from core.migration_steps_join_lost import _add_neurocomment_join_log_lost_at
from core.migration_steps_key_intents import _add_account_key_intents
from core.migration_steps_lead_queue import _add_lead_queue
from core.migration_steps_lifecycle import _add_account_lifecycle_events
from core.migration_steps_link_status import _add_account_link_status
from core.migration_steps_llm_keys import (
    _add_warming_settings_deepseek_key,
    _add_warming_settings_text_llm_provider,
    _drop_warming_settings_dead_columns,
)
from core.migration_steps_masstagging import _add_masstagging_tables
from core.migration_steps_neurocomment import (
    _add_campaign_account_channel,
    _add_campaign_account_channels_table,
    _add_neurocomment_challenges_channel_index,
    _add_neurocomment_channel_case_fold_index,
    _add_neurocomment_comment_deleted_at,
    _add_neurocomment_cooldowns,
    _add_neurocomment_inbox,
    _add_neurocomment_join_log,
    _add_neurocomment_join_log_watch_channel,
    _add_readiness_join_request,
)
from core.migration_steps_neuroshilling import _add_neuroshilling_tables
from core.migration_steps_neuroshilling_chat import _add_neuroshilling_chat_log
from core.migration_steps_notifications import _add_notification_settings
from core.migration_steps_outreach import _add_outreach_presets, _add_outreach_tables
from core.migration_steps_outreach_protection import _add_outreach_protection
from core.migration_steps_own_authorizations import _add_account_own_authorizations
from core.migration_steps_passkeys import _add_account_passkeys
from core.migration_steps_pending_cleanups import _add_pending_cleanups
from core.migration_steps_pool import (
    _add_neurocomment_listener_running,
    _add_proxy_geo_consensus,
    _add_proxy_pool,
    _add_warming_state_activity_persona,
)
from core.migration_steps_proxy_hardening import _harden_proxy_hosts
from core.migration_steps_recipients import _add_recipient_history
from core.migration_steps_rejoin import _add_readiness_rejoin, _add_readiness_rejoin_gave_up
from core.migration_steps_rekeys import _add_account_rekey_problem, _add_account_rekeys
from core.migration_steps_scheduled_posts import (
    _add_scheduled_posts_downgraded,
    _add_scheduled_posts_tables,
)
from core.migration_steps_security_snapshots import _add_account_security_snapshots
from core.migration_steps_session_audits import _add_account_session_audits
from core.migration_steps_spam_appeals import _add_spam_appeals
from core.migration_steps_spam_evidence import _add_spam_evidence
from core.migration_steps_spam_intel import _add_spam_probe_ledger
from core.migration_steps_spam_lift import _allow_lifecycle_spam_block_lifted
from core.migration_steps_spam_mirror_repair import _add_spam_mirror_repair
from core.migration_steps_spam_projection_observed import _add_spam_projection_observed
from core.migration_steps_spam_sample_flags import _add_spam_sample_flags
from core.migration_steps_spam_streak import _add_warming_state_spam_unknown_streak
from core.migration_steps_standalone_emulators import (
    _add_standalone_emulators,
    _add_standalone_install_apps,
)
from core.migration_steps_tuning import _add_warming_settings_tuning
from core.migration_steps_twofa_attempts import _add_account_twofa_attempts
from core.migration_steps_twofa_pending import _add_account_twofa_pending
from core.migration_steps_twofa_refused import _add_account_twofa_refused
from core.migration_steps_unconfirmed_ban import _add_readiness_unconfirmed_ban
from core.migration_steps_user_parser import _add_user_parser_tables
from core.migration_steps_warmed_days import _add_warming_warmed_days
from core.migration_steps_warming_channels import _add_warming_channel_labels
from core.migration_steps_warming_extras import (
    _add_warming_joined_left_at,
    _add_warming_settings_extra_toggles,
)
from core.migration_steps_waves import (
    _add_warming_state_wave,
    _allow_lifecycle_warming_stopped,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Connection, Engine

    _Migration = Callable[[Connection], None]


# Append-only registry. ``version`` is the canonical identifier and must never
# be reused; ``name`` is informational and surfaces in the audit table.
MIGRATIONS: tuple[tuple[int, str, _Migration], ...] = (
    (1, "add_account_bio", _add_account_bio),
    (2, "add_account_proxy_geo", _add_account_proxy_geo),
    (3, "add_warming_state_runtime_columns", _add_warming_state_runtime_columns),
    (4, "add_warming_join_enabled", _add_warming_join_enabled),
    (5, "add_warming_user_controls", _add_warming_user_controls),
    (6, "add_warming_joined_channels", _add_warming_joined_channels),
    (7, "add_unique_session_name_index", _add_unique_session_name_index),
    (8, "add_warming_state_run_id", _add_warming_state_run_id),
    (9, "rename_proxy_type_http_to_https", _rename_proxy_type_http_to_https),
    (10, "add_warming_phase_columns", _add_warming_phase_columns),
    (11, "add_neurocomment_tables", _add_neurocomment_tables),
    (12, "add_neurocomment_runtime", _add_neurocomment_runtime),
    (13, "add_neurocomment_comment_indexes", _add_neurocomment_comment_indexes),
    (14, "add_neurocomment_challenges", _add_neurocomment_challenges),
    (15, "add_readiness_human_skipped", _add_readiness_human_skipped),
    (16, "add_warming_state_promoted_to_nc", _add_warming_state_promoted_to_nc),
    (17, "add_users_table", _add_users_table),
    (18, "add_proxy_pool", _add_proxy_pool),
    (19, "add_neurocomment_settings", _add_neurocomment_settings),
    (20, "add_warming_state_target_days", _add_warming_state_target_days),
    (21, "add_warming_state_activity_persona", _add_warming_state_activity_persona),
    (22, "add_users_token_version", _add_users_token_version),
    (23, "add_logs_indexes", _add_logs_indexes),
    (24, "add_neurocomment_listener_running", _add_neurocomment_listener_running),
    (25, "add_campaign_account_channel", _add_campaign_account_channel),
    (26, "add_warming_settings_llm_columns", _add_warming_settings_llm_columns),
    (27, "add_neurocomment_comment_deleted_at", _add_neurocomment_comment_deleted_at),
    (28, "add_warming_settings_gemini_tuning", _add_warming_settings_gemini_tuning),
    (29, "add_campaign_account_channels_table", _add_campaign_account_channels_table),
    (30, "add_readiness_banned", _add_readiness_banned),
    (31, "add_warming_state_nc_handed_off", _add_warming_state_nc_handed_off),
    (32, "add_account_avatar", _add_account_avatar),
    (33, "add_proxy_geo_consensus", _add_proxy_geo_consensus),
    (34, "add_neurocomment_cooldowns", _add_neurocomment_cooldowns),
    (
        35,
        "add_neurocomment_challenges_channel_index",
        _add_neurocomment_challenges_channel_index,
    ),
    (36, "add_neurocomment_join_log", _add_neurocomment_join_log),
    (37, "add_warming_settings_telemetr_key", _add_warming_settings_telemetr_key),
    (
        38,
        "add_neurocomment_discovery_candidates",
        _add_neurocomment_discovery_candidates,
    ),
    (
        39,
        "add_neurocomment_channel_case_fold_index",
        _add_neurocomment_channel_case_fold_index,
    ),
    (
        40,
        "add_neurocomment_join_log_watch_channel",
        _add_neurocomment_join_log_watch_channel,
    ),
    (41, "add_readiness_join_request", _add_readiness_join_request),
    (42, "add_campaign_channel_pause", _add_campaign_channel_pause),
    (43, "add_readiness_rejoin", _add_readiness_rejoin),
    (44, "add_readiness_access_lost_reason", _add_readiness_access_lost_reason),
    (
        45,
        "add_neurocomment_join_log_lost_at",
        _add_neurocomment_join_log_lost_at,
    ),
    (
        46,
        "add_warming_state_reservation_token",
        _add_warming_state_reservation_token,
    ),
    (47, "add_readiness_unconfirmed_ban", _add_readiness_unconfirmed_ban),
    (48, "reset_overshot_retry_budgets", _reset_overshot_retry_budgets),
    (49, "add_readiness_captcha_giveup", _add_readiness_captcha_giveup),
    (50, "add_readiness_rejoin_gave_up", _add_readiness_rejoin_gave_up),
    (51, "add_campaign_channel_last_post", _add_campaign_channel_last_post),
    (
        52,
        "add_neurocomment_settings_comment_mode",
        _add_neurocomment_settings_comment_mode,
    ),
    (53, "add_neurocomment_inbox", _add_neurocomment_inbox),
    (54, "harden_proxy_hosts", _harden_proxy_hosts),
    (55, "add_neuroshilling_tables", _add_neuroshilling_tables),
    (56, "add_neuroshilling_chat_log", _add_neuroshilling_chat_log),
    (57, "add_account_twofa_password", _add_account_twofa_password),
    (58, "add_neurocomment_account_limits", _add_neurocomment_account_limits),
    (59, "add_account_premium", _add_account_premium),
    (60, "add_discovery_kind_and_seen", _add_discovery_kind_and_seen),
    (61, "add_linked_group_about", _add_linked_group_about),
    (62, "add_warming_settings_extra_toggles", _add_warming_settings_extra_toggles),
    (63, "add_warming_joined_left_at", _add_warming_joined_left_at),
    (64, "drop_warming_settings_dead_columns", _drop_warming_settings_dead_columns),
    (65, "add_warming_settings_deepseek_key", _add_warming_settings_deepseek_key),
    (66, "add_warming_settings_text_llm_provider", _add_warming_settings_text_llm_provider),
    (67, "add_scheduled_posts_tables", _add_scheduled_posts_tables),
    (68, "add_chat_broadcast_tables", _add_chat_broadcast_tables),
    (69, "add_chat_broadcast_ignore_deleted", _add_chat_broadcast_ignore_deleted),
    (70, "add_chat_broadcast_collections", _add_chat_broadcast_collections),
    (71, "add_account_folders", _add_account_folders),
    (72, "add_user_parser_tables", _add_user_parser_tables),
    (73, "add_masstagging_tables", _add_masstagging_tables),
    (74, "add_account_lifecycle_events", _add_account_lifecycle_events),
    (75, "add_warming_daily_stats", _add_warming_daily_stats),
    (76, "add_warming_flood_memory", _add_warming_flood_memory),
    (77, "add_warming_warmed_days", _add_warming_warmed_days),
    (78, "add_warming_settings_dm_paused_until", _add_warming_settings_dm_paused_until),
    (79, "add_warming_state_spam_unknown_streak", _add_warming_state_spam_unknown_streak),
    (80, "add_warming_channel_labels", _add_warming_channel_labels),
    (81, "add_notification_settings", _add_notification_settings),
    (82, "add_warming_state_geo_ack", _add_warming_state_geo_ack),
    (83, "add_warming_state_cycle_base", _add_warming_state_cycle_base),
    (84, "add_warming_state_nc_start", _add_warming_state_nc_start),
    (85, "add_account_registered_at", _add_account_registered_at),
    (86, "add_warming_account_character", _add_warming_account_character),
    (87, "add_warming_state_visit", _add_warming_state_visit),
    (88, "add_account_devices", _add_account_devices),
    (89, "add_outreach_tables", _add_outreach_tables),
    (90, "add_outreach_presets", _add_outreach_presets),
    (91, "add_bulk_runs", _add_bulk_runs),
    (92, "add_warming_settings_tuning", _add_warming_settings_tuning),
    (93, "add_warming_channel_search", _add_warming_channel_search),
    (94, "add_warming_state_wave", _add_warming_state_wave),
    (95, "allow_lifecycle_warming_stopped", _allow_lifecycle_warming_stopped),
    (96, "allow_lifecycle_spam_block_lifted", _allow_lifecycle_spam_block_lifted),
    (97, "add_recipient_history", _add_recipient_history),
    (98, "add_lead_queue", _add_lead_queue),
    (99, "add_outreach_protection", _add_outreach_protection),
    (100, "add_account_passkeys", _add_account_passkeys),
    (101, "add_standalone_emulators", _add_standalone_emulators),
    (102, "add_standalone_install_apps", _add_standalone_install_apps),
    (103, "add_chat_broadcast_account_rest", _add_chat_broadcast_account_rest),
    (104, "add_account_session_audits", _add_account_session_audits),
    (105, "allow_lifecycle_foreign_sessions", _allow_lifecycle_foreign_sessions),
    (106, "allow_lifecycle_foreign_closed", _allow_lifecycle_foreign_closed),
    (107, "add_account_rekeys", _add_account_rekeys),
    (108, "add_account_own_authorizations", _add_account_own_authorizations),
    (109, "add_account_twofa_pending", _add_account_twofa_pending),
    (110, "add_scheduled_posts_downgraded", _add_scheduled_posts_downgraded),
    (111, "add_chat_broadcast_refusals", _add_chat_broadcast_refusals),
    (112, "add_chat_broadcast_pinned", _add_chat_broadcast_pinned),
    (113, "add_account_rekey_problem", _add_account_rekey_problem),
    (114, "add_spam_probe_ledger", _add_spam_probe_ledger),
    (115, "add_device_fingerprint_api_id", _add_device_fingerprint_api_id),
    (116, "add_spam_evidence", _add_spam_evidence),
    (117, "add_spam_appeals", _add_spam_appeals),
    (118, "add_spam_sample_flags", _add_spam_sample_flags),
    (119, "add_spam_projection_observed", _add_spam_projection_observed),
    (120, "repair_spam_status_mirror", _add_spam_mirror_repair),
    (121, "add_account_twofa_refused", _add_account_twofa_refused),
    (122, "add_account_key_intents", _add_account_key_intents),
    (123, "add_pending_cleanups", _add_pending_cleanups),
    (124, "add_account_link_status", _add_account_link_status),
    (125, "add_account_security_snapshots", _add_account_security_snapshots),
    (126, "add_account_twofa_attempts", _add_account_twofa_attempts),
    (127, "add_chat_broadcast_spam_recovery", _add_chat_broadcast_spam_recovery),
    (128, "add_neurocomment_comment_replace", _add_neurocomment_comment_replace),
)


def _ensure_schema_version_table(connection: Connection) -> None:
    connection.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS schema_version ("
        "  version INTEGER PRIMARY KEY,"
        "  name VARCHAR NOT NULL,"
        "  applied_at VARCHAR NOT NULL"
        ")",
    )


def _applied_versions(connection: Connection) -> set[int]:
    rows = connection.exec_driver_sql("SELECT version FROM schema_version").all()
    return {int(row[0]) for row in rows}


class SchemaNewerThanCodeError(RuntimeError):
    """The database was migrated by a newer build than this one: refuse before touching it."""

    def __init__(self, database_version: int, code_version: int) -> None:
        super().__init__(
            f"The database is at schema version {database_version}, but this build only knows "
            f"versions up to {code_version}: it was last opened by a NEWER Telebuba. Running an "
            "older build on it could corrupt it. Either update the code to the newer version, "
            "or restore a database copy made before the upgrade from the backups folder "
            "(telebuba-<time>.db), then start again."
        )
        self.database_version = database_version
        self.code_version = code_version


def ensure_schema_not_newer(engine: Engine) -> None:
    """Raise :class:`SchemaNewerThanCodeError` when the stamps run past this build's newest.

    Read-only. Only the HIGHEST stamp counts: an unknown version between known ones (a gap)
    is not "newer".
    """
    code_version = max(version for version, _name, _body in MIGRATIONS)
    with engine.connect() as connection:
        has_table = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
        ).first()
        if has_table is None:
            return
        applied = _applied_versions(connection)
    if applied and max(applied) > code_version:
        raise SchemaNewerThanCodeError(max(applied), code_version)


def apply_migrations(engine: Engine) -> None:
    """Run every migration that has not yet been stamped on this database.

    Idempotent: a fresh database where ``create_all`` already produced every
    column still gets each migration row inserted (the ``ADD COLUMN`` guards
    make the bodies no-ops). Re-running the same registry on the same DB does
    nothing.
    """
    ensure_schema_not_newer(engine)
    with engine.begin() as connection:
        _ensure_schema_version_table(connection)
        applied = _applied_versions(connection)
        for version, name, body in MIGRATIONS:
            if version in applied:
                continue
            body(connection)
            connection.exec_driver_sql(
                "INSERT INTO schema_version(version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, datetime.now(UTC).isoformat()),
            )
