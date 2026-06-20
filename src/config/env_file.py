from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from src.config.settings import ROOT_DIR

ROOT_ENV_PATH = ROOT_DIR / ".env"


@dataclass(frozen=True)
class EnvField:
    key: str
    setting_name: str
    label: str
    secret: bool = True


ENV_SECTIONS: tuple[tuple[str, tuple[EnvField, ...]], ...] = (
    (
        "Telegram 用户端",
        (
            EnvField("TG_API_ID", "tg_api_id", "API ID", secret=False),
            EnvField("TG_API_HASH", "tg_api_hash", "API Hash"),
            EnvField("TG_PHONE", "tg_phone", "手机号", secret=False),
            EnvField("TG_PROXY_URL", "tg_proxy_url", "Telegram 代理", secret=False),
        ),
    ),
    (
        "Telegram Bot 推送",
        (
            EnvField("TG_BOT_TOKEN", "tg_bot_token", "Bot Token"),
            EnvField("TG_TARGET_CHAT_ID", "tg_target_chat_id", "目标 Chat ID", secret=False),
        ),
    ),
    (
        "LLM",
        (
            EnvField("LLM_API_KEY", "llm_api_key", "API Key"),
            EnvField("LLM_BASE_URL", "llm_base_url", "Base URL", secret=False),
            EnvField("LLM_PROXY_URL", "llm_proxy_url", "LLM 代理", secret=False),
        ),
    ),
    (
        "Web 鉴权",
        (
            EnvField("WEB_AUTH_USER", "web_auth_user", "用户名", secret=False),
            EnvField("WEB_AUTH_PASS", "web_auth_pass", "密码"),
        ),
    ),
    (
        "全局代理与可选交付",
        (
            EnvField("PROXY_URL", "proxy_url", "全局代理", secret=False),
            EnvField("NTFY_URL", "ntfy_url", "ntfy URL", secret=False),
            EnvField("BARK_URL", "bark_url", "Bark URL", secret=False),
            EnvField("BARK_GROUP", "bark_group", "Bark 分组", secret=False),
            EnvField("SMTP_HOST", "smtp_host", "SMTP Host", secret=False),
            EnvField("SMTP_PORT", "smtp_port", "SMTP Port", secret=False),
            EnvField("SMTP_USER", "smtp_user", "SMTP User", secret=False),
            EnvField("SMTP_PASS", "smtp_pass", "SMTP Password"),
            EnvField("SMTP_FROM", "smtp_from", "SMTP From", secret=False),
            EnvField("SMTP_TO", "smtp_to", "SMTP To", secret=False),
        ),
    ),
)

ENV_FIELDS: tuple[EnvField, ...] = tuple(
    field for _title, fields in ENV_SECTIONS for field in fields
)
ENV_KEYS = frozenset(field.key for field in ENV_FIELDS)


def update_env_file(updates: dict[str, str], env_path: Path = ROOT_ENV_PATH) -> list[str]:
    cleaned = {
        key: value.strip() for key, value in updates.items() if key in ENV_KEYS and value.strip()
    }
    if not cleaned:
        return []

    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            output.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in cleaned:
            output.append(f"{key}={cleaned[key]}")
            os.environ[key] = cleaned[key]
            seen.add(key)
        else:
            output.append(line)

    missing = [key for key in cleaned if key not in seen]
    if missing and output and output[-1].strip():
        output.append("")
    for key in missing:
        output.append(f"{key}={cleaned[key]}")
        os.environ[key] = cleaned[key]

    env_path.write_text("\n".join(output) + "\n", encoding="utf-8")
    return list(cleaned)
