from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from src.config.settings import AppConfig, CostConfig, DatabaseConfig, ScheduleConfig
from src.core.models import Category, GroupConfig, LLMResult, RawMessage, RunStatus, Usage
from src.core.orchestrator import BudgetExceededError, Orchestrator
from src.filtering.chain import FilterChain
from src.filtering.dedup import DedupFilter
from src.filtering.links import LinkFilter
from src.filtering.noise import NoiseFilter
from src.llm.prompts import PromptRegistry
from src.scheduler.jobs import should_backfill
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository
from src.summarize.summarizer import Summarizer


class FakeSource:
    async def list_dialogs(self):
        return []

    async def fetch(self, group: GroupConfig, since_id: int | None = None):
        return [
            RawMessage(
                group_id=group.id,
                tg_chat_id=group.tg_chat_id,
                tg_msg_id=(since_id or 0) + 1,
                text="Important update",
                ts=datetime.now(UTC),
            )
        ]


class FakeLLM:
    async def complete(self, messages: list[dict[str, str]], model: str, **opts) -> LLMResult:
        if opts.get("stage") == "map":
            return LLMResult(
                text=json.dumps(
                    {
                        "headline": "headline",
                        "bullets": [
                            {
                                "title": "Important",
                                "summary": "Update",
                                "importance": 1,
                                "category": "news",
                            }
                        ],
                    }
                ),
                usage=Usage(prompt_tokens=4, completion_tokens=3, cost_usd=0.01),
            )
        return LLMResult(
            text=json.dumps(
                {
                    "title": "Daily",
                    "top_items": [{"title": "Important", "summary": "Update", "category": "news"}],
                    "sections": {
                        "news": [{"title": "Important", "summary": "Update", "category": "news"}]
                    },
                }
            ),
            usage=Usage(prompt_tokens=2, completion_tokens=2, cost_usd=0.01),
        )


class FakeDeliverer:
    name = "fake"

    def __init__(self):
        self.delivered = False

    async def deliver(self, report):
        self.delivered = True


def repo_and_config(tmp_path, **overrides):
    config = AppConfig(
        database=DatabaseConfig(url=f"sqlite:///{tmp_path / 'orch.sqlite3'}"),
        **overrides,
    )
    engine = create_db_engine(config.database.url)
    init_db(engine)
    return Repository(engine), config


@pytest.mark.asyncio
async def test_orchestrator_runs_pipeline_and_records_usage(tmp_path):
    repo, config = repo_and_config(tmp_path)
    group = repo.upsert_group(
        GroupConfig(tg_chat_id=-1001, title="News", category=Category.NEWS, enabled=True)
    )
    deliverer = FakeDeliverer()
    orchestrator = Orchestrator(
        source=FakeSource(),
        filter_chain=FilterChain([NoiseFilter(), DedupFilter(), LinkFilter()]),
        summarizer=Summarizer(PromptRegistry(), FakeLLM(), config),
        deliverers=[deliverer],
        repository=repo,
        config=config,
    )

    report = await orchestrator.run()

    assert report.title == "Daily"
    assert deliverer.delivered is True
    assert repo.cursor_for(group.id) == 1
    assert repo.recent_runs()[0].status == RunStatus.SUCCESS.value
    assert repo.daily_cost() == pytest.approx(0.02)


@pytest.mark.asyncio
async def test_orchestrator_blocks_when_budget_exhausted(tmp_path):
    repo, config = repo_and_config(tmp_path, cost=CostConfig(daily_budget_usd=0.001))
    repo.save_usage(None, "map", "mock", Usage(cost_usd=0.01))
    orchestrator = Orchestrator(
        source=FakeSource(),
        filter_chain=FilterChain([]),
        summarizer=Summarizer(PromptRegistry(), FakeLLM(), config),
        deliverers=[],
        repository=repo,
        config=config,
    )

    with pytest.raises(BudgetExceededError):
        await orchestrator.run()


def test_should_backfill_detects_stale_run(tmp_path):
    repo, config = repo_and_config(
        tmp_path,
        schedule=ScheduleConfig(time_window_hours=24, missed_run_grace_hours=1),
    )
    run = repo.create_run()
    with next(iter([repo.engine.connect()])) as connection:
        connection.exec_driver_sql(
            "UPDATE runs SET started_at = ?, status = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(hours=30)).isoformat(), "success", run.id),
        )
        connection.commit()

    assert should_backfill(repo, config) is True
