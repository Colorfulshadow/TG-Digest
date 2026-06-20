from __future__ import annotations

import uvicorn

from src.config.settings import get_app_config, get_secret_settings
from src.core.interfaces import Deliverer
from src.core.logging import get_logger, setup_logging
from src.core.orchestrator import Orchestrator
from src.deliver.email_deliverer import EmailDeliverer
from src.deliver.ntfy_deliverer import NtfyDeliverer
from src.deliver.telegram_deliverer import TelegramDeliverer
from src.deliver.web_deliverer import WebDeliverer
from src.filtering.chain import FilterChain
from src.filtering.dedup import DedupFilter
from src.filtering.links import LinkFilter
from src.filtering.noise import NoiseFilter
from src.ingest.telegram_source import TelegramSource
from src.llm.client import LiteLLMClient
from src.llm.prompts import PromptRegistry
from src.scheduler.jobs import SchedulerController
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.summarize.summarizer import Summarizer
from src.web.app import create_app


def main() -> None:
    config = get_app_config()
    setup_logging(config)
    log = get_logger("main")
    engine = create_db_engine(config.database.url)
    init_db(engine)
    repo = Repository(engine)
    secrets = get_secret_settings()
    source = TelegramSource(
        secrets,
        time_window_hours=config.schedule.time_window_hours,
        fetch_pause_s=config.limits.fetch_pause_s,
    )
    filter_chain = FilterChain(
        [
            NoiseFilter(
                drop_stickers=config.filtering.drop_stickers,
                drop_short_chatter=config.filtering.drop_short_chatter,
                short_chatter_max_len=config.filtering.short_chatter_max_len,
            ),
            DedupFilter(),
            LinkFilter(expand_short_links=config.filtering.expand_short_links),
        ]
    )
    llm = LiteLLMClient(config, secrets)
    summarizer = Summarizer(PromptRegistry(), llm, config)
    deliverers: list[Deliverer] = [WebDeliverer()]
    if "telegram" in config.deliver.enabled:
        deliverers.append(
            TelegramDeliverer(
                secrets,
                preview_chars=config.deliver.telegram_preview_chars,
                web_url=f"{config.web.public_base_url}/reports/latest",
            )
        )
    if "ntfy" in config.deliver.enabled:
        deliverers.append(NtfyDeliverer(secrets))
    if "email" in config.deliver.enabled:
        deliverers.append(EmailDeliverer(secrets))
    orchestrator = Orchestrator(
        source=source,
        filter_chain=filter_chain,
        summarizer=summarizer,
        deliverers=deliverers,
        repository=repo,
        config=config,
    )
    scheduler = SchedulerController(orchestrator, config, repo)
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
