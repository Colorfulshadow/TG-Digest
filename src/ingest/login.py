from __future__ import annotations

import asyncio
from getpass import getpass
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from src.config.proxy import proxy_for, telethon_proxy_tuple
from src.config.settings import get_secret_settings, mask
from src.core.logging import get_logger

log = get_logger("ingest.login")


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
    await client.connect()
    try:
        if await client.is_user_authorized():
            log.info("Telegram session already authorized for phone={}", mask(phone))
            return
        await client.send_code_request(phone)
        code = (await asyncio.to_thread(input, "Telegram code: ")).strip()
        try:
            await client.sign_in(phone=phone, code=code)
        except SessionPasswordNeededError:
            password = await asyncio.to_thread(getpass, "Telegram 2FA password: ")
            await client.sign_in(password=password)
        log.info("Telegram login completed for phone={}", mask(phone))
    finally:
        await client.disconnect()


def main() -> None:
    asyncio.run(login())


if __name__ == "__main__":
    main()
