"""Gateway tests for ``EditComment``: replacing the text of a comment already written."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from telethon import errors
from telethon.tl.functions.channels import GetFullChannelRequest

from core.telegram_client import execute
from schemas.telegram_actions import EditComment
from tests.core.telegram_client.helpers import patch_action_client

_GROUP = SimpleNamespace(id=555)


class _Client:
    """Resolves the linked group and records the edit it is asked to make."""

    def __init__(self, *, linked: int | None = 555, failure: Exception | None = None) -> None:
        self._linked = linked
        self._failure = failure
        self.edits: list[tuple[object, int, str]] = []

    async def connect(self) -> None:
        return None

    async def __call__(self, request: object) -> object:
        assert isinstance(request, GetFullChannelRequest)
        return MagicMock(full_chat=MagicMock(linked_chat_id=self._linked), chats=[_GROUP])

    async def edit_message(self, entity: object, message_id: int, text: str) -> None:
        self.edits.append((entity, message_id, text))
        if self._failure is not None:
            raise self._failure


def _action() -> EditComment:
    return EditComment(channel="news", message_id=77, text="the new text")


@pytest.mark.asyncio
async def test_the_edit_is_made_in_the_linked_group_not_on_the_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client()
    patch_action_client(monkeypatch, client)

    result = await execute("acc", _action(), domain="neurocomment")

    assert result.status == "ok"
    assert result.message_id == 77
    # The comment's id only means something in the discussion group.
    assert client.edits == [(_GROUP, 77, "the new text")]


@pytest.mark.asyncio
async def test_a_message_that_already_reads_this_way_is_a_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retry after a lost answer must settle, not fail: the text is already there."""
    client = _Client(failure=errors.MessageNotModifiedError(request=None))
    patch_action_client(monkeypatch, client)

    result = await execute("acc", _action(), domain="neurocomment")

    assert result.status == "ok"
    assert result.message_id == 77


@pytest.mark.asyncio
async def test_a_refused_edit_names_the_telegram_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client(failure=errors.MessageEditTimeExpiredError(request=None))
    patch_action_client(monkeypatch, client)

    result = await execute("acc", _action(), domain="neurocomment")

    assert result.status == "failed"
    assert result.error_type == "MessageEditTimeExpiredError"


@pytest.mark.asyncio
async def test_a_flood_wait_on_the_edit_is_classified_by_the_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client(failure=errors.FloodWaitError(request=None, capture=17))
    patch_action_client(monkeypatch, client)

    result = await execute("acc", _action(), domain="neurocomment")

    assert result.status == "flood_wait"
    assert result.flood_wait_seconds == 17


@pytest.mark.asyncio
async def test_no_linked_group_refuses_the_edit_without_touching_the_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client(linked=None)
    patch_action_client(monkeypatch, client)

    result = await execute("acc", _action(), domain="neurocomment")

    assert result.status == "failed"
    assert client.edits == []
