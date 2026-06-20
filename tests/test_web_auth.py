from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from src.config.settings import AppConfig, DatabaseConfig, SecretSettings
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.web.app import create_app


def test_basic_auth_is_optional_when_not_configured(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'auth-open.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    client = TestClient(create_app(app_config=config, repository=Repository(engine)))

    response = client.get("/")

    assert response.status_code == 200


def test_basic_auth_blocks_ui_when_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_AUTH_USER", "admin")
    monkeypatch.setenv("WEB_AUTH_PASS", "pass")
    secrets = SecretSettings()
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'auth-closed.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    client = TestClient(
        create_app(app_config=config, secret_settings=secrets, repository=Repository(engine))
    )

    blocked = client.get("/")
    token = base64.b64encode(b"admin:pass").decode("ascii")
    allowed = client.get("/", headers={"Authorization": f"Basic {token}"})

    assert blocked.status_code == 401
    assert allowed.status_code == 200
