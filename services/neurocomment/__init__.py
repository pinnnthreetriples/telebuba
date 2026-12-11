"""Neurocomment engine (package) — campaign comment automation.

Pure business logic (non-negotiable #11): onboarding prepares accounts to
comment (issue #117); the engine reacts to fresh posts by generating + posting a
short comment (#118). Reaches Telegram/Gemini/spam only through the gateway and
the DB only through ``core.repositories.neurocomment``, all behind ``_seams`` so
tests patch one place. NiceGUI wiring (#119) delegates here.
"""

from __future__ import annotations

from core.repositories.neurocomment import ChannelNotInCampaignError
from services.logs import InvalidCursorError
from services.neurocomment._discovery_keywords import expand_discovery_keywords
from services.neurocomment._discovery_pool import list_search_accounts
from services.neurocomment._runtime import (
    ListenerBusyWarmingError,
    clear_neurocomment_listener,
    neurocomment_runtime_status,
    on_post,
    reconcile_neurocomment_on_startup,
    reconcile_neurocomment_runtime,
    remember_neurocomment_listener,
    shutdown_neurocomment_on_shutdown,
    shutdown_neurocomment_runtime,
    start_neurocomment,
    stop_neurocomment,
)
from services.neurocomment._runtime_operations import (
    ListenerBusyBulkMessagesError,
    ListenerBusyChatBroadcastError,
    ListenerBusyDiscoveryError,
    ListenerBusyMasstaggingError,
    ListenerBusyNeuroshillingError,
    ListenerBusyUserParserError,
)
from services.neurocomment.bans import check_campaign_channel_bans
from services.neurocomment.board import load_neurocomment_board
from services.neurocomment.campaigns import (
    assign_account_to_campaign,
    count_campaign_challenge_outcomes,
    create_campaign,
    deactivate_channel,
    delete_campaign,
    link_channel,
    list_campaign_accounts,
    list_campaign_challenges,
    list_campaign_channels,
    list_campaigns,
    list_channel_challenges,
    remove_account_from_campaign,
    set_account_channels,
    set_solver_enabled,
    skip_pair,
    update_campaign_prompt,
    update_campaign_replace_rule,
)
from services.neurocomment.campaigns import (
    set_status as set_campaign_status,
)

# The guardian-bot solver, public for the chat broadcast's joins (its one other caller).
from services.neurocomment.challenge import solve_if_present as solve_join_challenge
from services.neurocomment.comments_page import list_comments_page
from services.neurocomment.discovery import (
    adopt_candidates,
    load_discovery,
    start_discovery,
)
from services.neurocomment.engine import handle_new_post
from services.neurocomment.limits import load_account_limits, save_account_limits
from services.neurocomment.onboarding import onboard_account_channel, onboard_campaign
from services.neurocomment.settings_store import (
    load_settings as load_neurocomment_settings,
)
from services.neurocomment.settings_store import (
    save_settings as save_neurocomment_settings,
)

__all__ = [
    "ChannelNotInCampaignError",
    "InvalidCursorError",
    "ListenerBusyBulkMessagesError",
    "ListenerBusyChatBroadcastError",
    "ListenerBusyDiscoveryError",
    "ListenerBusyMasstaggingError",
    "ListenerBusyNeuroshillingError",
    "ListenerBusyUserParserError",
    "ListenerBusyWarmingError",
    "adopt_candidates",
    "assign_account_to_campaign",
    "check_campaign_channel_bans",
    "clear_neurocomment_listener",
    "count_campaign_challenge_outcomes",
    "create_campaign",
    "deactivate_channel",
    "delete_campaign",
    "expand_discovery_keywords",
    "handle_new_post",
    "link_channel",
    "list_campaign_accounts",
    "list_campaign_challenges",
    "list_campaign_channels",
    "list_campaigns",
    "list_channel_challenges",
    "list_comments_page",
    "list_search_accounts",
    "load_account_limits",
    "load_discovery",
    "load_neurocomment_board",
    "load_neurocomment_settings",
    "neurocomment_runtime_status",
    "on_post",
    "onboard_account_channel",
    "onboard_campaign",
    "reconcile_neurocomment_on_startup",
    "reconcile_neurocomment_runtime",
    "remember_neurocomment_listener",
    "remove_account_from_campaign",
    "save_account_limits",
    "save_neurocomment_settings",
    "set_account_channels",
    "set_campaign_status",
    "set_solver_enabled",
    "shutdown_neurocomment_on_shutdown",
    "shutdown_neurocomment_runtime",
    "skip_pair",
    "solve_join_challenge",
    "start_discovery",
    "start_neurocomment",
    "stop_neurocomment",
    "update_campaign_prompt",
    "update_campaign_replace_rule",
]
