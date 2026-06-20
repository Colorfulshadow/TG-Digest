from __future__ import annotations

from datetime import UTC, datetime

from PIL import Image

from src.core.models import CleanMessage
from src.enrichment.media import build_contact_sheet, image_messages


def test_build_contact_sheet_from_downloaded_images(tmp_path):
    first = tmp_path / "first.jpg"
    second = tmp_path / "second.jpg"
    Image.new("RGB", (80, 60), "red").save(first)
    Image.new("RGB", (60, 90), "blue").save(second)
    messages = [
        CleanMessage(
            tg_chat_id=-1001,
            tg_msg_id=10,
            sender="alice",
            text="first",
            ts=datetime.now(UTC),
            link="https://t.me/c/1/10",
            meta={"media_kind": "image", "media_path": str(first)},
        ),
        CleanMessage(
            tg_chat_id=-1001,
            tg_msg_id=11,
            sender="alice",
            text="second",
            ts=datetime.now(UTC),
            link="https://t.me/c/1/11",
            meta={"media_kind": "image", "media_path": str(second)},
        ),
    ]

    sheet = build_contact_sheet(messages, tmp_path / "sheets")

    assert [message.tg_msg_id for message in image_messages(messages, limit=10)] == [10, 11]
    assert sheet is not None
    assert sheet.exists()
    with Image.open(sheet) as image:
        assert image.size == (900, 450)
