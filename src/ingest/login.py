from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable
from getpass import getpass
from pathlib import Path
from typing import Any

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from src.config.proxy import proxy_for, telethon_proxy_tuple
from src.config.settings import SecretSettings, get_secret_settings, mask
from src.core.logging import get_logger

log = get_logger("ingest.login")

LOGIN_TIMEOUT_SECONDS = 90
SESSION_PATH = Path("data/session/tg_digest")
LOGIN_STATE_PATH = Path("data/session/tg_login_state.json")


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


def _store_login_state(phone: str, phone_code_hash: str) -> None:
    LOGIN_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_STATE_PATH.write_text(
        json.dumps({"phone": phone, "phone_code_hash": phone_code_hash}),
        encoding="utf-8",
    )


def _load_login_state() -> tuple[str, str]:
    if not LOGIN_STATE_PATH.exists():
        raise RuntimeError(
            "No pending Telegram login state found. Run `python -m src.ingest.login --request-code` first."
        )
    state = json.loads(LOGIN_STATE_PATH.read_text(encoding="utf-8"))
    phone = str(state.get("phone") or "")
    phone_code_hash = str(state.get("phone_code_hash") or "")
    if not phone or not phone_code_hash:
        raise RuntimeError("Pending Telegram login state is incomplete; request a fresh code.")
    return phone, phone_code_hash


def _has_login_state() -> bool:
    return LOGIN_STATE_PATH.exists()


def _clear_login_state() -> None:
    LOGIN_STATE_PATH.unlink(missing_ok=True)


async def _client_context(secrets: SecretSettings | None = None) -> tuple[TelegramClient, str]:
    secrets = secrets or get_secret_settings()
    api_id = secrets.reveal("tg_api_id")
    api_hash = secrets.reveal("tg_api_hash")
    phone = secrets.reveal("tg_phone")
    if not api_id or not api_hash or not phone:
        raise RuntimeError(
            "TG_API_ID, TG_API_HASH, and TG_PHONE must be configured in .env before login"
        )

    SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    proxy = telethon_proxy_tuple(proxy_for(secrets, "tg"))
    client = TelegramClient(str(SESSION_PATH), int(api_id), api_hash, proxy=proxy)
    return client, phone


async def request_code(secrets: SecretSettings | None = None) -> None:
    client, phone = await _client_context(secrets)
    await _with_timeout(client.connect(), "connect")
    try:
        if await _with_timeout(client.is_user_authorized(), "authorization check"):
            log.info("Telegram session already authorized for phone={}", mask(phone))
            return
        log.info("Requesting Telegram login code for phone={}", mask(phone))
        sent_code = await _with_timeout(client.send_code_request(phone), "code request")
        phone_code_hash = getattr(sent_code, "phone_code_hash", "")
        if not phone_code_hash:
            raise RuntimeError("Telegram did not return a phone_code_hash; request a fresh code.")
        _store_login_state(phone, phone_code_hash)
        log.info("Telegram login code requested for phone={}", mask(phone))
    finally:
        await _with_timeout(client.disconnect(), "disconnect")


async def complete_login(
    code: str | None = None,
    password: str | None = None,
    secrets: SecretSettings | None = None,
) -> None:
    client, _configured_phone = await _client_context(secrets)
    phone, phone_code_hash = _load_login_state()
    await _with_timeout(client.connect(), "connect")
    try:
        if await _with_timeout(client.is_user_authorized(), "authorization check"):
            log.info("Telegram session already authorized for phone={}", mask(phone))
            return
        code = (code if code is not None else _read_code()).strip()
        if not code:
            raise RuntimeError("Telegram verification code is required")
        try:
            log.info("Submitting Telegram login code for phone={}", mask(phone))
            await _with_timeout(
                client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash),
                "code sign-in",
            )
        except SessionPasswordNeededError:
            log.warning("Telegram account requires 2FA password for phone={}", mask(phone))
            password = (password if password is not None else _read_password()).strip()
            if not password:
                raise RuntimeError("Telegram 2FA password is required") from None
            await _with_timeout(client.sign_in(password=password), "2FA sign-in")
        _clear_login_state()
        log.info("Telegram login completed for phone={}", mask(phone))
    finally:
        await _with_timeout(client.disconnect(), "disconnect")


async def login() -> None:
    await request_code()
    if _has_login_state():
        await complete_login()


def main() -> None:
    parser = argparse.ArgumentParser(description="Authenticate Telegram user session")
    parser.add_argument(
        "--request-code",
        action="store_true",
        help="request a Telegram login code and store pending login state",
    )
    parser.add_argument(
        "--complete",
        action="store_true",
        help="complete login using a previously requested code",
    )
    args = parser.parse_args()
    if args.request_code and args.complete:
        raise SystemExit("Choose only one of --request-code or --complete.")
    if args.request_code:
        asyncio.run(request_code())
    elif args.complete:
        asyncio.run(complete_login())
    else:
        asyncio.run(login())


if __name__ == "__main__":
    main()
