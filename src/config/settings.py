from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS_PATH = ROOT_DIR / "config" / "settings.yaml"


class SecretSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        populate_by_name=True,
    )

    tg_api_id: SecretStr | None = Field(default=None, alias="TG_API_ID")
    tg_api_hash: SecretStr | None = Field(default=None, alias="TG_API_HASH")
    tg_phone: SecretStr | None = Field(default=None, alias="TG_PHONE")
    tg_bot_token: SecretStr | None = Field(default=None, alias="TG_BOT_TOKEN")
    tg_target_chat_id: SecretStr | None = Field(default=None, alias="TG_TARGET_CHAT_ID")
    llm_api_key: SecretStr | None = Field(default=None, alias="LLM_API_KEY")
    llm_base_url: SecretStr | None = Field(default=None, alias="LLM_BASE_URL")
    proxy_url: SecretStr | None = Field(default=None, alias="PROXY_URL")
    tg_proxy_url: SecretStr | None = Field(default=None, alias="TG_PROXY_URL")
    llm_proxy_url: SecretStr | None = Field(default=None, alias="LLM_PROXY_URL")
    web_auth_user: SecretStr | None = Field(default=None, alias="WEB_AUTH_USER")
    web_auth_pass: SecretStr | None = Field(default=None, alias="WEB_AUTH_PASS")
    ntfy_url: SecretStr | None = Field(default=None, alias="NTFY_URL")
    bark_url: SecretStr | None = Field(default=None, alias="BARK_URL")
    bark_group: SecretStr | None = Field(default=None, alias="BARK_GROUP")
    smtp_host: SecretStr | None = Field(default=None, alias="SMTP_HOST")
    smtp_port: int | None = Field(default=None, alias="SMTP_PORT")
    smtp_user: SecretStr | None = Field(default=None, alias="SMTP_USER")
    smtp_pass: SecretStr | None = Field(default=None, alias="SMTP_PASS")
    smtp_from: SecretStr | None = Field(default=None, alias="SMTP_FROM")
    smtp_to: SecretStr | None = Field(default=None, alias="SMTP_TO")

    def is_configured(self, *names: str) -> bool:
        return all(bool(getattr(self, name, None)) for name in names)

    def reveal(self, name: str) -> str | None:
        value = getattr(self, name, None)
        if isinstance(value, SecretStr):
            return value.get_secret_value() or None
        return value


class ScheduleConfig(BaseModel):
    cron: str = "30 7 * * *"
    time_window_hours: int = 24
    timezone: str = "Asia/Shanghai"
    missed_run_grace_hours: int = 4


class WebConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8080
    public_base_url: str = "http://localhost:8080"


class DatabaseConfig(BaseModel):
    url: str = "sqlite:///data/db/tg_digest.sqlite3"


class LLMConfig(BaseModel):
    litellm_provider: str = "openai"
    map_model: str = "deepseek-ai/DeepSeek-V4-Flash"
    reduce_model: str = "deepseek-ai/DeepSeek-V4-Pro"
    max_concurrency: int = 4
    request_timeout_s: int = 120
    enable_prompt_cache: bool = True
    temperature: float = 0.2


class FilteringConfig(BaseModel):
    drop_stickers: bool = True
    drop_short_chatter: bool = True
    short_chatter_max_len: int = 6
    expand_short_links: bool = False


class MediaConfig(BaseModel):
    download_images: bool = True
    media_dir: str = "data/media"
    vision_model: str = "Qwen/Qwen3.6-35B-A3B"
    max_images_per_group: int = 12
    fetch_link_context: bool = True
    max_links_per_group: int = 8
    link_context_chars: int = 800


class ReportConfig(BaseModel):
    top_n: int = 5
    renderers: list[str] = Field(default_factory=lambda: ["html", "markdown", "json"])


class DeliverConfig(BaseModel):
    enabled: list[str] = Field(default_factory=lambda: ["web"])
    telegram_preview_chars: int = 20000


class CostConfig(BaseModel):
    daily_budget_usd: float = 1.0
    warn_ratio: float = 0.8
    map_input_per_1k: float = 0.00013
    map_output_per_1k: float = 0.00028
    reduce_input_per_1k: float = 0.0016
    reduce_output_per_1k: float = 0.003135


class LimitsConfig(BaseModel):
    default_max_messages: int = 200
    default_max_tokens: int = 8000
    fetch_pause_s: float = 1.0


class LoggingConfig(BaseModel):
    level: str = "INFO"
    file: str = "data/logs/app.log"
    retention: str = "7 days"
    rotation: str = "10 MB"


class AppConfig(BaseModel):
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    web: WebConfig = Field(default_factory=WebConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    filtering: FilteringConfig = Field(default_factory=FilteringConfig)
    media: MediaConfig = Field(default_factory=MediaConfig)
    report: ReportConfig = Field(default_factory=ReportConfig)
    deliver: DeliverConfig = Field(default_factory=DeliverConfig)
    cost: CostConfig = Field(default_factory=CostConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)


def load_yaml_config(path: Path = DEFAULT_SETTINGS_PATH) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config file must contain a mapping: {path}")
    return data


@lru_cache(maxsize=1)
def get_app_config() -> AppConfig:
    return AppConfig.model_validate(load_yaml_config())


@lru_cache(maxsize=1)
def get_secret_settings() -> SecretSettings:
    return SecretSettings()


def mask(value: str | None, visible: int = 4) -> str:
    if not value:
        return "not configured"
    if len(value) <= visible:
        return "*" * len(value)
    return f"{value[:2]}****{value[-visible:]}"
