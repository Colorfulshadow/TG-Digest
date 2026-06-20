from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from src.config.settings import AppConfig, LLMConfig, ReportConfig
from src.core.models import Category, CleanMessage, GroupConfig, LLMResult, Usage
from src.llm.prompts import PromptRegistry
from src.summarize.summarizer import Summarizer


class FakeLLM:
    def __init__(self, fail_map: bool = False) -> None:
        self.calls: list[tuple[str, list[dict[str, str]]]] = []
        self.fail_map = fail_map

    async def complete(self, messages: list[dict[str, str]], model: str, **opts) -> LLMResult:
        self.calls.append((model, messages))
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
                            }
                        ],
                        "key_items": ["Important"],
                    }
                ),
                usage=Usage(prompt_tokens=10, completion_tokens=5, cost_usd=0.01),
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
