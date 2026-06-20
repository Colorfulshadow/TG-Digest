from __future__ import annotations

from src.config.settings import CostConfig
from src.core.models import Usage


def combine_usage(usages: list[Usage]) -> Usage:
    return Usage(
        prompt_tokens=sum(item.prompt_tokens for item in usages),
        completion_tokens=sum(item.completion_tokens for item in usages),
        cost_usd=sum(item.cost_usd for item in usages),
        elapsed_ms=sum(item.elapsed_ms for item in usages),
    )


def estimate_cost(stage: str, usage: Usage, cost_config: CostConfig) -> float:
    if stage == "reduce":
        input_rate = cost_config.reduce_input_per_1k
        output_rate = cost_config.reduce_output_per_1k
    else:
        input_rate = cost_config.map_input_per_1k
        output_rate = cost_config.map_output_per_1k
    return usage.prompt_tokens / 1000 * input_rate + usage.completion_tokens / 1000 * output_rate
