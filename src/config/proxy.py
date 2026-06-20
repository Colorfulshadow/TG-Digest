from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse

from src.config.settings import SecretSettings


@dataclass(frozen=True)
class ProxyConfig:
    url: str

    @property
    def httpx_url(self) -> str:
        parsed = urlparse(self.url)
        if parsed.scheme == "socks":
            return self.url.replace("socks://", "socks5://", 1)
        return self.url


def proxy_for(secrets: SecretSettings, channel: str) -> ProxyConfig | None:
    channel_name = f"{channel}_proxy_url"
    url = secrets.reveal(channel_name) or secrets.reveal("proxy_url")
    if not url:
        return None
    return ProxyConfig(url=url)


def apply_http_proxy_env(proxy: ProxyConfig | None) -> None:
    if proxy is None:
        return
    proxy_url = proxy.httpx_url
    os.environ.setdefault("HTTP_PROXY", proxy_url)
    os.environ.setdefault("HTTPS_PROXY", proxy_url)
    os.environ.setdefault("ALL_PROXY", proxy_url)
    os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")


def telethon_proxy_tuple(proxy: ProxyConfig | None):
    if proxy is None:
        return None
    import socks

    parsed = urlparse(proxy.url)
    scheme = parsed.scheme.lower()
    if scheme in {"socks", "socks5"}:
        proxy_type = socks.SOCKS5
    elif scheme == "socks4":
        proxy_type = socks.SOCKS4
    elif scheme in {"http", "https"}:
        proxy_type = socks.HTTP
    else:
        raise ValueError(f"Unsupported proxy scheme: {scheme}")
    if not parsed.hostname or not parsed.port:
        raise ValueError("Proxy URL must include host and port")
    username = parsed.username
    password = parsed.password
    if username or password:
        return (proxy_type, parsed.hostname, parsed.port, True, username, password)
    return (proxy_type, parsed.hostname, parsed.port)
