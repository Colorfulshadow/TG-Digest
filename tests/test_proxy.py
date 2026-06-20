from __future__ import annotations

import os

from src.config.proxy import ProxyConfig, apply_http_proxy_env, telethon_proxy_tuple


def test_proxy_config_normalizes_socks_for_httpx():
    proxy = ProxyConfig("socks://127.0.0.1:10808")

    assert proxy.httpx_url == "socks5://127.0.0.1:10808"


def test_telethon_proxy_tuple_accepts_socks_alias():
    proxy_tuple = telethon_proxy_tuple(ProxyConfig("socks://127.0.0.1:10808"))

    assert proxy_tuple[1:] == ("127.0.0.1", 10808)


def test_apply_http_proxy_env_sets_defaults(monkeypatch):
    monkeypatch.delenv("HTTP_PROXY", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)

    apply_http_proxy_env(ProxyConfig("http://127.0.0.1:10808"))

    assert os.environ["HTTP_PROXY"] == "http://127.0.0.1:10808"
    assert os.environ["HTTPS_PROXY"] == "http://127.0.0.1:10808"
    assert os.environ["ALL_PROXY"] == "http://127.0.0.1:10808"
