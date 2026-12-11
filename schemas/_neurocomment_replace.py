"""Comment auto-replace schemas — split from ``schemas.neurocomment`` for the file-size budget.

Data contract only. After a comment lands, the same account edits it into the operator's
own text once a per-comment delay has run out; this module is the rule the operator
stores on a campaign and the vocabulary one comment's replacement moves through.
Self-contained (pydantic + stdlib), so ``schemas.neurocomment`` re-exports it without a
cycle.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# How ``text`` is read:
# - ``template`` — one text; every ``{a|b}`` group in it yields one of its options.
# - ``variants`` — one ready text per line, sent exactly as written.
ReplaceMode = Literal["template", "variants"]

# One comment's replacement: ``pending`` until its delay runs out and the edit lands,
# then ``replaced``, or ``skipped`` with a ``ReplaceSkipReason`` when it never will.
ReplaceState = Literal["pending", "replaced", "skipped"]

# Why a scheduled replacement was given up. Locale-neutral codes; the SPA owns the wording.
ReplaceSkipReason = Literal[
    # The rule was off, or had no text left, when the delay ran out.
    "rule_disabled",
    # The comment is no longer in the channel.
    "comment_deleted",
    # Telegram no longer lets the author edit a message this old.
    "edit_window_expired",
    # Telegram does not know the message any more.
    "message_gone",
    # The account may not write in that chat any more (banned, muted, out of the chat).
    "not_allowed",
    # The account row is gone from the fleet.
    "account_gone",
    # Every retry was spent on transient failures.
    "retries_exhausted",
]

# Innermost ``{a|b}`` group, resolved repeatedly so nested groups work. Braces without a
# ``|`` are ordinary text.
GROUP_RE = re.compile(r"\{([^{}]*\|[^{}]*)\}")

# Telegram lets an author edit a message for 48 hours; the delay stops an hour short so a
# replacement scheduled at the limit still has room for a retry before the engine's own
# cut-off (``replace_edit_window_hours``).
MAX_REPLACE_DELAY_MINUTES = 47 * 60
_MAX_REPLACE_TEXT_LENGTH = 4000


def replace_options(mode: ReplaceMode, text: str) -> list[str]:
    """The texts a rule can choose between, before any ``{a|b}`` group is resolved."""
    if mode == "variants":
        # ``\n`` only (with its ``\r``), not ``splitlines``: the form counts variants the
        # same way, and a stray vertical tab must not cut a ready text in two.
        return [line.strip() for line in re.split(r"\r?\n", text) if line.strip()]
    stripped = text.strip()
    return [stripped] if stripped else []


def shortest_replace_text(mode: ReplaceMode, text: str) -> str:
    """The emptiest text the rule could ever send (``""`` when it could send nothing).

    A template is only as good as its worst draw: ``{|}`` has options, yet every comment
    it is drawn for would be scheduled just to be skipped.
    """
    options = replace_options(mode, text)
    if mode == "template":
        resolved = []
        for option in options:
            chosen = option
            while (match := GROUP_RE.search(chosen)) is not None:
                least = min(match.group(1).split("|"), key=lambda part: len(part.strip()))
                chosen = chosen[: match.start()] + least + chosen[match.end() :]
            resolved.append(chosen.strip())
        options = resolved
    return min(options, key=len, default="")


class CampaignReplaceRule(BaseModel):
    """The operator's auto-replace rule for one campaign (the route body and the stored row)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    delay_min_minutes: int = Field(ge=1, le=MAX_REPLACE_DELAY_MINUTES)
    delay_max_minutes: int = Field(ge=1, le=MAX_REPLACE_DELAY_MINUTES)
    mode: ReplaceMode
    text: str = Field(max_length=_MAX_REPLACE_TEXT_LENGTH)

    @model_validator(mode="after")
    def _check_rule(self) -> CampaignReplaceRule:
        if self.delay_min_minutes > self.delay_max_minutes:
            msg = "delay_min_minutes must not exceed delay_max_minutes"
            raise ValueError(msg)
        # A switched-off rule may keep a half-written text; a switched-on one must have
        # something to send, or every comment would be scheduled only to be skipped.
        if self.enabled and not shortest_replace_text(self.mode, self.text):
            msg = "an enabled rule needs a non-empty text"
            raise ValueError(msg)
        return self
