from __future__ import annotations

import pytest

from src.config.settings import CostConfig
from src.core.models import Usage
from src.llm.usage import estimate_cost


def test_default_siliconflow_cost_estimates_are_non_zero():
    config = CostConfig()

    assert estimate_cost("map", Usage(prompt_tokens=1000, completion_tokens=1000), config) == (
        pytest.approx(0.00041)
    )
    assert estimate_cost(
        "reduce",
        Usage(prompt_tokens=1000, completion_tokens=1000),
        config,
    ) == pytest.approx(0.004735)
