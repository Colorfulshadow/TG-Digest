from __future__ import annotations

import httpx

from src.config.proxy import proxy_for
from src.config.settings import SecretSettings
from src.core.models import DailyReport


class MissingNtfyConfigError(RuntimeError):
    """Raised when ntfy delivery is enabled without NTFY_URL."""


class NtfyDeliverer:
    name = "ntfy"

    def __init__(self, secrets: SecretSettings, *, client: httpx.AsyncClient | None = None) -> None:
        self.secrets = secrets
        self.client = client

    async def deliver(self, report: DailyReport) -> None:
        url = self.secrets.reveal("ntfy_url")
        if not url:
            raise MissingNtfyConfigError("NTFY_URL must be configured in .env")
        body = "\n".join(item.title for item in report.top_items[:5]) or report.title
        headers = {"Title": report.title, "Tags": "newspaper"}
        if self.client:
            await self.client.post(url, content=body, headers=headers)
            return
        proxy = proxy_for(self.secrets, "llm")
        async with httpx.AsyncClient(
            timeout=20, proxy=proxy.httpx_url if proxy else None
        ) as client:
            await client.post(url, content=body, headers=headers)
