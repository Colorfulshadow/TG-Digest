from __future__ import annotations

import re
from html import unescape

import httpx

from src.core.logging import get_logger
from src.core.models import CleanMessage

log = get_logger("enrichment.links")

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
META_DESC_RE = re.compile(
    r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\'](.*?)["\']',
    re.I | re.S,
)


async def enrich_link_contexts(
    messages: list[CleanMessage], *, max_links: int, max_chars: int
) -> list[CleanMessage]:
    urls = []
    for message in messages:
        for url in message.meta.get("urls", []):
            if url not in urls and not _is_telegram_url(url):
                urls.append(url)
            if len(urls) >= max_links:
                break
        if len(urls) >= max_links:
            break
    if not urls:
        return messages
    contexts = await _fetch_contexts(urls, max_chars=max_chars)
    if not contexts:
        return messages
    enriched = []
    for message in messages:
        meta = dict(message.meta)
        message_contexts = [contexts[url] for url in meta.get("urls", []) if url in contexts]
        if message_contexts:
            meta["url_contexts"] = message_contexts
        enriched.append(message.model_copy(update={"meta": meta}))
    return enriched


async def _fetch_contexts(urls: list[str], *, max_chars: int) -> dict[str, str]:
    result: dict[str, str] = {}
    async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
        for url in urls:
            try:
                response = await client.get(url, headers={"User-Agent": "TG-Digest/0.1"})
                content_type = response.headers.get("content-type", "")
                if response.status_code >= 400 or "text/html" not in content_type:
                    continue
                text = response.text[:200_000]
                context = _html_context(url, text, max_chars=max_chars)
                if context:
                    result[url] = context
            except Exception as exc:
                log.debug("Link context fetch failed url={} error={}", url, exc)
    return result


def _html_context(url: str, html: str, *, max_chars: int) -> str:
    title = _match(TITLE_RE, html)
    description = _match(META_DESC_RE, html)
    parts = [f"URL: {url}"]
    if title:
        parts.append(f"Title: {title}")
    if description:
        parts.append(f"Description: {description}")
    return "\n".join(parts)[:max_chars]


def _match(pattern: re.Pattern[str], text: str) -> str:
    match = pattern.search(text)
    if not match:
        return ""
    return re.sub(r"\s+", " ", unescape(match.group(1))).strip()


def _is_telegram_url(url: str) -> bool:
    return "t.me/" in url or "telegram.me/" in url
