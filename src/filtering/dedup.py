from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence

from src.core.models import CleanMessage, RawMessage

URL_RE = re.compile(r"https?://\S+")
SPACE_RE = re.compile(r"\s+")


class DedupFilter:
    def apply(self, messages: Sequence[RawMessage | CleanMessage]) -> list[CleanMessage]:
        seen: set[str] = set()
        result: list[CleanMessage] = []
        for message in messages:
            clean = _to_clean(message)
            fingerprint = self.fingerprint(clean.text)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            result.append(clean.model_copy(update={"fingerprint": fingerprint}))
        return result

    @staticmethod
    def fingerprint(text: str) -> str:
        normalized = URL_RE.sub("", text.lower())
        normalized = SPACE_RE.sub(" ", normalized).strip()
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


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
