from __future__ import annotations

import httpx

from src.config.proxy import proxy_for
from src.config.settings import SecretSettings
from src.core.models import DailyReport


class MissingBarkConfigError(RuntimeError):
    """Raised when Bark delivery is enabled without BARK_URL."""


class BarkDeliverer:
    name = "bark"

    def __init__(self, secrets: SecretSettings, *, client: httpx.AsyncClient | None = None) -> None:
        self.secrets = secrets
        self.client = client

    async def deliver(self, report: DailyReport) -> None:
        url = self.secrets.reveal("bark_url")
        if not url:
            raise MissingBarkConfigError("BARK_URL must be configured in .env")
        body = "\n".join(item.title for item in report.top_items[:5]) or report.title
        payload = {
            "title": report.title,
            "body": body,
            "group": self.secrets.reveal("bark_group") or "TG-Digest",
        }
        if self.client:
            await self.client.post(url, data=payload)
            return
        proxy = proxy_for(self.secrets, "llm")
        async with httpx.AsyncClient(
            timeout=20, proxy=proxy.httpx_url if proxy else None
        ) as client:
            await client.post(url, data=payload)
