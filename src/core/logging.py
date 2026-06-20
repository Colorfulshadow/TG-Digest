from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from loguru import logger

from src.config.settings import AppConfig

SENSITIVE_PATTERNS = [
    re.compile(r"(TG_API_HASH|TG_BOT_TOKEN|LLM_API_KEY|WEB_AUTH_PASS|SMTP_PASS)=([^\\s]+)"),
    re.compile(r"(sk-[A-Za-z0-9_\\-]{12,})"),
    re.compile(r"([0-9]{8,}:[A-Za-z0-9_\\-]{20,})"),
]


def redact_text(value: str) -> str:
    redacted = value
    for pattern in SENSITIVE_PATTERNS:
        redacted = pattern.sub(
            lambda match: f"{match.group(1)}=***" if match.lastindex == 2 else "***", redacted
        )
    return redacted


def _patch_record(record: dict[str, Any]) -> None:
    record["message"] = redact_text(record["message"])


def setup_logging(config: AppConfig) -> None:
    logger.remove()
    logger.configure(patcher=_patch_record)
    logger.add(
        sys.stderr,
        level=config.logging.level,
        colorize=True,
        format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level:<8}</level> | <cyan>{extra[module]}</cyan> | <level>{message}</level>",
    )

    log_path = Path(config.logging.file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger.add(
        log_path,
        level=config.logging.level,
        rotation=config.logging.rotation,
        retention=config.logging.retention,
        enqueue=True,
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {extra[module]} | {message}",
    )


def get_logger(module: str):
    return logger.bind(module=module)
