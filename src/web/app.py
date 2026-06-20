from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.config.settings import AppConfig, SecretSettings, get_app_config, get_secret_settings, mask
from src.core.interfaces import Source
from src.core.orchestrator import Orchestrator
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.web.auth import OptionalBasicAuthMiddleware
from src.web.report_view import router as report_router
from src.web.ui.routes import router as ui_router


def create_app(
    app_config: AppConfig | None = None,
    secret_settings: SecretSettings | None = None,
    repository: Repository | None = None,
    source: Source | None = None,
    orchestrator: Orchestrator | None = None,
    scheduler_controller=None,
) -> FastAPI:
    if app_config is None:
        app_config = get_app_config()
    if secret_settings is None:
        secret_settings = get_secret_settings()
    if repository is None:
        engine = create_db_engine(app_config.database.url)
        init_db(engine)
        repository = Repository(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.scheduler_controller is not None:
            app.state.scheduler_controller.start()
            await app.state.scheduler_controller.backfill_if_missed()
        try:
            yield
        finally:
            if app.state.scheduler_controller is not None:
                app.state.scheduler_controller.stop()

    app = FastAPI(title="TG-Digest", version="0.1.0", lifespan=lifespan)
    app.state.config = app_config
    app.state.secrets = secret_settings
    app.state.repo = repository
    app.state.source = source
    app.state.orchestrator = orchestrator
    app.state.scheduler_controller = scheduler_controller
    app.add_middleware(OptionalBasicAuthMiddleware, secrets=secret_settings)
    app.mount(
        "/media",
        StaticFiles(directory=app_config.media.media_dir, check_dir=False),
        name="media",
    )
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
