from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from telethon.tl.types import DocumentAttributeSticker

from src.core.models import Category, GroupConfig
from src.ingest.telegram_source import TelegramSource


@dataclass
class FakeDialog:
    id: int
    name: str
    is_channel: bool = False
    is_group: bool = True
    is_user: bool = False
    unread_count: int = 0
    entity: object | None = None


class FakeChat:
    def __init__(self, username: str | None = None) -> None:
        self.username = username


class FakeMessage:
    def __init__(
        self,
        msg_id: int,
        text: str,
        *,
        chat: object | None = None,
        date: datetime | None = None,
        sender_id: int | None = 42,
    ) -> None:
        self.id = msg_id
        self.message = text
        self.date = date or datetime.now(UTC)
        self.sender_id = sender_id
        self.sender = None
        self.chat = chat
        self.media = None
        self.mentioned = False


class FakeDocument:
    def __init__(self, mime_type: str, attributes=None) -> None:
        self.mime_type = mime_type
        self.attributes = attributes or []


class FakeMe:
    id = 99
    username = "me_user"
    first_name = "Me"
    last_name = ""


class FakeClient:
    def __init__(self, dialogs=None, messages=None) -> None:
        self.dialogs = dialogs or []
        self.messages = messages or {}
        self.download_calls = 0

    async def iter_dialogs(self):
        for dialog in self.dialogs:
            yield dialog

    async def get_me(self):
        return FakeMe()

    async def iter_messages(self, entity, min_id=0, reverse=False, limit=100):
        candidates = [message for message in self.messages.get(entity, []) if message.id > min_id]
        candidates = sorted(candidates, key=lambda item: item.id, reverse=not reverse)
        for message in candidates[:limit]:
            yield message

    async def download_media(self, message, file):
        self.download_calls += 1
        return file


@pytest.mark.asyncio
async def test_list_dialogs_uses_injected_client():
    client = FakeClient(
        dialogs=[
            FakeDialog(
                id=-1001001, name="Medical Feed", is_channel=True, is_group=False, unread_count=7
            ),
            FakeDialog(id=-1002002, name="Team Chat", unread_count=2),
        ]
    )
    source = TelegramSource(client=client, fetch_pause_s=0)

    dialogs = await source.list_dialogs()

    assert [dialog.title for dialog in dialogs] == ["Medical Feed", "Team Chat"]
    assert dialogs[0].dialog_type == "channel"
    assert dialogs[1].unread_count == 2


@pytest.mark.asyncio
async def test_fetch_respects_cursor_window_and_limit():
    now = datetime.now(UTC)
    client = FakeClient(
        messages={
            -1001001: [
                FakeMessage(1, "old cursor"),
                FakeMessage(2, "too old", date=now - timedelta(hours=30)),
                FakeMessage(3, "kept", chat=FakeChat("public"), date=now),
                FakeMessage(4, "also kept", date=now),
            ]
        }
    )
    source = TelegramSource(client=client, time_window_hours=24, fetch_pause_s=0)
    group = GroupConfig(
        id=10,
        tg_chat_id=-1001001,
        title="Medical Feed",
        category=Category.MEDICAL,
        max_messages=10,
    )

    messages = await source.fetch(group, since_id=1)

    assert [message.tg_msg_id for message in messages] == [3, 4]
    assert messages[0].group_id == 10
    assert messages[0].link == "https://t.me/public/3"
    assert messages[1].link == "https://t.me/c/1001/4"


@pytest.mark.asyncio
async def test_fetch_marks_self_related_messages():
    now = datetime.now(UTC)
    client = FakeClient(
        messages={-1001001: [FakeMessage(4, "hello @me_user", date=now, sender_id=42)]}
    )
    source = TelegramSource(client=client, time_window_hours=24, fetch_pause_s=0)
    group = GroupConfig(id=10, tg_chat_id=-1001001, title="Team", category=Category.GROUPCHAT)

    messages = await source.fetch(group, since_id=0)

    assert messages[0].meta["mentions_me"] is True
    assert source.identity == {"id": 99, "username": "me_user", "first_name": "Me", "last_name": ""}


@pytest.mark.asyncio
async def test_fetch_from_zero_cursor_reads_latest_messages_not_oldest_page():
    now = datetime.now(UTC)
    client = FakeClient(
        messages={
            -1001001: [
                FakeMessage(1, "ancient 1", date=now - timedelta(days=365)),
                FakeMessage(2, "ancient 2", date=now - timedelta(days=300)),
                FakeMessage(3, "recent 1", date=now),
                FakeMessage(4, "recent 2", date=now),
            ]
        }
    )
    source = TelegramSource(client=client, time_window_hours=24, fetch_pause_s=0)
    group = GroupConfig(
        id=10,
        tg_chat_id=-1001001,
        title="Medical Feed",
        category=Category.MEDICAL,
        max_messages=2,
    )

    messages = await source.fetch(group, since_id=0)

    assert [message.tg_msg_id for message in messages] == [3, 4]


@pytest.mark.asyncio
async def test_fetch_marks_stickers_without_downloading_them():
    now = datetime.now(UTC)
    sticker = FakeMessage(5, "", date=now)
    sticker.media = object()
    sticker.document = FakeDocument(
        "image/webp",
        attributes=[DocumentAttributeSticker(alt="🙂", stickerset=None)],
    )
    client = FakeClient(messages={-1001001: [sticker]})
    source = TelegramSource(client=client, time_window_hours=24, fetch_pause_s=0)
    group = GroupConfig(id=10, tg_chat_id=-1001001, title="Chat", category=Category.GROUPCHAT)

    messages = await source.fetch(group, since_id=0)

    assert messages[0].meta["media_kind"] == "sticker"
    assert messages[0].meta["is_sticker"] is True
    assert "media_path" not in messages[0].meta
    assert client.download_calls == 0
