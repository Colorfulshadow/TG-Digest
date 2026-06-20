from __future__ import annotations

import time
from typing import Any

from litellm import acompletion
from tenacity import retry, stop_after_attempt, wait_exponential

from src.config.proxy import apply_http_proxy_env, proxy_for
from src.config.settings import AppConfig, SecretSettings
from src.core.models import LLMResult, Usage
from src.llm.usage import estimate_cost


class MissingLLMCredentialsError(RuntimeError):
    """Raised when a real LLM call is attempted without configured credentials."""


def litellm_model_name(model: str, provider: str | None) -> str:
    model = model.strip()
    provider = (provider or "").strip().strip("/")
    if not provider or model.startswith(f"{provider}/"):
        return model
    return f"{provider}/{model}"


class LiteLLMClient:
    def __init__(self, app_config: AppConfig, secrets: SecretSettings) -> None:
        self.app_config = app_config
        self.secrets = secrets
        apply_http_proxy_env(proxy_for(secrets, "llm"))

    @retry(wait=wait_exponential(multiplier=1, min=1, max=20), stop=stop_after_attempt(3))
    async def complete(self, messages: list[dict[str, str]], model: str, **opts: Any) -> LLMResult:
        api_key = self.secrets.reveal("llm_api_key")
        base_url = self.secrets.reveal("llm_base_url")
        if not api_key or not base_url:
            raise MissingLLMCredentialsError(
                "LLM_API_KEY and LLM_BASE_URL must be configured in .env"
            )

        started = time.perf_counter()
        response = await acompletion(
            model=litellm_model_name(model, self.app_config.llm.litellm_provider),
            messages=messages,
            api_key=api_key,
            api_base=base_url,
            timeout=self.app_config.llm.request_timeout_s,
            temperature=self.app_config.llm.temperature,
            **opts,
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        text = response.choices[0].message.content or ""
        raw_usage = getattr(response, "usage", None)
        usage = Usage(
            prompt_tokens=int(getattr(raw_usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(raw_usage, "completion_tokens", 0) or 0),
            elapsed_ms=elapsed_ms,
        )
        stage = str(opts.get("stage", "map"))
        usage.cost_usd = estimate_cost(stage, usage, self.app_config.cost)
        return LLMResult(text=text, usage=usage)
