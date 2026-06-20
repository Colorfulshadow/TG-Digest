from fastapi.testclient import TestClient

from src.config.settings import AppConfig, DatabaseConfig
from src.web.app import create_app


def test_healthz_works_with_empty_config(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'test.sqlite3'}"))
    client = TestClient(create_app(app_config=config))

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_status_does_not_require_secrets(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'test.sqlite3'}"))
    client = TestClient(create_app(app_config=config))

    response = client.get("/api/status")

    assert response.status_code == 200
    assert response.json()["llm_key"] == "missing"
