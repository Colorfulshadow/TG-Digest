from __future__ import annotations

from datetime import date
from typing import Any

import pytest

import src.deliver.telegram_deliverer as telegram_deliverer
from src.config.settings import SecretSettings
from src.core.models import Category, DailyReport, MediaAttachment, ReportItem
from src.deliver.bark_deliverer import BarkDeliverer
from src.deliver.telegram_deliverer import TelegramDeliverer
from src.deliver.web_deliverer import WebDeliverer
from src.report.html_renderer import HtmlReportRenderer
from src.report.json_renderer import JsonReportRenderer
from src.report.markdown_renderer import MarkdownReportRenderer


def sample_report() -> DailyReport:
    item = ReportItem(
        title="Important",
        summary="A useful update",
        importance=1,
        category=Category.NEWS,
        links=["https://t.me/c/1/2"],
    )
    return DailyReport(
        report_date=date(2026, 6, 20),
        title="Daily",
        top_items=[item],
        sections={"news": [item]},
    )


def sample_media_report(tmp_path, *, image_count: int = 1) -> DailyReport:
    media = []
    for index in range(image_count):
        image_path = tmp_path / f"image-{index}.jpg"
        image_path.write_bytes(f"fake-image-{index}".encode())
        media.append(
            MediaAttachment(
                kind="image",
                path=str(image_path),
                url=f"/media/image-{index}.jpg",
                source_link="https://t.me/c/1/2",
                message_id=2 + index,
            )
        )
    item = ReportItem(
        title="Image item",
        summary="A visual update",
        importance=1,
        category=Category.MEDICAL,
        links=["https://t.me/c/1/2"],
        media=media,
    )
    return DailyReport(
        report_date=date(2026, 6, 20),
        title="Daily",
        top_items=[item],
        sections={"medical": [item]},
    )


def test_renderers_produce_expected_formats():
    report = sample_report()

    markdown = MarkdownReportRenderer().render(report)
    html = HtmlReportRenderer().render(report)
    json_text = JsonReportRenderer().render(report)

    assert "# Daily" in markdown
    assert "今日必读" in markdown
    assert "原文" in html
    assert "喜欢" in html
    assert '"title": "Daily"' in json_text


def test_renderers_include_inline_images(tmp_path):
    report = sample_media_report(tmp_path)

    markdown = MarkdownReportRenderer().render(report)
    html = HtmlReportRenderer().render(report)
    json_text = JsonReportRenderer().render(report)

    assert "![Image item](/media/image-0.jpg)" in markdown
    assert '<img src="/media/image-0.jpg"' in html
    assert '"media"' in json_text


@pytest.mark.asyncio
async def test_web_deliverer_writes_report_files(tmp_path):
    deliverer = WebDeliverer(output_dir=tmp_path)

    await deliverer.deliver(sample_report())

    assert len(list(tmp_path.glob("*.md"))) == 1
    assert len(list(tmp_path.glob("*.html"))) == 1
    assert len(list(tmp_path.glob("*.json"))) == 1


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.photos: list[dict] = []
        self.media_groups: list[dict] = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)

    async def send_photo(self, **kwargs):
        self.photos.append(kwargs)

    async def send_media_group(self, **kwargs):
        self.media_groups.append(kwargs)


@pytest.mark.asyncio
async def test_telegram_deliverer_uses_injected_bot(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TG_TARGET_CHAT_ID", "test-chat")
    secrets = SecretSettings()
    bot = FakeBot()
    deliverer = TelegramDeliverer(secrets, bot=bot)

    await deliverer.deliver(sample_report())

    assert bot.sent
    assert bot.sent[0]["chat_id"] == "test-chat"
    assert "<b>Daily</b>" in bot.sent[0]["text"]
    assert bot.sent[0]["parse_mode"] == "HTML"
    assert bot.sent[0]["disable_web_page_preview"] is True


@pytest.mark.asyncio
async def test_telegram_deliverer_chunks_long_reports(monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TG_TARGET_CHAT_ID", "test-chat")
    secrets = SecretSettings()
    bot = FakeBot()
    items = [
        ReportItem(
            title=f"Item {index}",
            summary="A long but readable update. " * 80,
            importance=1,
            category=Category.NEWS,
            links=[f"https://t.me/c/1/{index}"],
        )
        for index in range(12)
    ]
    report = DailyReport(
        report_date=date(2026, 6, 20),
        title="Daily",
        top_items=items,
        sections={"news": items},
    )

    await TelegramDeliverer(secrets, bot=bot, preview_chars=0).deliver(report)

    assert len(bot.sent) > 1
    assert all(len(call["text"]) <= 4096 for call in bot.sent)
    assert all(call["parse_mode"] == "HTML" for call in bot.sent)


@pytest.mark.asyncio
async def test_telegram_deliverer_sends_report_images(monkeypatch, tmp_path):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TG_TARGET_CHAT_ID", "test-chat")
    secrets = SecretSettings()
    bot = FakeBot()

    await TelegramDeliverer(secrets, bot=bot).deliver(sample_media_report(tmp_path))

    assert bot.sent
    assert len(bot.photos) == 1
    assert bot.media_groups == []
    assert bot.photos[0]["chat_id"] == "test-chat"
    assert bot.photos[0]["caption"].startswith("<b>Image item</b>")
    assert bot.photos[0]["parse_mode"] == "HTML"


@pytest.mark.asyncio
async def test_telegram_deliverer_groups_item_images(monkeypatch, tmp_path):
    monkeypatch.setenv("TG_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TG_TARGET_CHAT_ID", "test-chat")
    secrets = SecretSettings()
    bot = FakeBot()

    await TelegramDeliverer(secrets, bot=bot).deliver(sample_media_report(tmp_path, image_count=3))

    assert bot.photos == []
    assert len(bot.media_groups) == 1
    media = bot.media_groups[0]["media"]
    assert len(media) == 3
    assert media[0].caption.startswith("<b>Image item</b>")
    assert media[0].parse_mode == "HTML"
    assert media[1].caption is None
    assert media[2].caption is None


@pytest.mark.asyncio
async def test_telegram_deliverer_builds_bot_with_proxy(monkeypatch):
    built: dict[str, object] = {}

    class FakeRequest:
        def __init__(self, *, proxy: str) -> None:
            built["proxy"] = proxy

    class ConstructedBot(FakeBot):
        def __init__(self, *, token: str, request: FakeRequest) -> None:
            super().__init__()
            built["token"] = token
            built["request"] = request

    monkeypatch.setattr(telegram_deliverer, "HTTPXRequest", FakeRequest)
    monkeypatch.setattr(telegram_deliverer, "Bot", ConstructedBot)
    secrets = SecretSettings(
        TG_BOT_TOKEN="test-token",
        TG_TARGET_CHAT_ID="test-chat",
        TG_PROXY_URL="socks://127.0.0.1:10808",
    )

    await TelegramDeliverer(secrets).deliver(sample_report())

    assert built["token"] == "test-token"
    assert built["proxy"] == "socks5://127.0.0.1:10808"


@pytest.mark.asyncio
async def test_bark_deliverer_posts_summary():
    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def post(self, url, data) -> None:
            self.calls.append({"url": url, "data": data})

    client = FakeClient()
    secrets = SecretSettings(BARK_URL="https://api.day.app/test-key", BARK_GROUP="Digest")

    await BarkDeliverer(secrets, client=client).deliver(sample_report())

    assert client.calls[0]["url"] == "https://api.day.app/test-key"
    assert client.calls[0]["data"]["title"] == "Daily"
    assert client.calls[0]["data"]["group"] == "Digest"
