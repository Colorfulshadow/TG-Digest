from __future__ import annotations

from datetime import UTC, datetime

from src.core.models import Category, CleanMessage, GroupConfig
from src.llm.prompts import PromptRegistry


def test_prompt_registry_builds_base_category_and_messages():
    registry = PromptRegistry()
    group = GroupConfig(
        tg_chat_id=-1001,
        title="Medical",
        category=Category.MEDICAL,
        max_tokens=100,
    )
    message = CleanMessage(
        tg_chat_id=-1001,
        tg_msg_id=9,
        sender="alice",
        text="New guideline update",
        ts=datetime.now(UTC),
        link="https://t.me/c/1/9",
        meta={"mentions_me": True},
    )

    prompt = registry.build(group, [message], username="me", preferences="用户喜欢指南更新")

    assert "Medical-channel focus" in prompt[0]["content"]
    assert "M1 priority" in prompt[0]["content"]
    assert "New guideline update" in prompt[1]["content"]
    assert "https://t.me/c/1/9" in prompt[1]["content"]
    assert "SELF_RELATED" in prompt[1]["content"]
    assert "用户喜欢指南更新" in prompt[1]["content"]


def test_custom_prompt_replaces_category_template():
    registry = PromptRegistry()
    group = GroupConfig(
        tg_chat_id=-1001,
        title="Custom",
        category=Category.NEWS,
        custom_prompt="Custom focus for {group_title}",
    )

    prompt = registry.build(group, [], username="")

    assert "Custom focus for Custom" in prompt[0]["content"]
    assert "News-channel focus" not in prompt[0]["content"]


def test_military_category_uses_military_template():
    registry = PromptRegistry()
    group = GroupConfig(
        tg_chat_id=-1001,
        title="Military",
        category=Category.MILITARY,
    )

    prompt = registry.build(group, [])

    assert "Military and security focus" in prompt[0]["content"]


def test_reduce_prompt_defaults_to_simplified_chinese():
    prompt = PromptRegistry().reduce_prompt("[]", top_n=3)

    assert "Simplified Chinese" in prompt[0]["content"]
