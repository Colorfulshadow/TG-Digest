from __future__ import annotations

from typing import Any

from telegram import Bot
from telegram.request import HTTPXRequest

from src.config.proxy import proxy_for
from src.config.settings import SecretSettings
from src.core.models import DailyReport
from src.report.markdown_renderer import MarkdownReportRenderer


class MissingTelegramBotCredentialsError(RuntimeError):
    """Raised when Telegram bot delivery is enabled without credentials."""


class TelegramDeliverer:
    name = "telegram"

    def __init__(
        self,
        secrets: SecretSettings,
        *,
        bot: Any | None = None,
        renderer: MarkdownReportRenderer | None = None,
        preview_chars: int = 3000,
        web_url: str | None = None,
    ) -> None:
        self.secrets = secrets
        self.bot = bot
        self.renderer = renderer or MarkdownReportRenderer()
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
        text = self.renderer.render(report)
        if self.web_url:
            text = f"{text}\n\nFull report: {self.web_url}"
        for chunk in _chunks(text[: self.preview_chars], 3900):
            await bot.send_message(chat_id=chat_id, text=chunk, disable_web_page_preview=False)

    def _build_bot(self, token: str) -> Bot:
        proxy = proxy_for(self.secrets, "tg")
        if proxy is None:
            return Bot(token=token)
        return Bot(token=token, request=HTTPXRequest(proxy=proxy.httpx_url))


def _chunks(text: str, size: int) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)] or [""]
