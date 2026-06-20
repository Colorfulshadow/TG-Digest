from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.config.settings import AppConfig, DatabaseConfig, SecretSettings
from src.web.app import create_app


def empty_secrets() -> SecretSettings:
    return SecretSettings(
        TG_API_ID=SecretStr(""),
        TG_API_HASH=SecretStr(""),
        TG_PHONE=SecretStr(""),
        TG_BOT_TOKEN=SecretStr(""),
        TG_TARGET_CHAT_ID=SecretStr(""),
        LLM_API_KEY=SecretStr(""),
        LLM_BASE_URL=SecretStr(""),
    )


def test_healthz_works_with_empty_config(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'test.sqlite3'}"))
    client = TestClient(create_app(app_config=config, secret_settings=empty_secrets()))

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_status_does_not_require_secrets(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'test.sqlite3'}"))
    client = TestClient(create_app(app_config=config, secret_settings=empty_secrets()))

    response = client.get("/api/status")

    assert response.status_code == 200
    assert response.json()["llm_key"] == "missing"
