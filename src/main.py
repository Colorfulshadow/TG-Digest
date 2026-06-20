from __future__ import annotations

import uvicorn

from src.config.settings import get_app_config, get_secret_settings
from src.core.logging import get_logger, setup_logging
from src.core.runtime import build_orchestrator, build_source, config_with_overrides
from src.scheduler.jobs import SchedulerController
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.web.app import create_app


def main() -> None:
    config = get_app_config()
    setup_logging(config)
    log = get_logger("main")
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    secrets = get_secret_settings()
    runtime_config = config_with_overrides(config, repo)
    source = build_source(runtime_config, secrets)
    orchestrator = build_orchestrator(runtime_config, secrets, repo)
    scheduler = SchedulerController(orchestrator, runtime_config, repo)
    log.info("Starting TG-Digest web service")
    uvicorn.run(
        create_app(
            config,
            secrets,
            repo,
            source=source,
            orchestrator=orchestrator,
            scheduler_controller=scheduler,
        ),
        host=config.web.host,
        port=config.web.port,
        log_config=None,
    )


if __name__ == "__main__":
    main()
