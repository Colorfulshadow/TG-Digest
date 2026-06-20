from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from telethon import TelegramClient, utils
from telethon.errors import FloodWaitError
from telethon.tl.types import DocumentAttributeCustomEmoji, DocumentAttributeSticker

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
        media_dir: Path | str = "data/media",
        download_images: bool = True,
    ) -> None:
        self.secrets = secrets
        self.client = client
        self.session_path = Path(session_path)
        self.time_window_hours = time_window_hours
        self.fetch_pause_s = fetch_pause_s
        self.identity: dict[str, Any] | None = None
        self.media_dir = Path(media_dir)
        self.download_images = download_images

    async def get_identity(self) -> dict[str, Any]:
        async with self._client() as client:
            return await self._identity_for_client(client)

    async def list_dialogs(self) -> list[DialogInfo]:
        async with self._client() as client:
            self.identity = await self._identity_for_client(client)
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
        identity = await self._identity_for_client(client)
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
            sender_id = getattr(message, "sender_id", None)
            is_from_self = bool(sender_id and sender_id == identity.get("id"))
            mentions_me = self._mentions_identity(message, text, identity) or is_from_self
            media_meta = await self._media_meta(client, message, group, msg_id)
            messages.append(
                RawMessage(
                    group_id=group.id,
                    tg_chat_id=group.tg_chat_id,
                    tg_msg_id=msg_id,
                    sender=self._sender_label(message),
                    text=text,
                    ts=msg_date,
                    link=self._message_link(group.tg_chat_id, message),
                    meta={
                        "has_media": bool(getattr(message, "media", None)),
                        "sender_id": sender_id,
                        "is_from_self": is_from_self,
                        "mentions_me": mentions_me,
                        **media_meta,
                    },
                )
            )
        messages.sort(key=lambda item: item.tg_msg_id)
        if self.fetch_pause_s > 0:
            await asyncio.sleep(self.fetch_pause_s)
        log.info("Fetched {} Telegram messages for group={}", len(messages), group.title)
        return messages

    async def _identity_for_client(self, client: Any) -> dict[str, Any]:
        if self.identity is not None:
            return self.identity
        me = await client.get_me()
        identity = {
            "id": int(getattr(me, "id", 0) or 0),
            "username": getattr(me, "username", None) or "",
            "first_name": getattr(me, "first_name", None) or "",
            "last_name": getattr(me, "last_name", None) or "",
        }
        self.identity = identity
        log.info(
            "Telegram identity detected id={} username={}",
            identity["id"],
            identity["username"] or "none",
        )
        return identity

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
    def _mentions_identity(message: Any, text: str, identity: dict[str, Any]) -> bool:
        if bool(getattr(message, "mentioned", False)):
            return True
        username = str(identity.get("username") or "").strip().lower()
        if username and f"@{username}" in text.lower():
            return True
        return False

    async def _media_meta(
        self, client: Any, message: Any, group: GroupConfig, msg_id: int
    ) -> dict[str, Any]:
        meta: dict[str, Any] = {}
        media = getattr(message, "media", None)
        if media is None:
            return meta
        grouped_id = getattr(message, "grouped_id", None)
        if grouped_id is not None:
            meta["grouped_id"] = str(grouped_id)
        kind = self._media_kind(message)
        meta["media_kind"] = kind
        if kind == "sticker":
            meta["is_sticker"] = True
        webpage = getattr(media, "webpage", None)
        if webpage is not None:
            meta["webpage"] = {
                "url": str(getattr(webpage, "url", "") or ""),
                "title": str(getattr(webpage, "title", "") or ""),
                "description": str(getattr(webpage, "description", "") or ""),
            }
        if kind != "image" or not self.download_images or not hasattr(client, "download_media"):
            return meta
        try:
            self.media_dir.mkdir(parents=True, exist_ok=True)
            suffix = ".jpg"
            path = (
                self.media_dir
                / f"{group.id or abs(group.tg_chat_id)}-{msg_id}-{uuid4().hex[:8]}{suffix}"
            )
            downloaded = await client.download_media(message, file=str(path))
            if downloaded:
                meta["media_path"] = str(downloaded)
        except Exception as exc:
            log.warning(
                "Telegram media download failed group={} msg_id={} error={}",
                group.title,
                msg_id,
                exc,
            )
        return meta

    @staticmethod
    def _media_kind(message: Any) -> str:
        if TelegramSource._is_sticker(message):
            return "sticker"
        if getattr(message, "photo", None) is not None:
            return "image"
        if getattr(message, "video", None) is not None:
            return "video"
        document = getattr(message, "document", None)
        mime_type = str(getattr(document, "mime_type", "") or "")
        if mime_type.startswith("image/"):
            return "image"
        if mime_type.startswith("video/"):
            return "video"
        media = getattr(message, "media", None)
        if getattr(media, "webpage", None) is not None:
            return "webpage"
        return "media"

    @staticmethod
    def _is_sticker(message: Any) -> bool:
        if getattr(message, "sticker", None) is not None:
            return True
        document = getattr(message, "document", None)
        for attribute in getattr(document, "attributes", []) or []:
            if isinstance(attribute, DocumentAttributeSticker | DocumentAttributeCustomEmoji):
                return True
        mime_type = str(getattr(document, "mime_type", "") or "")
        return mime_type in {"application/x-tgsticker", "application/x-tgsticker-json"}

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
