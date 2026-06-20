from __future__ import annotations

import re
from collections.abc import Sequence

from src.core.models import CleanMessage, RawMessage

CHATTER = {
    "ok",
    "收到",
    "好的",
    "好",
    "嗯",
    "啊",
    "哈哈",
    "哈哈哈",
    "赞",
    "谢谢",
    "thx",
    "thanks",
}
EMOJI_ONLY_RE = re.compile(r"^[\W_]+$", re.UNICODE)


class NoiseFilter:
    def __init__(
        self,
        *,
        drop_stickers: bool = True,
        drop_short_chatter: bool = True,
        short_chatter_max_len: int = 6,
    ) -> None:
        self.drop_stickers = drop_stickers
        self.drop_short_chatter = drop_short_chatter
        self.short_chatter_max_len = short_chatter_max_len

    def apply(self, messages: Sequence[RawMessage | CleanMessage]) -> list[CleanMessage]:
        cleaned: list[CleanMessage] = []
        for message in messages:
            clean = _to_clean(message)
            if self._is_noise(clean):
                continue
            cleaned.append(clean)
        return cleaned

    def _is_noise(self, message: CleanMessage) -> bool:
        text = message.text.strip()
        media_kind = message.meta.get("media_kind")
        if self.drop_stickers and (media_kind == "sticker" or message.meta.get("is_sticker")):
            return True
        if not text and media_kind in {"image", "video", "webpage"}:
            return False
        if not text and self.drop_stickers and message.meta.get("has_media"):
            return True
        if not text:
            return True
        compact = re.sub(r"\s+", "", text).lower()
        if self.drop_short_chatter and len(compact) <= self.short_chatter_max_len:
            if compact in CHATTER or EMOJI_ONLY_RE.match(compact):
                return True
        return False


def _to_clean(message: RawMessage | CleanMessage) -> CleanMessage:
    if isinstance(message, CleanMessage):
        return message.model_copy(update={"text": message.text.strip()})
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
