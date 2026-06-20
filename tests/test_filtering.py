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
