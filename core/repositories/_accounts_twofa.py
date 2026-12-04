"""Cloud-password persistence (a sibling of ``core.repositories.accounts``).

Its own module, not two more functions in ``accounts.py``: that file is at the
per-file size budget, and keeping the plaintext column in a module of its own
makes the reachable surface auditable — these two functions are the ONLY code
that touches ``accounts.twofa_password``.

Why the password is stored at all: a Telegram account whose session is reset
needs its cloud password to finish ``submit_phone_code``. Without a stored copy
nobody, the operator included, can log that account back in. The precedent in
this repo is ``proxies.password``, kept in the clear in the same SQLite file
under the same 0700/0600 permissions.

Why the plaintext leaves only through :func:`fetch_account_twofa_password`:
``_row_to_account`` and ``_account_select_statement`` do not name the column, so
no account read model can carry it — exactly the arrangement
``core.repositories.proxies`` uses, where ``_row_to_proxy`` maps the stored
secret to ``has_password=bool(...)`` and a separate, non-API-facing mapper is the
only thing that resolves it.

ponytail: KNOWN RESIDUAL, deliberately not fixed in this PR. Nothing here or
anywhere else can clear the column on a DOWNGRADE. An older build boots fine
against a migrated database and simply ignores this column, so a deploy rolled
back "to be safe" leaves one orphaned plaintext password per account with no code
left in the process that can read or clear it. The fix is a pre-downgrade wipe
step, which needs a migration story this feature does not have yet.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from sqlalchemy import case, func, select, update

from core.db import _accounts, _get_engine, _now_iso


def _fetch_account_twofa_password(account_id: str) -> str | None:
    with _get_engine().connect() as connection:
        row = connection.execute(
            select(_accounts.c.twofa_password).where(_accounts.c.account_id == account_id),
        ).first()
    if row is None:
        return None
    value = row[0]
    return str(value) if value else None


async def fetch_account_twofa_password(account_id: str) -> str | None:
    """The stored cloud password, or ``None`` for an unknown account / no password.

    The one seam the plaintext crosses. Callers use it to authorise a change or a
    removal, and to answer ``has_stored_password`` as a boolean; the value itself
    must never reach a response other than the POST that created it, a log event
    or an error message.
    """
    return await asyncio.to_thread(_fetch_account_twofa_password, account_id)


def _set_account_twofa_password(account_id: str, password: str | None) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(_accounts.c.account_id == account_id)
            .values(
                twofa_password=password,
                # A password that was verified, recorded or forgotten supersedes any
                # candidate staged for an earlier write.
                twofa_password_pending=None,
                twofa_pending_at=None,
                twofa_pending_refused_at=None,
                # ... and the operator's decision starts a fresh budget of wrong answers.
                twofa_rejected_count=None,
                twofa_rejected_since=None,
                updated_at=_now_iso(),
            ),
        )
    return result.rowcount > 0


async def set_account_twofa_password(account_id: str, password: str | None) -> bool:
    """Remember (or clear, on ``None``) the cloud password we set for this account.

    ``None`` is the removal path: once 2FA is off, keeping the old password would
    be a stored secret guarding nothing. A missing account is a silent no-op, the
    same contract ``update_account_status`` has.

    Also drops the pending candidate (see :func:`set_account_twofa_pending`).

    Answers whether a row was actually written, because for this column silence is
    not good enough: the caller reports ``stored`` to the operator, and an
    ``UPDATE ... WHERE`` against an account deleted a moment earlier changes nothing
    and raises nothing. Without the ``rowcount`` the response would promise that the
    only copy of a cloud password is safe in a row that does not exist.
    """
    return await asyncio.to_thread(_set_account_twofa_password, account_id, password)


def _fetch_twofa_pair(account_id: str) -> tuple[str | None, str | None]:
    with _get_engine().connect() as connection:
        row = connection.execute(
            select(_accounts.c.twofa_password, _accounts.c.twofa_password_pending).where(
                _accounts.c.account_id == account_id,
            ),
        ).first()
    if row is None:
        return None, None
    return (str(row[0]) if row[0] else None, str(row[1]) if row[1] else None)


async def fetch_account_twofa_pair(account_id: str) -> tuple[str | None, str | None]:
    """``(current, pending)`` in ONE read; either is ``None`` when absent."""
    return await asyncio.to_thread(_fetch_twofa_pair, account_id)


async def twofa_password_candidates(account_id: str) -> list[str]:
    """Every cloud password that may be in force, the current one first.

    The login paths try these in order: the pending candidate is the one a write
    whose outcome is unknown (crash, lost reply) may have put on Telegram. An
    unknown account or no password gives ``[]``, and a pending candidate equal to the
    current one is listed once. Never log or return the values.
    """
    state = await fetch_account_twofa_state(account_id)
    # A pending candidate Telegram already refused is never sent again by itself.
    pending = None if state.pending_refused else state.pending
    return list(dict.fromkeys(value for value in (state.current, pending) if value))


def _set_twofa_pending(account_id: str, password: str | None) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(_accounts.c.account_id == account_id)
            .values(
                twofa_password_pending=password,
                twofa_pending_at=_now_iso() if password else None,
                # A different (or no) candidate has not been refused by anyone yet.
                twofa_pending_refused_at=None,
                updated_at=_now_iso(),
            ),
        )
    return result.rowcount > 0


async def set_account_twofa_pending(account_id: str, password: str | None) -> bool:
    """Stage (or clear, on ``None``) the candidate a write is about to send.

    Must be durable BEFORE the RPC: callers refuse to send when this answers ``False``
    (an unknown account counts, like a failed write).
    """
    return await asyncio.to_thread(_set_twofa_pending, account_id, password)


class TwofaState(NamedTuple):
    """The stored cloud-password columns in one read; booleans/values never logged."""

    current: str | None
    pending: str | None
    # Telegram refused ``pending`` the last time it was asked (cleared with the candidate).
    pending_refused: bool


def _fetch_twofa_state(account_id: str) -> TwofaState:
    with _get_engine().connect() as connection:
        row = connection.execute(
            select(
                _accounts.c.twofa_password,
                _accounts.c.twofa_password_pending,
                _accounts.c.twofa_pending_refused_at,
            ).where(_accounts.c.account_id == account_id),
        ).first()
    if row is None:
        return TwofaState(None, None, pending_refused=False)
    pending = str(row[1]) if row[1] else None
    return TwofaState(
        str(row[0]) if row[0] else None, pending, pending is not None and bool(row[2])
    )


async def fetch_account_twofa_state(account_id: str) -> TwofaState:
    """``(current, pending, pending_refused)`` in ONE read; an unknown account is all empty."""
    return await asyncio.to_thread(_fetch_twofa_state, account_id)


def _mark_twofa_pending_refused(account_id: str, password: str) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(
                _accounts.c.account_id == account_id,
                _accounts.c.twofa_password_pending == password,
            )
            .values(twofa_pending_refused_at=_now_iso()),
        )
    return result.rowcount > 0


async def mark_account_twofa_pending_refused(account_id: str, password: str) -> bool:
    """Remember that Telegram definitively refused ``password``, IF it is still the pending one.

    Compare-and-swap on the value, like the promotion: a verdict about a candidate that
    has since been replaced must not mark its successor. Only a definitive refusal may be
    recorded (never an unknown verdict); the pending value itself is never touched.
    """
    return await asyncio.to_thread(_mark_twofa_pending_refused, account_id, password)


def _promote_twofa_pending(account_id: str, password: str) -> bool:
    # Compare-and-swap: the single UPDATE names the value being promoted, so a pending
    # candidate that changed between the caller's read and this write is left alone.
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(
                _accounts.c.account_id == account_id,
                _accounts.c.twofa_password_pending == password,
            )
            .values(
                twofa_password=password,
                twofa_password_pending=None,
                twofa_pending_at=None,
                twofa_pending_refused_at=None,
                twofa_rejected_count=None,
                twofa_rejected_since=None,
                updated_at=_now_iso(),
            ),
        )
    return result.rowcount > 0


async def promote_account_twofa_pending(account_id: str, password: str) -> bool:
    """``password`` becomes the current one IF it is still the pending one, atomically.

    One conditional ``UPDATE ... WHERE twofa_password_pending = :password``; ``False``
    when the pending candidate is absent or a different value.
    """
    return await asyncio.to_thread(_promote_twofa_pending, account_id, password)


def _set_twofa_current_only(account_id: str, password: str) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(_accounts.c.account_id == account_id)
            .values(
                twofa_password=password,
                twofa_rejected_count=None,
                twofa_rejected_since=None,
                updated_at=_now_iso(),
            ),
        )
    return result.rowcount > 0


async def set_account_twofa_current_only(account_id: str, password: str) -> bool:
    """Store ``password`` as the current one WITHOUT touching a pending candidate.

    For a password Telegram just accepted at sign-in: unlike
    :func:`set_account_twofa_password` it never clears the staged candidate, which may
    be the one in force.
    """
    return await asyncio.to_thread(_set_twofa_current_only, account_id, password)


async def confirm_twofa_password_used(account_id: str, password: str) -> bool:
    """A login or verify succeeded with ``password``: promote it if it was the pending one.

    Call after a successful 2FA sign-in so a candidate that turned out to be in force
    stops being "pending". A no-op (``False``) when ``password`` is the current one or
    matches nothing. The promotion is one compare-and-swap, so a pending value that
    changed since the read is never promoted in its place. A password Telegram accepted also
    ends the account's run of wrong answers (:func:`record_twofa_rejection`).
    """
    promoted = await asyncio.to_thread(_promote_twofa_pending, account_id, password)
    await reset_twofa_rejections(account_id)
    return promoted


def _list_verified_twofa_account_ids() -> set[str]:
    with _get_engine().connect() as connection:
        rows = connection.execute(
            select(_accounts.c.account_id).where(
                _accounts.c.twofa_password.is_not(None),
                # An empty column value, not a password literal.
                _accounts.c.twofa_password != "",  # nosec B105
            )
        ).all()
    return {str(row[0]) for row in rows}


async def list_verified_twofa_account_ids() -> set[str]:
    """Accounts with a verified cloud password stored (the current column), in one query.

    The unverified candidate (``twofa_password_pending``) does not count. Only ids leave.
    """
    return await asyncio.to_thread(_list_verified_twofa_account_ids)


# Sign-ins read the clock before they queue for the write, so a window another one opened a
# moment ago may start a little after this ``now``. Only a start further ahead than this
# means the clock ran ahead.
_CLOCK_SKEW = timedelta(minutes=1)


def _record_twofa_rejection(account_id: str, window_hours: float, now: datetime) -> int | None:
    cutoff = (now - timedelta(hours=window_hours)).isoformat()
    # One UPDATE decides "new window or same one" and counts, so two sign-ins that fail at the
    # same moment cannot both read the old count and write the same new one.
    # A window start well after ``now`` (the clock ran ahead once) is an expired window.
    fresh = (
        _accounts.c.twofa_rejected_since.is_(None)
        | (_accounts.c.twofa_rejected_since < cutoff)
        | (_accounts.c.twofa_rejected_since > (now + _CLOCK_SKEW).isoformat())
    )
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(_accounts.c.account_id == account_id)
            .values(
                twofa_rejected_count=case(
                    (fresh, 1), else_=func.coalesce(_accounts.c.twofa_rejected_count, 0) + 1
                ),
                twofa_rejected_since=case(
                    (fresh, now.isoformat()), else_=_accounts.c.twofa_rejected_since
                ),
            ),
        )
        if result.rowcount == 0:
            return None
        row = connection.execute(
            select(_accounts.c.twofa_rejected_count).where(_accounts.c.account_id == account_id)
        ).first()
    return int(row[0]) if row is not None and row[0] is not None else None


async def record_twofa_rejection(
    account_id: str, *, window_hours: float, now: datetime | None = None
) -> int | None:
    """Count one wrong cloud-password answer from Telegram; the count in the window, or ``None``.

    The window starts at the first rejection and restarts when it is older than
    ``window_hours``. ``None`` for an unknown account. Never sees a password.
    """
    return await asyncio.to_thread(
        _record_twofa_rejection, account_id, window_hours, now or datetime.now(UTC)
    )


def _remaining_twofa_attempts(
    account_id: str, max_rejections: int, window_hours: float, now: datetime
) -> int:
    with _get_engine().connect() as connection:
        row = connection.execute(
            select(_accounts.c.twofa_rejected_count, _accounts.c.twofa_rejected_since).where(
                _accounts.c.account_id == account_id
            )
        ).first()
    if row is None or row[0] is None or row[1] is None:
        return max_rejections
    since = str(row[1])
    ahead = (now + _CLOCK_SKEW).isoformat()
    if since < (now - timedelta(hours=window_hours)).isoformat() or since > ahead:
        return max_rejections
    return max(0, max_rejections - int(row[0]))


async def remaining_twofa_attempts(
    account_id: str, *, max_rejections: int, window_hours: float, now: datetime | None = None
) -> int:
    """How many more wrong answers the account may get in this window (``0`` = exhausted)."""
    return await asyncio.to_thread(
        _remaining_twofa_attempts,
        account_id,
        max_rejections,
        window_hours,
        now or datetime.now(UTC),
    )


def _reset_twofa_rejections(account_id: str) -> bool:
    with _get_engine().begin() as connection:
        result = connection.execute(
            update(_accounts)
            .where(_accounts.c.account_id == account_id)
            .values(twofa_rejected_count=None, twofa_rejected_since=None),
        )
    return result.rowcount > 0


async def reset_twofa_rejections(account_id: str) -> bool:
    """Forget the account's wrong answers (a password was accepted or replaced)."""
    return await asyncio.to_thread(_reset_twofa_rejections, account_id)
