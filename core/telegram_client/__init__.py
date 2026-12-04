"""Telegram gateway — the only place Telethon is constructed and called.

The public API is re-exported here so callers keep importing from
``core.telegram_client``; the implementation is split across private submodules
to keep each file small:

- ``_client``  — client construction + per-call lifecycle (probe paths only)
- ``_pool``    — long-lived connected-client cache, one per account device
- ``_pool_live`` — whether the pool already holds a connected client (no I/O)
- ``_second_device`` — a second, separate authorization of the other device type
- ``_session`` — session liveness check
- ``_session_audit`` — the account's authorizations, ours told from the rest
- ``_session_close`` — ends named foreign authorizations, one paced call each
- ``_rekey`` — replaces an imported session with a login of the account's own
- ``_leftover`` — ends the authorization of a session file a crashed flow left behind
- ``_spam``    — @SpamBot probe + self-restriction read
- ``_actions`` — typed-action executor + dispatch (uses the pool)
- ``_read``    — read-action executor + batch dispatch (uses the pool)
- ``_read_chat`` — chat resolve + read-by-id (the per-account chat id lives here)
- ``_read_rights`` — the write-rights read, split out of ``_read`` for its size
- ``_copy_media`` — media copy (never a forward) with one stale-reference retry
- ``_read_message_emoji`` — one message's text and Premium-emoji spans (chat-broadcast importer)
- ``_read_post_image`` — in-memory fetch of a channel post's photo (vision path)
- ``_listener``— standing NewMessage subscription → typed NewPostEvent callback
- ``_media``   — profile photo / story / music actions
- ``_profile`` — profile-field edit dispatch + edit-time status bookkeeping
- ``_privacy`` — account-privacy key read/write dispatch (avatar/bio visibility)
- ``_passkey`` / ``_passkey_login`` — Telegram passkey add/remove/presence check and passkey sign-in
- ``_qr_login`` — QR-code sign-in (``auth.exportLoginToken``) with its 2FA step

Tests that monkeypatch internals target the submodule that owns the name
(e.g. ``core.telegram_client._actions.get_client``), not this namespace.
"""

from __future__ import annotations

from core.telegram_client._action_results import UNCONFIRMED_ERROR_TYPE
from core.telegram_client._actions import execute
from core.telegram_client._auth import (
    account_auth_lock,
    back_up_account_session,
    log_out_session,
    remove_account_session,
    request_phone_code,
    submit_phone_code,
)
from core.telegram_client._chats import (
    ChatGatewayError,
    list_dialogs,
    mark_read,
    media_download,
    read_history,
    send_message,
)
from core.telegram_client._client import (
    DeviceUnavailableError,
    create_telegram_client,
    mobile_api_configured,
    prepare_session_check_profile,
    prepare_telegram_client_profile,
    telegram_client,
)
from core.telegram_client._leftover import end_leftover_session
from core.telegram_client._listener import (
    fetch_recent_posts,
    forget_post_listener,
    stop_post_listener,
    subscribe_posts,
    take_lost_access_channels,
    update_post_subscription,
)
from core.telegram_client._login_code import (
    has_login_code,
    login_code_cutoff,
    wait_account_login_code,
)
from core.telegram_client._media import refresh_account_avatar
from core.telegram_client._message_listener import (
    ensure_incoming_message_connection,
    forget_incoming_message_listener,
    stop_incoming_messages,
    subscribe_incoming_messages,
)
from core.telegram_client._passkey import (
    PasskeyGatewayError,
    delete_passkey,
    is_passkey_listed,
    register_passkey,
)
from core.telegram_client._passkey_login import login_with_passkey
from core.telegram_client._pool import (
    TelegramClientPoolError,
    evict_client,
    forget_primary_device,
    get_client,
    removing_client,
    shutdown_telegram_pool,
)
from core.telegram_client._pool_errors import SessionFileMissingError
from core.telegram_client._pool_live import has_live_client
from core.telegram_client._qr_login import (
    QrLoginGatewayError,
    cancel_qr_login,
    forget_qr_login,
    read_qr_login,
    shutdown_qr_logins,
    start_qr_login,
    submit_qr_password,
)
from core.telegram_client._react import invalidate_reaction_whitelist_cache
from core.telegram_client._read import (
    TelegramAccountNotFoundError,
    TelegramReadError,
    execute_read,
    execute_read_many,
)
from core.telegram_client._read_message_emoji import read_message_custom_emoji
from core.telegram_client._read_post_image import download_post_image
from core.telegram_client._rekey import RekeyGatewayError, rekey_session
from core.telegram_client._rekey_files import ASIDE_SUFFIX as REKEY_ASIDE_SUFFIX
from core.telegram_client._rekey_files import key_mark as session_key_mark
from core.telegram_client._rekey_files import same_key as same_session_key
from core.telegram_client._second_device import authorize_second_device, remove_second_device
from core.telegram_client._session import check_telegram_session
from core.telegram_client._session_audit import SessionAuditGatewayError, read_account_sessions
from core.telegram_client._session_close import close_sessions
from core.telegram_client._spam import (
    check_spam_status,
    converse_spam_status,
    read_spambot_history,
)
from core.telegram_client._story_image import is_known_collage_layout
from core.telegram_client._web_login import WebLoginTransientError, accept_web_login_token

__all__ = [
    "REKEY_ASIDE_SUFFIX",
    "UNCONFIRMED_ERROR_TYPE",
    "ChatGatewayError",
    "DeviceUnavailableError",
    "PasskeyGatewayError",
    "QrLoginGatewayError",
    "RekeyGatewayError",
    "SessionAuditGatewayError",
    "SessionFileMissingError",
    "TelegramAccountNotFoundError",
    "TelegramClientPoolError",
    "TelegramReadError",
    "WebLoginTransientError",
    "accept_web_login_token",
    "account_auth_lock",
    "authorize_second_device",
    "back_up_account_session",
    "cancel_qr_login",
    "check_spam_status",
    "check_telegram_session",
    "close_sessions",
    "converse_spam_status",
    "create_telegram_client",
    "delete_passkey",
    "download_post_image",
    "end_leftover_session",
    "ensure_incoming_message_connection",
    "evict_client",
    "execute",
    "execute_read",
    "execute_read_many",
    "fetch_recent_posts",
    "forget_incoming_message_listener",
    "forget_post_listener",
    "forget_primary_device",
    "forget_qr_login",
    "get_client",
    "has_live_client",
    "has_login_code",
    "invalidate_reaction_whitelist_cache",
    "is_known_collage_layout",
    "is_passkey_listed",
    "list_dialogs",
    "log_out_session",
    "login_code_cutoff",
    "login_with_passkey",
    "mark_read",
    "media_download",
    "mobile_api_configured",
    "prepare_session_check_profile",
    "prepare_telegram_client_profile",
    "read_account_sessions",
    "read_history",
    "read_message_custom_emoji",
    "read_qr_login",
    "read_spambot_history",
    "refresh_account_avatar",
    "register_passkey",
    "rekey_session",
    "remove_account_session",
    "remove_second_device",
    "removing_client",
    "request_phone_code",
    "same_session_key",
    "send_message",
    "session_key_mark",
    "shutdown_qr_logins",
    "shutdown_telegram_pool",
    "start_qr_login",
    "stop_incoming_messages",
    "stop_post_listener",
    "submit_phone_code",
    "submit_qr_password",
    "subscribe_incoming_messages",
    "subscribe_posts",
    "take_lost_access_channels",
    "telegram_client",
    "update_post_subscription",
    "wait_account_login_code",
]
