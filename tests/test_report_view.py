from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from src.config.settings import AppConfig, DatabaseConfig
from src.core.models import Category, DailyReport, ReportItem
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.web.app import create_app


def test_latest_report_route_renders_saved_json(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'web.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    item = ReportItem(title="Saved", summary="Stored report", category=Category.NEWS)
    repo.save_report(
        DailyReport(
            report_date=date(2026, 6, 20),
            title="Saved Daily",
            top_items=[item],
            sections={"news": [item]},
        )
    )
    client = TestClient(create_app(app_config=config, repository=repo))

    response = client.get("/reports/latest")

    assert response.status_code == 200
    assert "Saved Daily" in response.text


def test_report_feedback_endpoint_updates_preference_memory(tmp_path):
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'feedback.sqlite3'}"))
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    client = TestClient(create_app(app_config=config, repository=repo))

    response = client.post(
        "/reports/feedback",
        data={
            "run_id": "1",
            "item_ref": "top-0",
            "label": "like",
            "title": "Useful item",
            "summary": "Good",
            "category": "news",
        },
    )

    assert response.status_code == 200
    assert "Useful item" in repo.preference_prompt()


def test_media_route_serves_report_images(tmp_path):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    (media_dir / "photo.jpg").write_bytes(b"image-bytes")
    config = AppConfig(database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'media-route.sqlite3'}"))
    config = config.model_copy(
        update={"media": config.media.model_copy(update={"media_dir": str(media_dir)})}
    )
    client = TestClient(create_app(app_config=config))

    response = client.get("/media/photo.jpg")

    assert response.status_code == 200
    assert response.content == b"image-bytes"
