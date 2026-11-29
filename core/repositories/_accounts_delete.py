"""Account deletion (split out of ``core.repositories.accounts`` for size).

Owns the cascade-delete of an account and every per-account child row. Kept in
its own module so ``core.repositories.accounts`` stays under the file-size
budget; ``delete_account`` is re-imported there and re-exported by ``core.db``,
so existing call sites are unaffected.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from sqlalchemy import delete, update

from core._schema_character import _warming_account_character
from core.db import (
    _accounts,
    _device_fingerprints,
    _get_engine,
    _now_iso,
    _warming_joined_channels,
)
from core.spam_signals import discard_signals_for

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection


def _purge_neurocomment(connection: Connection, account_id: str) -> None:
    from core.repositories.neurocomment._tables import (  # noqa: PLC0415
        _neurocomment_account_limits,
        _neurocomment_campaign_account_channels,
        _neurocomment_campaign_accounts,
        _neurocomment_challenges,
        _neurocomment_comments,
        _neurocomment_cooldowns,
        _neurocomment_readiness,
        _neurocomment_runtime,
    )

    # Neurocomment children FK accounts.account_id (campaign serving links,
    # per-channel readiness, posted/claimed comments) → clear them first too.
    connection.execute(
        delete(_neurocomment_campaign_accounts).where(
            _neurocomment_campaign_accounts.c.account_id == account_id,
        ),
    )
    connection.execute(
        delete(_neurocomment_campaign_account_channels).where(
            _neurocomment_campaign_account_channels.c.account_id == account_id,
        ),
    )
    connection.execute(
        delete(_neurocomment_readiness).where(
            _neurocomment_readiness.c.account_id == account_id,
        ),
    )
    connection.execute(
        delete(_neurocomment_comments).where(
            _neurocomment_comments.c.account_id == account_id,
        ),
    )
    # audit #1: neurocomment_challenges carries account_id but no FK, so
    # orphan give-up/challenge rows would keep the channel flagged
    # "challenged" on the board forever (count/list-by-outcome scan by
    # channel). Purge the deleted account's rows in the same transaction.
    connection.execute(
        delete(_neurocomment_challenges).where(
            _neurocomment_challenges.c.account_id == account_id,
        ),
    )
    # neurocomment_cooldowns carries account_id but no FK (migration #34); a
    # deleted-then-reimported account (same account_id) would inherit stale
    # flood/slow-mode deadlines via hydrate_cooldowns and be wrongly parked
    # after a restart. Purge its rows in the same transaction.
    connection.execute(
        delete(_neurocomment_cooldowns).where(
            _neurocomment_cooldowns.c.account_id == account_id,
        ),
    )
    # neurocomment_account_limits carries account_id but no FK (migration #58),
    # and the same re-import hazard is sharper here than for a cooldown: a stale
    # ``max_joins_per_day = 0`` reads as "no cap", so a brand-new account under a
    # reused id would join without any rolling-24h budget in EITHER feature, and
    # nothing on screen says so until somebody opens the limits modal.
    connection.execute(
        delete(_neurocomment_account_limits).where(
            _neurocomment_account_limits.c.account_id == account_id,
        ),
    )
    # If this account was the persisted listener, clear the pointer AND the
    # run flag so reconcile_neurocomment_on_startup does not re-point at a
    # ghost (and a paused-listener row can't resume onto a deleted account).
    connection.execute(
        update(_neurocomment_runtime)
        .where(_neurocomment_runtime.c.listener_account_id == account_id)
        .values(listener_account_id=None, listener_running=False, updated_at=_now_iso()),
    )


def _purge_chat_broadcast(connection: Connection, account_id: str) -> None:
    from core.repositories.chat_broadcast._tables import (  # noqa: PLC0415
        _chat_broadcast_accounts,
        _chat_broadcast_spam_recovery,
    )

    # The broadcast roster FKs accounts too; a RUNNING campaign never gets here.
    connection.execute(
        delete(_chat_broadcast_accounts).where(
            _chat_broadcast_accounts.c.account_id == account_id,
        ),
    )
    # The spam-recovery mark has no FK (migration #127): a re-import under the same id
    # would otherwise inherit its predecessor's quarantine or reduced caps.
    connection.execute(
        delete(_chat_broadcast_spam_recovery).where(
            _chat_broadcast_spam_recovery.c.account_id == account_id,
        ),
    )


def _delete_scheduled_posts(connection: Connection, account_id: str) -> None:
    # Scheduled posts FK accounts.account_id; their media rows cascade from the
    # post. The stored files are swept by the service once the rows are gone.
    from core.repositories.scheduled_posts._tables import (  # noqa: PLC0415
        _scheduled_profile_posts,
    )

    connection.execute(
        delete(_scheduled_profile_posts).where(
            _scheduled_profile_posts.c.account_id == account_id,
        ),
    )


def _delete_session_audits(connection: Connection, account_id: str) -> None:
    # The snapshot names other people's sessions (IP, device), so it must not outlive the
    # account; the history goes with it, a re-import starting a fresh record.
    from core._schema_own_authorizations import _account_own_authorizations  # noqa: PLC0415
    from core._schema_security_snapshots import _account_security_snapshots  # noqa: PLC0415
    from core._schema_session_audits import (  # noqa: PLC0415
        _account_key_intents,
        _account_rekeys,
        _account_session_audit_events,
        _account_session_audits,
    )

    connection.execute(
        delete(_account_session_audits).where(_account_session_audits.c.account_id == account_id),
    )
    connection.execute(delete(_account_rekeys).where(_account_rekeys.c.account_id == account_id))
    connection.execute(
        delete(_account_key_intents).where(_account_key_intents.c.account_id == account_id)
    )
    connection.execute(
        delete(_account_security_snapshots).where(
            _account_security_snapshots.c.account_id == account_id
        )
    )
    connection.execute(
        delete(_account_own_authorizations).where(
            _account_own_authorizations.c.account_id == account_id,
        ),
    )
    connection.execute(
        delete(_account_session_audit_events).where(
            _account_session_audit_events.c.account_id == account_id,
        ),
    )


def _delete_account(account_id: str) -> None:
    # F4: schema declares ForeignKey on warming_account_state /
    # account_spam_status without ON DELETE CASCADE, and PRAGMA foreign_keys=ON,
    # so deleting a warmed account explodes with IntegrityError unless we clean
    # the children first. device_fingerprints / dialogue tables have no FK but
    # are still per-account data that must not outlive the account. The proxy is
    # a shared pool row (accounts.proxy_id → proxies.id) — it is NOT a child and
    # must outlive the account, so it is left untouched here.
    from core._schema_passkeys import _account_passkeys  # noqa: PLC0415
    from core.db import _account_spam_status, _warming_account_state  # noqa: PLC0415
    from core.repositories.account_folders._tables import (  # noqa: PLC0415
        _account_folder_members,
    )
    from core.repositories.dialogues import dialogue_messages, dialogue_pairs  # noqa: PLC0415
    from core.repositories.masstagging._tables import (  # noqa: PLC0415
        _masstagging_account_day,
        _masstagging_accounts,
    )
    from core.repositories.neuroshilling._tables import _neuroshilling_accounts  # noqa: PLC0415
    from core.repositories.spam_appeals import delete_account_appeals  # noqa: PLC0415
    from core.repositories.spam_evidence import delete_account_evidence  # noqa: PLC0415
    from core.repositories.spam_probe_ledger import delete_account_ledger  # noqa: PLC0415

    with _get_engine().begin() as connection:
        _delete_scheduled_posts(connection, account_id)
        # neuroshilling_accounts.account_id is an FK (part of the roster's primary
        # key), so a rostered account could not be deleted at all. Only the roster
        # link goes: ``replaced_by_account_id`` on OTHER rows is not an FK and stays —
        # clearing it would refund a ban's one substitution and let a second caller
        # spend another reserve. A role this leaves unplayed is the launch gate's to
        # refuse; a RUNNING campaign never gets here (``remove_account`` refuses).
        connection.execute(
            delete(_neuroshilling_accounts).where(
                _neuroshilling_accounts.c.account_id == account_id,
            ),
        )
        _purge_neurocomment(connection, account_id)
        # Folder memberships FK accounts; the folders themselves stay.
        connection.execute(
            delete(_account_folder_members).where(
                _account_folder_members.c.account_id == account_id,
            ),
        )
        _purge_chat_broadcast(connection, account_id)
        # The masstagging roster FKs accounts; its day counters are the account's own.
        connection.execute(
            delete(_masstagging_accounts).where(_masstagging_accounts.c.account_id == account_id),
        )
        connection.execute(
            delete(_masstagging_account_day).where(
                _masstagging_account_day.c.account_id == account_id,
            ),
        )
        connection.execute(
            delete(_warming_joined_channels).where(
                _warming_joined_channels.c.account_id == account_id,
            ),
        )
        connection.execute(
            delete(_warming_account_state).where(
                _warming_account_state.c.account_id == account_id,
            ),
        )
        # No FK either: a re-import under the same id must draw a fresh character.
        connection.execute(
            delete(_warming_account_character).where(
                _warming_account_character.c.account_id == account_id,
            ),
        )
        connection.execute(
            delete(_account_spam_status).where(
                _account_spam_status.c.account_id == account_id,
            ),
        )
        # The passkey record only; its vault key is the service's to delete.
        connection.execute(
            delete(_account_passkeys).where(_account_passkeys.c.account_id == account_id),
        )
        _delete_session_audits(connection, account_id)
        # The spam-intel ledger: no FK, but per-account data all the same.
        delete_account_ledger(connection, account_id)
        delete_account_evidence(connection, account_id)
        delete_account_appeals(connection, account_id)
        connection.execute(
            delete(_device_fingerprints).where(
                _device_fingerprints.c.account_id == account_id,
            ),
        )
        connection.execute(
            delete(dialogue_messages).where(
                (dialogue_messages.c.from_account == account_id)
                | (dialogue_messages.c.to_account == account_id),
            ),
        )
        connection.execute(
            delete(dialogue_pairs).where(
                (dialogue_pairs.c.account_a == account_id)
                | (dialogue_pairs.c.account_b == account_id),
            ),
        )
        connection.execute(delete(_accounts).where(_accounts.c.account_id == account_id))


async def delete_account(account_id: str) -> None:
    """Delete an account row + every per-account child row.

    SQLite FKs are declared without ``ON DELETE CASCADE`` (see F4); this
    helper manually purges ``warming_account_state`` /
    ``account_spam_status`` / ``device_fingerprints`` / dialogue tables /
    joined channels / neurocomment and neuroshilling roster rows / scheduled posts /
    folder memberships
    before deleting the ``accounts`` row. The shared pool
    proxy is left intact. New per-account tables MUST be added to
    ``_delete_account`` — relying on FK cascade is a bug.

    Does not stop a running warming task. Service callers should use
    :func:`services.accounts.lifecycle.remove_account` instead, which holds
    the per-account runtime lock across stop + delete (P2.2). The
    ``_tdata`` rollback path is the only legitimate direct caller of this
    repo function because those accounts never started warming.
    """
    # Signals raised for the account and not yet written must not outlive it (a late one would
    # revive its evidence, and a re-registered account of the same id would inherit it).
    discard_signals_for(account_id)
    await asyncio.to_thread(_delete_account, account_id)
