from __future__ import annotations

from collections.abc import Sequence

from src.config.settings import AppConfig
from src.core.interfaces import Deliverer, Source, SummarizerProtocol
from src.core.logging import get_logger
from src.core.models import CleanMessage, DailyReport, RunStatus
from src.filtering.chain import FilterChain
from src.store.repositories import Repository

log = get_logger("core.orchestrator")


class BudgetExceededError(RuntimeError):
    """Raised when the configured daily budget has already been exhausted."""


class Orchestrator:
    def __init__(
        self,
        *,
        source: Source,
        filter_chain: FilterChain,
        summarizer: SummarizerProtocol,
        deliverers: Sequence[Deliverer],
        repository: Repository,
        config: AppConfig,
    ) -> None:
        self.source = source
        self.filter_chain = filter_chain
        self.summarizer = summarizer
        self.deliverers = list(deliverers)
        self.repository = repository
        self.config = config

    async def run(self, *, use_cursors: bool = True, advance_cursors: bool = True) -> DailyReport:
        run = self.repository.create_run()
        log.info(
            "Digest run started id={} use_cursors={} advance_cursors={}",
            run.id,
            use_cursors,
            advance_cursors,
        )
        try:
            self._assert_budget_available()
            groups = self.repository.enabled_groups()
            messages_by_group: dict[int, list[CleanMessage]] = {}
            for group in groups:
                since_id = self.repository.cursor_for(group.id) if use_cursors else 0
                try:
                    raw_messages = await self.source.fetch(group, since_id=since_id)
                    self.repository.save_messages(
                        group, raw_messages, advance_cursor=advance_cursors
                    )
                    cleaned = self.filter_chain.apply(raw_messages)
                    messages_by_group[group.id or group.tg_chat_id] = cleaned[: group.max_messages]
                    log.info(
                        "Group fetched title={} raw={} clean={}",
                        group.title,
                        len(raw_messages),
                        len(cleaned),
                    )
                except Exception as exc:
                    log.warning("Group fetch failed title={} error={}", group.title, exc)
                    messages_by_group[group.id or group.tg_chat_id] = []

            summaries = await self.summarizer.map(groups, messages_by_group)
            report = await self.summarizer.reduce(summaries)
            report.run_id = run.id
            for summary in summaries:
                self.repository.save_usage(run.id, "map", self.config.llm.map_model, summary.usage)
            reduce_usage = report.usage.model_copy()
            for summary in summaries:
                reduce_usage.prompt_tokens -= summary.usage.prompt_tokens
                reduce_usage.completion_tokens -= summary.usage.completion_tokens
                reduce_usage.cost_usd -= summary.usage.cost_usd
                reduce_usage.elapsed_ms -= summary.usage.elapsed_ms
            self.repository.save_usage(run.id, "reduce", self.config.llm.reduce_model, reduce_usage)

            for deliverer in self.deliverers:
                try:
                    await deliverer.deliver(report)
                    log.info("Report delivered via {}", deliverer.name)
                except Exception as exc:
                    log.warning("Delivery failed channel={} error={}", deliverer.name, exc)
            record = self.repository.save_report(report)
            status = (
                RunStatus.PARTIAL
                if any(summary.error for summary in summaries)
                else RunStatus.SUCCESS
            )
            self.repository.finish_run(run.id, status, report_id=record.id)
            log.info("Digest run finished id={} status={}", run.id, status.value)
            return report
        except Exception as exc:
            self.repository.finish_run(run.id, RunStatus.FAILED, error=str(exc))
            log.error("Digest run failed id={} error={}", run.id, exc)
            raise

    def _assert_budget_available(self) -> None:
        budget = self.config.cost.daily_budget_usd
        if budget <= 0:
            return
        current = self.repository.daily_cost()
        if current >= budget:
            raise BudgetExceededError(
                f"Daily budget exhausted: current=${current:.4f}, budget=${budget:.4f}"
            )
        if current >= budget * self.config.cost.warn_ratio:
            log.warning("Daily budget warning current={} budget={}", current, budget)
