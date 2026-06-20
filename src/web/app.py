from __future__ import annotations

from fastapi import FastAPI

from src.config.settings import AppConfig, SecretSettings, get_app_config, get_secret_settings, mask
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.web.report_view import router as report_router
from src.web.ui.routes import router as ui_router


def create_app(
    app_config: AppConfig | None = None,
    secret_settings: SecretSettings | None = None,
    repository: Repository | None = None,
) -> FastAPI:
    app_config = app_config or get_app_config()
    secret_settings = secret_settings or get_secret_settings()
    if repository is None:
        engine = create_db_engine(app_config.database.url)
        init_db(engine)
        repository = Repository(engine)

    app = FastAPI(title="TG-Digest", version="0.1.0")
    app.state.config = app_config
    app.state.secrets = secret_settings
    app.state.repo = repository
    app.include_router(ui_router)
    app.include_router(report_router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/status")
    async def api_status() -> dict[str, object]:
        return {
            "status": "ok",
            "llm_key": "configured" if secret_settings.llm_api_key else "missing",
            "telegram_user": "configured"
            if secret_settings.is_configured("tg_api_id", "tg_api_hash", "tg_phone")
            else "missing",
            "telegram_bot": "configured"
            if secret_settings.is_configured("tg_bot_token", "tg_target_chat_id")
            else "missing",
            "llm_base_url": mask(secret_settings.reveal("llm_base_url")),
        }

    return app
