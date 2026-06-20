from __future__ import annotations

import asyncio
import time
from typing import Any

from litellm import acompletion

from src.config.proxy import apply_http_proxy_env, proxy_for
from src.config.settings import AppConfig, SecretSettings
from src.core.logging import get_logger
from src.core.models import LLMResult, Usage
from src.llm.usage import estimate_cost

log = get_logger("llm.client")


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

    async def complete(self, messages: list[dict[str, Any]], model: str, **opts: Any) -> LLMResult:
        api_key = self.secrets.reveal("llm_api_key")
        base_url = self.secrets.reveal("llm_base_url")
        if not api_key or not base_url:
            raise MissingLLMCredentialsError(
                "LLM_API_KEY and LLM_BASE_URL must be configured in .env"
            )

        stage = str(opts.get("stage", "map"))
        litellm_model = litellm_model_name(model, self.app_config.llm.litellm_provider)
        attempts = 3
        for attempt in range(1, attempts + 1):
            try:
                return await self._complete_once(
                    messages=messages,
                    model=litellm_model,
                    stage=stage,
                    api_key=api_key,
                    base_url=base_url,
                    opts=opts,
                )
            except Exception as exc:
                if attempt >= attempts:
                    log.warning(
                        "LLM request failed stage={} model={} attempt={} error_type={} error={}",
                        stage,
                        model,
                        attempt,
                        type(exc).__name__,
                        _safe_error(exc),
                    )
                    raise
                wait_s = min(20, 2 ** (attempt - 1))
                log.warning(
                    "LLM request retrying stage={} model={} attempt={} wait_s={} error_type={} error={}",
                    stage,
                    model,
                    attempt,
                    wait_s,
                    type(exc).__name__,
                    _safe_error(exc),
                )
                await asyncio.sleep(wait_s)

        raise RuntimeError("unreachable LLM retry state")

    async def _complete_once(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        stage: str,
        api_key: str,
        base_url: str,
        opts: dict[str, Any],
    ) -> LLMResult:
        started = time.perf_counter()
        timeout_s = self.app_config.llm.request_timeout_s
        response = await asyncio.wait_for(
            acompletion(
                model=model,
                messages=messages,
                api_key=api_key,
                api_base=base_url,
                timeout=timeout_s,
                temperature=self.app_config.llm.temperature,
                **opts,
            ),
            timeout=timeout_s + 10,
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        text = response.choices[0].message.content or ""
        raw_usage = getattr(response, "usage", None)
        usage = Usage(
            prompt_tokens=int(getattr(raw_usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(raw_usage, "completion_tokens", 0) or 0),
            elapsed_ms=elapsed_ms,
        )
        usage.cost_usd = estimate_cost(stage, usage, self.app_config.cost)
        return LLMResult(text=text, usage=usage)


def _safe_error(exc: Exception, limit: int = 800) -> str:
    text = str(exc).replace("\n", " ").strip()
    return text[:limit] + ("..." if len(text) > limit else "")
