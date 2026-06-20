from __future__ import annotations

import re
from collections.abc import Sequence

from src.core.models import CleanMessage, RawMessage

URL_RE = re.compile(r"https?://[^\s)>\]]+")
SHORT_HOSTS = ("t.co", "bit.ly", "tinyurl.com", "suo.im", "is.gd")


class LinkFilter:
    def __init__(self, *, expand_short_links: bool = False) -> None:
        self.expand_short_links = expand_short_links

    def apply(self, messages: Sequence[RawMessage | CleanMessage]) -> list[CleanMessage]:
        result: list[CleanMessage] = []
        for message in messages:
            clean = _to_clean(message)
            urls = URL_RE.findall(clean.text)
            webpage = clean.meta.get("webpage") or {}
            webpage_url = str(webpage.get("url") or "")
            if webpage_url and webpage_url not in urls:
                urls.append(webpage_url)
            short_links = [url for url in urls if any(host in url for host in SHORT_HOSTS)]
            meta = dict(clean.meta)
            if urls:
                meta["urls"] = urls
            if short_links:
                meta["short_links"] = short_links
                meta["short_links_expanded"] = False
            result.append(clean.model_copy(update={"meta": meta}))
        return result


def _to_clean(message: RawMessage | CleanMessage) -> CleanMessage:
    if isinstance(message, CleanMessage):
        return message
    return CleanMessage(
        group_id=message.group_id,
        tg_chat_id=message.tg_chat_id,
        tg_msg_id=message.tg_msg_id,
        sender=message.sender,
        text=message.text.strip(),
        ts=message.ts,
        link=message.link,
        meta=message.meta,
    )
