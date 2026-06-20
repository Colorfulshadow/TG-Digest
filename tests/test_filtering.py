from __future__ import annotations

from datetime import UTC, datetime

from src.core.models import RawMessage
from src.filtering.chain import FilterChain
from src.filtering.dedup import DedupFilter
from src.filtering.links import LinkFilter
from src.filtering.noise import NoiseFilter


def raw(msg_id: int, text: str, **meta) -> RawMessage:
    return RawMessage(
        tg_chat_id=-1001,
        tg_msg_id=msg_id,
        text=text,
        ts=datetime.now(UTC),
        meta=meta,
    )


def test_filter_chain_drops_noise_deduplicates_and_marks_links():
    chain = FilterChain([NoiseFilter(), DedupFilter(), LinkFilter()])

    messages = chain.apply(
        [
            raw(1, "收到"),
            raw(2, "Important update https://t.co/a"),
            raw(3, "Important update https://bit.ly/b"),
            raw(4, "", has_media=True),
        ]
    )

    assert len(messages) == 1
    assert messages[0].tg_msg_id == 2
    assert messages[0].meta["short_links"] == ["https://t.co/a"]


def test_link_filter_includes_webpage_preview_url():
    messages = LinkFilter().apply(
        [
            raw(
                1,
                "preview",
                webpage={"url": "https://example.com/article", "title": "Article"},
            )
        ]
    )

    assert messages[0].meta["urls"] == ["https://example.com/article"]


def test_dedup_keeps_distinct_media_messages_with_empty_text():
    messages = FilterChain([NoiseFilter(), DedupFilter()]).apply(
        [
            raw(10, "", has_media=True, media_kind="image"),
            raw(11, "", has_media=True, media_kind="image"),
        ]
    )

    assert [message.tg_msg_id for message in messages] == [10, 11]


def test_noise_filter_drops_stickers_before_media_preservation():
    messages = FilterChain([NoiseFilter(), DedupFilter()]).apply(
        [
            raw(12, "", has_media=True, media_kind="sticker", is_sticker=True),
            raw(13, "", has_media=True, media_kind="image"),
        ]
    )

    assert [message.tg_msg_id for message in messages] == [13]
