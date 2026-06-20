from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from src.config.settings import AppConfig
from src.core.logging import get_logger
from src.core.orchestrator import Orchestrator
from src.store.repositories import Repository

log = get_logger("scheduler")


class SchedulerController:
    def __init__(
        self, orchestrator: Orchestrator, config: AppConfig, repository: Repository
    ) -> None:
        self.orchestrator = orchestrator
        self.config = config
        self.repository = repository
        self.scheduler = AsyncIOScheduler(timezone=ZoneInfo(config.schedule.timezone))

    def start(self) -> None:
        if self.scheduler.running:
            return
        trigger = CronTrigger.from_crontab(
            self.config.schedule.cron,
            timezone=ZoneInfo(self.config.schedule.timezone),
        )
        self.scheduler.add_job(
            self.orchestrator.run,
            trigger=trigger,
            id="daily-digest",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        self.scheduler.start()
        log.info("Scheduler started cron={}", self.config.schedule.cron)

    def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            log.info("Scheduler stopped")

    def replace(self, orchestrator: Orchestrator, config: AppConfig) -> None:
        was_running = self.scheduler.running
        if was_running:
            self.scheduler.shutdown(wait=False)
        self.orchestrator = orchestrator
        self.config = config
        self.scheduler = AsyncIOScheduler(timezone=ZoneInfo(config.schedule.timezone))
        if was_running:
            self.start()
        log.info("Scheduler config updated cron={}", config.schedule.cron)

    async def backfill_if_missed(self) -> None:
        if not should_backfill(self.repository, self.config):
            return
        log.warning("Detected missed digest run; starting backfill")
        await self.orchestrator.run()


def should_backfill(repository: Repository, config: AppConfig, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    grace = timedelta(hours=config.schedule.missed_run_grace_hours)
    runs = repository.recent_runs(limit=1)
    if not runs:
        return False
    latest = runs[0]
    if latest.status in {"running"}:
        return False
    if latest.started_at.tzinfo is None:
        latest_started = latest.started_at.replace(tzinfo=UTC)
    else:
        latest_started = latest.started_at.astimezone(UTC)
    return now - latest_started > timedelta(hours=config.schedule.time_window_hours) + grace
