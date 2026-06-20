from __future__ import annotations

from src.llm.client import litellm_model_name


def test_litellm_model_name_adds_provider_prefix() -> None:
    assert (
        litellm_model_name("deepseek-ai/DeepSeek-V4-Flash", "openai")
        == "openai/deepseek-ai/DeepSeek-V4-Flash"
    )


def test_litellm_model_name_does_not_duplicate_provider_prefix() -> None:
    assert (
        litellm_model_name("openai/deepseek-ai/DeepSeek-V4-Pro", "openai")
        == "openai/deepseek-ai/DeepSeek-V4-Pro"
    )


def test_litellm_model_name_allows_empty_provider() -> None:
    assert litellm_model_name("custom/model", "") == "custom/model"
