from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from PIL import Image

from src.config.settings import AppConfig, LLMConfig, MediaConfig, ReportConfig
from src.core.models import Category, CleanMessage, GroupConfig, LLMResult, Usage
from src.llm.prompts import PromptRegistry
from src.summarize.summarizer import Summarizer


class FakeLLM:
    def __init__(
        self,
        fail_map: bool = False,
        malformed_reduce: bool = False,
        mentions_reduce: bool = False,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_map = fail_map
        self.malformed_reduce = malformed_reduce
        self.mentions_reduce = mentions_reduce

    async def complete(self, messages: list[dict], model: str, **opts) -> LLMResult:
        self.calls.append({"model": model, "stage": opts.get("stage"), "messages": messages})
        if opts.get("stage") == "media":
            return LLMResult(
                text="图片显示一组骨骼样本, 需要按图片内容总结。",
                usage=Usage(prompt_tokens=7, completion_tokens=5, cost_usd=0.005),
            )
        if opts.get("stage") == "map":
            if self.fail_map:
                raise RuntimeError("boom")
            return LLMResult(
                text=json.dumps(
                    {
                        "headline": "group headline",
                        "bullets": [
                            {
                                "title": "Important",
                                "summary": "A thing happened",
                                "importance": 1,
                                "category": "news",
                                "links": ["https://t.me/c/1/2"],
                                "message_ids": [2],
                            }
                        ],
                        "key_items": ["Important"],
                    }
                ),
                usage=Usage(prompt_tokens=10, completion_tokens=5, cost_usd=0.01),
            )
        if self.malformed_reduce:
            return LLMResult(
                text=json.dumps(
                    {
                        "title": "Daily",
                        "top_items": [{"unexpected": "shape"}],
                        "sections": {"news": [{"unexpected": "shape"}]},
                    }
                ),
                usage=Usage(prompt_tokens=3, completion_tokens=2, cost_usd=0.01),
            )
        if self.mentions_reduce:
            return LLMResult(
                text=json.dumps(
                    {
                        "title": "Daily",
                        "top_items": [
                            {
                                "title": "Ask me",
                                "summary": "Needs my follow-up",
                                "importance": 1,
                                "category": "groupchat",
                                "mentions_me": True,
                            },
                            {
                                "title": "General",
                                "summary": "General news",
                                "importance": 2,
                                "category": "news",
                            },
                        ],
                        "sections": {
                            "groupchat": [
                                {
                                    "title": "Ask me",
                                    "summary": "Needs my follow-up",
                                    "importance": 1,
                                    "category": "groupchat",
                                    "mentions_me": True,
                                }
                            ],
                            "news": [
                                {
                                    "title": "General",
                                    "summary": "General news",
                                    "importance": 2,
                                    "category": "news",
                                }
                            ],
                        },
                    }
                ),
                usage=Usage(prompt_tokens=3, completion_tokens=2, cost_usd=0.01),
            )
        return LLMResult(
            text=json.dumps(
                {
                    "title": "Daily",
                    "top_items": [
                        {
                            "title": "Important",
                            "summary": "A thing happened",
                            "importance": 1,
                            "category": "news",
                            "links": ["https://t.me/c/1/2"],
                        }
                    ],
                    "sections": {
                        "news": [
                            {
                                "title": "Important",
                                "summary": "A thing happened",
                                "importance": 1,
                                "category": "news",
                            }
                        ]
                    },
                }
            ),
            usage=Usage(prompt_tokens=3, completion_tokens=2, cost_usd=0.01),
        )


@pytest.mark.asyncio
async def test_summarizer_map_reduce_with_fake_llm():
    config = AppConfig(llm=LLMConfig(max_concurrency=2), report=ReportConfig(top_n=3))
    llm = FakeLLM()
    summarizer = Summarizer(PromptRegistry(), llm, config)
    group = GroupConfig(id=1, tg_chat_id=-1001, title="News", category=Category.NEWS)
    message = CleanMessage(
        group_id=1,
        tg_chat_id=-1001,
        tg_msg_id=2,
        sender="alice",
        text="News body",
        ts=datetime.now(UTC),
        link="https://t.me/c/1/2",
    )

    summaries = await summarizer.map([group], {1: [message]})
    report = await summarizer.reduce(summaries)

    assert summaries[0].headline == "group headline"
    assert report.title == "Daily"
    assert report.top_items[0].title == "Important"
    assert report.usage.cost_usd == 0.02
    reduce_prompt = llm.calls[-1]["messages"][1]["content"]
    assert "raw_text" not in reduce_prompt
    assert '"message_ids": [2]' in reduce_prompt


@pytest.mark.asyncio
async def test_summarizer_uses_vision_model_for_image_analysis(tmp_path):
    image_path = tmp_path / "photo.jpg"
    Image.new("RGB", (100, 80), "white").save(image_path)
    config = AppConfig(
        llm=LLMConfig(map_model="map-model", max_concurrency=2),
        media=MediaConfig(
            media_dir=str(tmp_path / "media"),
            vision_model="Qwen/Qwen3.6-35B-A3B",
        ),
        report=ReportConfig(top_n=3),
    )
    llm = FakeLLM()
    summarizer = Summarizer(PromptRegistry(), llm, config)
    group = GroupConfig(id=1, tg_chat_id=-1001, title="Medical", category=Category.MEDICAL)
    message = CleanMessage(
        group_id=1,
        tg_chat_id=-1001,
        tg_msg_id=2,
        sender="alice",
        text="",
        ts=datetime.now(UTC),
        link="https://t.me/c/1/2",
        meta={"media_kind": "image", "media_path": str(image_path)},
    )

    summaries = await summarizer.map([group], {1: [message]})
    report = await summarizer.reduce(summaries)

    assert summaries[0].usage.cost_usd == 0.015
    assert summaries[0].bullets[0].media[0].path == str(image_path)
    assert summaries[0].bullets[0].media[0].url == "/media/photo.jpg"
    assert report.top_items[0].media[0].path == str(image_path)
    assert [call["stage"] for call in llm.calls] == ["media", "map", "reduce"]
    assert llm.calls[0]["model"] == "Qwen/Qwen3.6-35B-A3B"
    assert llm.calls[1]["model"] == "map-model"


@pytest.mark.asyncio
async def test_summarizer_skips_reduce_when_no_group_has_new_messages():
    config = AppConfig(llm=LLMConfig(max_concurrency=2), report=ReportConfig(top_n=3))
    llm = FakeLLM()
    summarizer = Summarizer(PromptRegistry(), llm, config)
    group = GroupConfig(id=1, tg_chat_id=-1001, title="News", category=Category.NEWS)

    summaries = await summarizer.map([group], {})
    report = await summarizer.reduce(summaries)

    assert llm.calls == []
    assert report.title == "今日暂无新消息"
    assert report.top_items == []
    assert report.sections == {}
    assert report.usage.total_tokens == 0


@pytest.mark.asyncio
async def test_summarizer_filters_empty_reduce_items_without_untitled():
    config = AppConfig(llm=LLMConfig(max_concurrency=2), report=ReportConfig(top_n=3))
    llm = FakeLLM(malformed_reduce=True)
    summarizer = Summarizer(PromptRegistry(), llm, config)
    group = GroupConfig(id=1, tg_chat_id=-1001, title="News", category=Category.NEWS)
    message = CleanMessage(
        group_id=1,
        tg_chat_id=-1001,
        tg_msg_id=2,
        sender="alice",
        text="News body",
        ts=datetime.now(UTC),
        link="https://t.me/c/1/2",
    )

    summaries = await summarizer.map([group], {1: [message]})
    report = await summarizer.reduce(summaries)

    assert [item.title for item in report.top_items] == ["Important"]
    assert "Untitled" not in report.model_dump_json()


@pytest.mark.asyncio
async def test_mentions_me_items_are_split_from_top_items():
    config = AppConfig(llm=LLMConfig(max_concurrency=2), report=ReportConfig(top_n=3))
    llm = FakeLLM(mentions_reduce=True)
    summarizer = Summarizer(PromptRegistry(), llm, config)
    group = GroupConfig(id=1, tg_chat_id=-1001, title="Chat", category=Category.GROUPCHAT)
    message = CleanMessage(
        group_id=1,
        tg_chat_id=-1001,
        tg_msg_id=2,
        sender="alice",
        text="@me please review",
        ts=datetime.now(UTC),
        meta={"mentions_me": True},
    )

    summaries = await summarizer.map([group], {1: [message]})
    report = await summarizer.reduce(summaries)

    assert [item.title for item in report.personal_items] == ["Ask me"]
    assert [item.title for item in report.top_items] == ["General"]


@pytest.mark.asyncio
async def test_summarizer_degrades_single_group_failure():
    config = AppConfig()
    summarizer = Summarizer(PromptRegistry(), FakeLLM(fail_map=True), config)
    group = GroupConfig(id=1, tg_chat_id=-1001, title="News", category=Category.NEWS)
    message = CleanMessage(
        group_id=1,
        tg_chat_id=-1001,
        tg_msg_id=2,
        sender="alice",
        text="News body",
        ts=datetime.now(UTC),
    )

    summaries = await summarizer.map([group], {1: [message]})

    assert summaries[0].error == "boom"
    assert summaries[0].bullets[0].title == "News summary failed"
