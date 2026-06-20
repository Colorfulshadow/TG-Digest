from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from telethon import TelegramClient, utils
from telethon.errors import FloodWaitError

from src.config.proxy import proxy_for, telethon_proxy_tuple
from src.config.settings import SecretSettings
from src.core.logging import get_logger
from src.core.models import DialogInfo, GroupConfig, RawMessage

log = get_logger("ingest.telegram")


class MissingTelegramCredentialsError(RuntimeError):
    """Raised when a real Telegram client is requested without credentials."""


class TelegramSource:
    def __init__(
        self,
        secrets: SecretSettings | None = None,
        *,
        client: Any | None = None,
        session_path: Path | str = "data/session/tg_digest",
        time_window_hours: int = 24,
        fetch_pause_s: float = 1.0,
    ) -> None:
        self.secrets = secrets
        self.client = client
        self.session_path = Path(session_path)
        self.time_window_hours = time_window_hours
        self.fetch_pause_s = fetch_pause_s

    async def list_dialogs(self) -> list[DialogInfo]:
        async with self._client() as client:
            dialogs: list[DialogInfo] = []
            async for dialog in client.iter_dialogs():
                tg_chat_id = int(getattr(dialog, "id", 0) or utils.get_peer_id(dialog.entity))
                title = (
                    getattr(dialog, "name", None)
                    or getattr(dialog.entity, "title", None)
                    or "Untitled"
                )
                dialogs.append(
                    DialogInfo(
                        tg_chat_id=tg_chat_id,
                        title=title,
                        dialog_type=self._dialog_type(dialog),
                        unread_count=int(getattr(dialog, "unread_count", 0) or 0),
                    )
                )
            log.info("Listed {} Telegram dialogs", len(dialogs))
            return dialogs

    async def fetch(self, group: GroupConfig, since_id: int | None = None) -> list[RawMessage]:
        async with self._client() as client:
            return await self._fetch_with_client(client, group, since_id or 0)

    async def _fetch_with_client(
        self, client: Any, group: GroupConfig, since_id: int
    ) -> list[RawMessage]:
        try:
            return await self._iter_messages(client, group, since_id)
        except FloodWaitError as exc:
            wait_s = int(getattr(exc, "seconds", 1))
            log.warning("Telegram flood wait for group={} seconds={}", group.title, wait_s)
            await asyncio.sleep(wait_s)
            return await self._iter_messages(client, group, since_id)

    async def _iter_messages(
        self, client: Any, group: GroupConfig, since_id: int
    ) -> list[RawMessage]:
        cutoff = datetime.now(UTC) - timedelta(hours=self.time_window_hours)
        messages: list[RawMessage] = []
        log.debug(
            "Fetching Telegram messages group={} since_id={} limit={} cutoff={}",
            group.title,
            since_id,
            group.max_messages,
            cutoff.isoformat(),
        )
        async for message in client.iter_messages(
            group.tg_chat_id,
            min_id=since_id,
            limit=group.max_messages,
        ):
            msg_id = int(getattr(message, "id", 0) or 0)
            if msg_id <= since_id:
                break
            msg_date = self._message_datetime(getattr(message, "date", None))
            if msg_date < cutoff:
                break
            text = (
                getattr(message, "message", None) or getattr(message, "text", None) or ""
            ).strip()
            messages.append(
                RawMessage(
                    group_id=group.id,
                    tg_chat_id=group.tg_chat_id,
                    tg_msg_id=msg_id,
                    sender=self._sender_label(message),
                    text=text,
                    ts=msg_date,
                    link=self._message_link(group.tg_chat_id, message),
                    meta={"has_media": bool(getattr(message, "media", None))},
                )
            )
        messages.sort(key=lambda item: item.tg_msg_id)
        if self.fetch_pause_s > 0:
            await asyncio.sleep(self.fetch_pause_s)
        log.info("Fetched {} Telegram messages for group={}", len(messages), group.title)
        return messages

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[Any]:
        if self.client is not None:
            yield self.client
            return

        secrets = self.secrets or SecretSettings()
        api_id = secrets.reveal("tg_api_id")
        api_hash = secrets.reveal("tg_api_hash")
        if not api_id or not api_hash:
            raise MissingTelegramCredentialsError(
                "TG_API_ID and TG_API_HASH are required for real Telegram access"
            )

        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        proxy = telethon_proxy_tuple(proxy_for(secrets, "tg"))
        client = TelegramClient(str(self.session_path), int(api_id), api_hash, proxy=proxy)
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise MissingTelegramCredentialsError(
                    "Telegram session is not authorized; run python -m src.ingest.login"
                )
            yield client
        finally:
            await client.disconnect()

    @staticmethod
    def _dialog_type(dialog: Any) -> str:
        if getattr(dialog, "is_channel", False):
            return "channel"
        if getattr(dialog, "is_group", False):
            return "group"
        if getattr(dialog, "is_user", False):
            return "user"
        return "unknown"

    @staticmethod
    def _message_datetime(value: datetime | None) -> datetime:
        if value is None:
            return datetime.now(UTC)
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @staticmethod
    def _sender_label(message: Any) -> str | None:
        sender = getattr(message, "sender", None)
        if sender is not None:
            return (
                getattr(sender, "username", None)
                or getattr(sender, "title", None)
                or getattr(sender, "first_name", None)
            )
        sender_id = getattr(message, "sender_id", None)
        return str(sender_id) if sender_id is not None else None

    @staticmethod
    def _message_link(tg_chat_id: int, message: Any) -> str | None:
        msg_id = getattr(message, "id", None)
        if msg_id is None:
            return None
        chat = getattr(message, "chat", None) or getattr(message, "peer_id", None)
        username = getattr(chat, "username", None)
        if username:
            return f"https://t.me/{username}/{msg_id}"

        raw_id = str(abs(int(tg_chat_id)))
        internal_id = raw_id[3:] if raw_id.startswith("100") else raw_id
        return f"https://t.me/c/{internal_id}/{msg_id}"
