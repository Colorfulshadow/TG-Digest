from __future__ import annotations

from fastapi.testclient import TestClient

from src.config.settings import AppConfig, DatabaseConfig
from src.core.models import Category, GroupConfig
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.web.app import create_app


def client_with_repo(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'ui.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    client = TestClient(create_app(app_config=config, repository=repo))
    return client, repo


def test_dashboard_loads_and_syncs_demo_dialogs(tmp_path):
    client, repo = client_with_repo(tmp_path)

    response = client.get("/")
    sync = client.post("/ui/dialogs/sync")

    assert response.status_code == 200
    assert "TG-Digest" in response.text
    assert sync.status_code == 200
    assert len(repo.list_groups()) == 3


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


def test_run_now_creates_demo_report(tmp_path):
    client, repo = client_with_repo(tmp_path)

    response = client.post("/ui/run-now")

    assert response.status_code == 200
    assert repo.latest_report() is not None
