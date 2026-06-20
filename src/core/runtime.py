from __future__ import annotations

from src.config.settings import AppConfig, SecretSettings
from src.core.interfaces import Deliverer
from src.core.orchestrator import Orchestrator
from src.deliver.bark_deliverer import BarkDeliverer
from src.deliver.email_deliverer import EmailDeliverer
from src.deliver.ntfy_deliverer import NtfyDeliverer
from src.deliver.telegram_deliverer import TelegramDeliverer
from src.deliver.web_deliverer import WebDeliverer
from src.filtering.chain import FilterChain
from src.filtering.dedup import DedupFilter
from src.filtering.links import LinkFilter
from src.filtering.noise import NoiseFilter
from src.ingest.telegram_source import TelegramSource
from src.llm.client import LiteLLMClient
from src.llm.prompts import PromptRegistry
from src.store.repositories import Repository
from src.summarize.summarizer import Summarizer


def real_pipeline_ready(secrets: SecretSettings) -> bool:
    return secrets.is_configured("tg_api_id", "tg_api_hash", "tg_phone") and secrets.is_configured(
        "llm_api_key", "llm_base_url"
    )


def config_with_overrides(config: AppConfig, repository: Repository) -> AppConfig:
    llm_overrides = repository.get_setting("llm")
    cost_overrides = repository.get_setting("cost")
    media_overrides = repository.get_setting("media")
    schedule_overrides = repository.get_setting("schedule")
    deliver_overrides = repository.get_setting("deliver")
    llm = config.llm.model_copy(
        update={
            key: value
            for key, value in {
                "map_model": llm_overrides.get("map_model"),
                "reduce_model": llm_overrides.get("reduce_model"),
                "max_concurrency": llm_overrides.get("max_concurrency"),
            }.items()
            if value is not None
        }
    )
    cost = config.cost.model_copy(
        update={
            key: value
            for key, value in {
                "daily_budget_usd": cost_overrides.get("daily_budget_usd"),
                "warn_ratio": cost_overrides.get("warn_ratio"),
            }.items()
            if value is not None
        }
    )
    media = config.media.model_copy(
        update={
            key: value
            for key, value in {
                "vision_model": media_overrides.get("vision_model"),
            }.items()
            if value is not None
        }
    )
    schedule = config.schedule.model_copy(
        update={
            key: value
            for key, value in {
                "cron": schedule_overrides.get("cron"),
                "time_window_hours": schedule_overrides.get("time_window_hours"),
                "timezone": schedule_overrides.get("timezone"),
                "missed_run_grace_hours": schedule_overrides.get("missed_run_grace_hours"),
            }.items()
            if value is not None
        }
    )
    deliver = config.deliver.model_copy(
        update={
            key: value
            for key, value in {"enabled": deliver_overrides.get("enabled")}.items()
            if value is not None
        }
    )
    return config.model_copy(
        update={"llm": llm, "cost": cost, "media": media, "schedule": schedule, "deliver": deliver}
    )


def build_source(config: AppConfig, secrets: SecretSettings) -> TelegramSource:
    return TelegramSource(
        secrets,
        time_window_hours=config.schedule.time_window_hours,
        fetch_pause_s=config.limits.fetch_pause_s,
        media_dir=config.media.media_dir,
        download_images=config.media.download_images,
    )


def build_filter_chain(config: AppConfig) -> FilterChain:
    return FilterChain(
        [
            NoiseFilter(
                drop_stickers=config.filtering.drop_stickers,
                drop_short_chatter=config.filtering.drop_short_chatter,
                short_chatter_max_len=config.filtering.short_chatter_max_len,
            ),
            DedupFilter(),
            LinkFilter(expand_short_links=config.filtering.expand_short_links),
        ]
    )


def build_deliverers(config: AppConfig, secrets: SecretSettings) -> list[Deliverer]:
    deliverers: list[Deliverer] = [WebDeliverer()]
    if "telegram" in config.deliver.enabled:
        deliverers.append(
            TelegramDeliverer(
                secrets,
                preview_chars=config.deliver.telegram_preview_chars,
                web_url=f"{config.web.public_base_url}/reports/latest",
            )
        )
    if "ntfy" in config.deliver.enabled:
        deliverers.append(NtfyDeliverer(secrets))
    if "bark" in config.deliver.enabled:
        deliverers.append(BarkDeliverer(secrets))
    if "email" in config.deliver.enabled:
        deliverers.append(EmailDeliverer(secrets))
    return deliverers


def build_orchestrator(
    config: AppConfig, secrets: SecretSettings, repository: Repository
) -> Orchestrator:
    identity = repository.get_setting("telegram_identity")
    username = identity.get("username") or identity.get("first_name") or ""
    return Orchestrator(
        source=build_source(config, secrets),
        filter_chain=build_filter_chain(config),
        summarizer=Summarizer(
            PromptRegistry(),
            LiteLLMClient(config, secrets),
            config,
            username=str(username),
            preferences=repository.preference_prompt(),
        ),
        deliverers=build_deliverers(config, secrets),
        repository=repository,
        config=config,
    )
