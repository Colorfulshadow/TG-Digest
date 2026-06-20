from __future__ import annotations

import uvicorn

from src.config.settings import get_app_config
from src.core.logging import get_logger, setup_logging
from src.web.app import create_app


def main() -> None:
    config = get_app_config()
    setup_logging(config)
    log = get_logger("main")
    log.info("Starting TG-Digest web service")
    uvicorn.run(create_app(config), host=config.web.host, port=config.web.port, log_config=None)


if __name__ == "__main__":
    main()
