from __future__ import annotations

from html import escape
from typing import Any

from anyio import Path as AsyncPath
from telegram import Bot, InputMediaPhoto
from telegram.request import HTTPXRequest

from src.config.proxy import proxy_for
from src.config.settings import SecretSettings
from src.core.models import DailyReport, MediaAttachment, ReportItem

SECTION_PERSONAL = "\u4e0e\u6211\u76f8\u5173"
SECTION_TOP = "\u4eca\u65e5\u5fc5\u8bfb"
OPEN_FULL_REPORT = "\u6253\u5f00\u5b8c\u6574\u62a5\u544a"
TRUNCATED_NOTICE = "\u5185\u5bb9\u8f83\u957f, \u8bf7\u6253\u5f00 Web \u5b8c\u6574\u62a5\u544a\u3002"
SOURCE_LABEL = "\u539f\u6587"
MENTION_FLAG = " [@\u6211]"


class MissingTelegramBotCredentialsError(RuntimeError):
    """Raised when Telegram bot delivery is enabled without credentials."""


class TelegramDeliverer:
    name = "telegram"

    def __init__(
        self,
        secrets: SecretSettings,
        *,
        bot: Any | None = None,
        preview_chars: int = 20000,
        web_url: str | None = None,
    ) -> None:
        self.secrets = secrets
        self.bot = bot
        self.preview_chars = preview_chars
        self.web_url = web_url

    async def deliver(self, report: DailyReport) -> None:
        token = self.secrets.reveal("tg_bot_token")
        chat_id = self.secrets.reveal("tg_target_chat_id")
        if not token or not chat_id:
            raise MissingTelegramBotCredentialsError(
                "TG_BOT_TOKEN and TG_TARGET_CHAT_ID must be configured in .env"
            )
        bot = self.bot or self._build_bot(token)
        blocks = _limit_blocks(_report_blocks(report, web_url=self.web_url), self.preview_chars)
        for chunk in _chunks_by_block(blocks, 3800):
            await bot.send_message(
                chat_id=chat_id,
                text=chunk,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        for item, media_group in _report_media_groups(report):
            await _send_media_group(bot, chat_id, item, media_group)

    def _build_bot(self, token: str) -> Bot:
        proxy = proxy_for(self.secrets, "tg")
        if proxy is None:
            return Bot(token=token)
        return Bot(token=token, request=HTTPXRequest(proxy=proxy.httpx_url))


async def _send_media_group(
    bot: Any, chat_id: str, item: ReportItem, media_group: list[MediaAttachment]
) -> None:
    photos = []
    for media in media_group:
        photo = await _photo_input(media)
        if photo is not None:
            photos.append(photo)
    if not photos:
        return
    if len(photos) == 1:
        await bot.send_photo(
            chat_id=chat_id,
            photo=photos[0],
            caption=_photo_caption(item),
            parse_mode="HTML",
        )
        return
    for index, chunk in enumerate(_chunks(photos, 10)):
        caption = _photo_caption(item) if index == 0 else None
        input_media = [
            InputMediaPhoto(
                media=photo,
                caption=caption if item_index == 0 else None,
                parse_mode="HTML" if caption and item_index == 0 else None,
            )
            for item_index, photo in enumerate(chunk)
        ]
        await bot.send_media_group(chat_id=chat_id, media=input_media)


async def _photo_input(media: MediaAttachment) -> bytes | str | None:
    if media.path:
        path = AsyncPath(media.path)
        if await path.exists():
            return await path.read_bytes()
    if media.url and str(media.url).startswith(("http://", "https://")):
        return str(media.url)
    return None


def _chunks(items: list[Any], size: int) -> list[list[Any]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def _report_blocks(report: DailyReport, *, web_url: str | None) -> list[str]:
    blocks = [
        f"<b>{escape(report.title)}</b>",
        f"<i>{escape(report.generated_at.strftime('%Y-%m-%d %H:%M'))}</i>",
    ]
    if report.personal_items:
        blocks.extend(_section_blocks(SECTION_PERSONAL, report.personal_items))
    if report.top_items:
        blocks.extend(_section_blocks(SECTION_TOP, report.top_items, ordered=True))
    for category, items in report.sections.items():
        if not items:
            continue
        blocks.extend(_section_blocks(str(category), items))
    if web_url:
        blocks.append(f'<a href="{escape(web_url, quote=True)}">{OPEN_FULL_REPORT}</a>')
    return blocks


def _section_blocks(title: str, items: list[ReportItem], *, ordered: bool = False) -> list[str]:
    blocks = [f"<b>{escape(title)}</b>"]
    for index, item in enumerate(items, start=1):
        marker = f"{index}." if ordered else "-"
        blocks.append(_item_line(item, marker=marker))
    return blocks


def _item_line(item: ReportItem, *, marker: str) -> str:
    title = escape(_truncate_plain(item.title, 180))
    summary = escape(_truncate_plain(item.summary, 900))
    flags = f" <b>{MENTION_FLAG}</b>" if item.mentions_me else ""
    links = " ".join(
        f'<a href="{escape(link, quote=True)}">{SOURCE_LABEL}</a>' for link in item.links[:3]
    )
    parts = [f"{marker} <b>{title}</b>{flags}"]
    if summary:
        parts.append(summary)
    if links:
        parts.append(links)
    return "\n  ".join(parts)


def _limit_blocks(blocks: list[str], limit: int) -> list[str]:
    if limit <= 0:
        return blocks
    selected: list[str] = []
    total = 0
    for block in blocks:
        next_total = total + len(block) + (2 if selected else 0)
        if next_total > limit:
            selected.append(f"...\n\n{TRUNCATED_NOTICE}")
            return selected
        selected.append(block)
        total = next_total
    return selected


def _chunks_by_block(blocks: list[str], size: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for block in blocks:
        if not block:
            continue
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= size:
            current = candidate
            continue
        if current:
            chunks.append(current)
        current = block
    if current:
        chunks.append(current)
    return chunks or [""]


def _truncate_plain(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return f"{value[: max(0, limit - 3)].rstrip()}..."


def _report_media_groups(report: DailyReport) -> list[tuple[ReportItem, list[MediaAttachment]]]:
    result: list[tuple[ReportItem, list[MediaAttachment]]] = []
    seen: set[tuple[str | None, str | None, int | None]] = set()
    for item in [
        *report.personal_items,
        *report.top_items,
        *(section_item for items in report.sections.values() for section_item in items),
    ]:
        media_group = []
        for media in item.media:
            if media.kind != "image":
                continue
            key = _media_key(media)
            if key in seen:
                continue
            seen.add(key)
            media_group.append(media)
        if media_group:
            result.append((item, media_group))
    return result


def _media_key(media: MediaAttachment) -> tuple[str | None, str | None, int | None]:
    return (media.path, media.url, media.message_id)


def _photo_caption(item: ReportItem) -> str:
    title = escape(_truncate_plain(item.title, 160))
    summary = escape(_truncate_plain(item.summary, 650))
    if summary:
        return f"<b>{title}</b>\n{summary}"
    return f"<b>{title}</b>"
