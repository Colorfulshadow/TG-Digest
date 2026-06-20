from __future__ import annotations

from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.config.settings import AppConfig, DatabaseConfig, SecretSettings
from src.core.models import Category, GroupConfig, Usage
from src.core.runtime import config_with_overrides
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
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


def client_with_repo(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'ui.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    client = TestClient(
        create_app(app_config=config, secret_settings=empty_secrets(), repository=repo)
    )
    return client, repo


def test_dashboard_loads_and_syncs_demo_dialogs(tmp_path):
    client, repo = client_with_repo(tmp_path)

    response = client.get("/")
    sync = client.post("/ui/dialogs/sync")

    assert response.status_code == 200
    assert "TG-Digest" in response.text
    assert "根据过去" in response.text
    assert sync.status_code == 200
    assert len(repo.list_groups()) == 3


def test_split_pages_load(tmp_path):
    client, _repo = client_with_repo(tmp_path)

    for path, marker in [
        ("/groups", "群组选择"),
        ("/settings", "非密钥配置"),
        ("/costs", "成本面板"),
        ("/history", "报告历史"),
    ]:
        response = client.get(path)
        assert response.status_code == 200
        assert marker in response.text


def test_sync_dialogs_falls_back_to_demo_when_source_unavailable(tmp_path):
    class MissingSource:
        async def list_dialogs(self):
            raise RuntimeError("missing credentials")

    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'ui-source.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    client = TestClient(create_app(app_config=config, repository=repo, source=MissingSource()))

    response = client.post("/ui/dialogs/sync")

    assert response.status_code == 200
    assert len(repo.list_groups()) == 3


def test_group_settings_update_from_ui(tmp_path):
    client, repo = client_with_repo(tmp_path)
    client.post("/ui/dialogs/sync")
    group = repo.list_groups()[0]

    response = client.post(
        f"/ui/groups/{group.id}",
        data={
            "enabled": "on",
            "category": "news",
            "max_messages": "50",
            "max_tokens": "4000",
            "custom_prompt": "Focus",
        },
    )
    updated = next(item for item in repo.list_groups() if item.id == group.id)

    assert response.status_code == 200
    assert updated.enabled is True
    assert updated.category.value == "news"
    assert updated.custom_prompt == "Focus"


def test_group_list_is_capped_until_search(tmp_path):
    client, repo = client_with_repo(tmp_path)
    for index in range(12):
        repo.upsert_group(
            GroupConfig(
                tg_chat_id=-1000 - index,
                title=f"Group {index}",
                dialog_type="channel",
                unread_count=index,
                category=Category.NEWS,
            )
        )

    response = client.get("/ui/groups")
    search = client.get("/ui/groups", params={"q": "Group 11"})

    assert response.status_code == 200
    assert response.text.count('hx-post="/ui/groups/') == 8
    assert "8 / 12" in response.text
    assert search.status_code == 200
    assert "Group 11" in search.text


def test_settings_update_persists_vision_model(tmp_path):
    client, repo = client_with_repo(tmp_path)

    response = client.post(
        "/ui/settings",
        data={
            "map_model": "deepseek-ai/DeepSeek-V4-Flash",
            "reduce_model": "deepseek-ai/DeepSeek-V4-Pro",
            "vision_model": "Qwen/Qwen3.6-35B-A3B",
            "max_concurrency": "4",
            "daily_budget_usd": "1.0",
            "warn_ratio": "0.8",
            "schedule_cron": "30 7 * * *",
            "time_window_hours": "24",
            "timezone": "Asia/Shanghai",
            "deliver_enabled": ["telegram"],
        },
    )

    assert response.status_code == 200
    assert repo.get_setting("media")["vision_model"] == "Qwen/Qwen3.6-35B-A3B"
    assert config_with_overrides(client.app.state.config, repo).media.vision_model == (
        "Qwen/Qwen3.6-35B-A3B"
    )


def test_run_now_creates_demo_report(tmp_path):
    client, repo = client_with_repo(tmp_path)

    response = client.post("/ui/run-now")

    assert response.status_code == 200
    assert repo.latest_report() is not None


def test_cost_panel_estimates_legacy_zero_cost_usage(tmp_path):
    client, repo = client_with_repo(tmp_path)
    run = repo.create_run()
    repo.save_usage(
        run.id,
        "reduce",
        "deepseek-ai/DeepSeek-V4-Pro",
        Usage(prompt_tokens=1000, completion_tokens=1000, cost_usd=0.0),
    )

    response = client.get("/ui/costs")

    assert response.status_code == 200
    assert "$0.0047" in response.text
    assert "按当前单价估算" in response.text


def test_credentials_panel_is_write_only(tmp_path):
    secrets = SecretSettings(
        TG_API_ID=SecretStr("123"),
        TG_API_HASH=SecretStr("hash-value"),
        TG_PHONE=SecretStr("+100"),
        LLM_API_KEY=SecretStr("secret-key"),
        LLM_BASE_URL=SecretStr("https://example.test/v1"),
    )
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'creds.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    client = TestClient(
        create_app(app_config=config, secret_settings=secrets, repository=Repository(engine))
    )

    response = client.get("/ui/credentials")

    assert response.status_code == 200
    assert "secret-key" not in response.text
    assert "hash-value" not in response.text
    assert "LLM_API_KEY" in response.text
    assert "已配置" in response.text


def test_run_now_builds_real_pipeline_when_credentials_exist(tmp_path, monkeypatch):
    class FakeOrchestrator:
        def __init__(self) -> None:
            self.source = object()
            self.ran = False
            self.run_kwargs: dict[str, bool] | None = None

        async def run(self, **kwargs) -> None:
            self.ran = True
            self.run_kwargs = kwargs

    built = FakeOrchestrator()

    def fake_build_orchestrator(config, secrets, repository):
        return built

    import src.web.ui.routes as routes

    monkeypatch.setattr(routes, "build_orchestrator", fake_build_orchestrator)
    secrets = SecretSettings(
        TG_API_ID=SecretStr("123"),
        TG_API_HASH=SecretStr("hash"),
        TG_PHONE=SecretStr("+100"),
        LLM_API_KEY=SecretStr("key"),
        LLM_BASE_URL=SecretStr("https://example.test/v1"),
    )
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'real.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    client = TestClient(create_app(app_config=config, secret_settings=secrets, repository=repo))

    response = client.post("/ui/run-now")

    assert response.status_code == 200
    assert built.ran is True
    assert built.run_kwargs == {"use_cursors": True, "advance_cursors": True}
    assert repo.latest_report() is None


def test_run_window_replays_time_window_without_advancing_cursor(tmp_path, monkeypatch):
    class FakeOrchestrator:
        def __init__(self) -> None:
            self.source = object()
            self.run_kwargs: dict[str, bool] | None = None

        async def run(self, **kwargs) -> None:
            self.run_kwargs = kwargs

    built = FakeOrchestrator()

    def fake_build_orchestrator(config, secrets, repository):
        return built

    import src.web.ui.routes as routes

    monkeypatch.setattr(routes, "build_orchestrator", fake_build_orchestrator)
    secrets = SecretSettings(
        TG_API_ID=SecretStr("123"),
        TG_API_HASH=SecretStr("hash"),
        TG_PHONE=SecretStr("+100"),
        LLM_API_KEY=SecretStr("key"),
        LLM_BASE_URL=SecretStr("https://example.test/v1"),
    )
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'window.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    client = TestClient(create_app(app_config=config, secret_settings=secrets, repository=repo))

    response = client.post("/ui/run-window")

    assert response.status_code == 200
    assert built.run_kwargs == {"use_cursors": False, "advance_cursors": False}
    assert repo.latest_report() is None
