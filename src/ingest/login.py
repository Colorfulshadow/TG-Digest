from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from getpass import getpass
from pathlib import Path
from typing import Any

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from src.config.proxy import proxy_for, telethon_proxy_tuple
from src.config.settings import get_secret_settings, mask
from src.core.logging import get_logger

log = get_logger("ingest.login")

LOGIN_TIMEOUT_SECONDS = 90


async def _with_timeout(awaitable: Awaitable[Any], label: str) -> Any:
    try:
        return await asyncio.wait_for(awaitable, timeout=LOGIN_TIMEOUT_SECONDS)
    except TimeoutError as exc:
        raise RuntimeError(
            f"Telegram login timed out during {label}. Check TG_PROXY_URL/PROXY_URL and network connectivity."
        ) from exc


def _read_code() -> str:
    return input("Telegram code: ").strip()


def _read_password() -> str:
    import sys

    if sys.stdin.isatty():
        return getpass("Telegram 2FA password: ")
    return input("Telegram 2FA password: ")


async def login() -> None:
    secrets = get_secret_settings()
    api_id = secrets.reveal("tg_api_id")
    api_hash = secrets.reveal("tg_api_hash")
    phone = secrets.reveal("tg_phone")
    if not api_id or not api_hash or not phone:
        raise RuntimeError(
            "TG_API_ID, TG_API_HASH, and TG_PHONE must be configured in .env before login"
        )

    session_path = Path("data/session/tg_digest")
    session_path.parent.mkdir(parents=True, exist_ok=True)
    proxy = telethon_proxy_tuple(proxy_for(secrets, "tg"))
    client = TelegramClient(str(session_path), int(api_id), api_hash, proxy=proxy)
    await _with_timeout(client.connect(), "connect")
    try:
        if await _with_timeout(client.is_user_authorized(), "authorization check"):
            log.info("Telegram session already authorized for phone={}", mask(phone))
            return
        log.info("Requesting Telegram login code for phone={}", mask(phone))
        await _with_timeout(client.send_code_request(phone), "code request")
        code = _read_code()
        try:
            log.info("Submitting Telegram login code for phone={}", mask(phone))
            await _with_timeout(client.sign_in(phone=phone, code=code), "code sign-in")
        except SessionPasswordNeededError:
            log.warning("Telegram account requires 2FA password for phone={}", mask(phone))
            password = _read_password()
            await _with_timeout(client.sign_in(password=password), "2FA sign-in")
        log.info("Telegram login completed for phone={}", mask(phone))
    finally:
        await _with_timeout(client.disconnect(), "disconnect")


def main() -> None:
    asyncio.run(login())


if __name__ == "__main__":
    main()
