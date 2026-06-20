from __future__ import annotations

from collections.abc import Sequence

from src.core.interfaces import Filter
from src.core.models import CleanMessage, RawMessage


class FilterChain:
    def __init__(self, filters: list[Filter]) -> None:
        self.filters = filters

    def apply(self, messages: Sequence[RawMessage | CleanMessage]) -> list[CleanMessage]:
        current: list[CleanMessage] = [
            message if isinstance(message, CleanMessage) else _to_clean(message)
            for message in messages
        ]
        for filter_ in self.filters:
            current = filter_.apply(current)
        return current


def _to_clean(message: RawMessage) -> CleanMessage:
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
