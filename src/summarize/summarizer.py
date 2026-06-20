from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any, cast

from src.config.settings import AppConfig
from src.core.interfaces import LLMClient
from src.core.logging import get_logger
from src.core.models import (
    Category,
    CleanMessage,
    DailyReport,
    GroupConfig,
    GroupSummary,
    ReportItem,
    Usage,
)
from src.llm.prompts import PromptRegistry
from src.llm.usage import combine_usage

log = get_logger("summarize")


class Summarizer:
    def __init__(
        self,
        prompt_registry: PromptRegistry,
        llm_client: LLMClient,
        app_config: AppConfig,
        *,
        username: str = "",
        preferences: str = "",
    ) -> None:
        self.prompt_registry = prompt_registry
        self.llm_client = llm_client
        self.app_config = app_config
        self.username = username
        self.preferences = preferences

    async def map(
        self, groups: list[GroupConfig], messages_by_group: dict[int, list[CleanMessage]]
    ) -> list[GroupSummary]:
        semaphore = asyncio.Semaphore(self.app_config.llm.max_concurrency)

        async def summarize_group(group: GroupConfig) -> GroupSummary:
            async with semaphore:
                messages = messages_by_group.get(group.id or group.tg_chat_id, [])
                if not messages:
                    return GroupSummary(group=group, headline="No new messages", bullets=[])
                try:
                    log.info(
                        "Group summary started title={} messages={}",
                        group.title,
                        len(messages),
                    )
                    prompt = self.prompt_registry.build(
                        group,
                        messages,
                        username=self.username,
                        time_window=f"{self.app_config.schedule.time_window_hours}h",
                        preferences=self.preferences,
                    )
                    result = await self.llm_client.complete(
                        prompt, self.app_config.llm.map_model, stage="map"
                    )
                    summary = self._parse_group_summary(group, result.text, result.usage)
                    log.info(
                        "Group summary completed title={} bullets={} tokens={} cost={:.6f}",
                        group.title,
                        len(summary.bullets),
                        result.usage.total_tokens,
                        result.usage.cost_usd,
                    )
                    return summary
                except Exception as exc:
                    log.warning("Group summary failed group={} error={}", group.title, exc)
                    return GroupSummary(
                        group=group,
                        headline="Summary failed",
                        bullets=[
                            ReportItem(
                                title=f"{group.title} summary failed",
                                summary="This group could not be summarized in this run.",
                                category=group.category,
                                group_title=group.title,
                            )
                        ],
                        error=str(exc),
                    )

        return await asyncio.gather(*(summarize_group(group) for group in groups))

    async def reduce(self, summaries: list[GroupSummary]) -> DailyReport:
        if not _has_reportable_content(summaries):
            log.info("No reportable messages in this run; returning empty daily report")
            return self._empty_report(summaries)

        summaries_json = json.dumps(
            [summary.model_dump(mode="json") for summary in summaries],
            ensure_ascii=False,
        )
        try:
            log.info(
                "Daily reduce started groups={} bullets={}",
                len(summaries),
                sum(len(summary.bullets) for summary in summaries),
            )
            prompt = self.prompt_registry.reduce_prompt(
                summaries_json,
                top_n=self.app_config.report.top_n,
                preferences=self.preferences,
            )
            result = await self.llm_client.complete(
                prompt,
                self.app_config.llm.reduce_model,
                stage="reduce",
            )
            report = self._parse_daily_report(summaries, result.text, result.usage)
            log.info(
                "Daily reduce completed top_items={} sections={} tokens={} cost={:.6f}",
                len(report.top_items),
                len(report.sections),
                result.usage.total_tokens,
                result.usage.cost_usd,
            )
            return report
        except Exception as exc:
            log.warning("Reduce summary failed error={}", exc)
            return self._fallback_report(summaries)

    def _parse_group_summary(self, group: GroupConfig, text: str, usage: Usage) -> GroupSummary:
        data = _json_loads(text)
        bullets = _items_from_dicts(
            data.get("bullets", []),
            fallback_category=group.category,
            group_title=group.title,
        )
        return GroupSummary(
            group=group,
            headline=str(data.get("headline") or group.title),
            bullets=bullets,
            key_items=[str(item) for item in data.get("key_items", [])],
            links=[str(item) for item in data.get("links", [])],
            raw_text=text,
            usage=usage,
        )

    def _parse_daily_report(
        self, summaries: list[GroupSummary], text: str, usage: Usage
    ) -> DailyReport:
        data = _json_loads(text)
        top_items = _items_from_dicts(
            data.get("top_items", []),
            fallback_category=Category.GENERIC,
        )[: self.app_config.report.top_n]
        sections: dict[str, list[ReportItem]] = {}
        raw_sections = data.get("sections", {})
        if isinstance(raw_sections, dict):
            for category, items in raw_sections.items():
                section_items = _items_from_dicts(
                    items,
                    fallback_category=_safe_category(category),
                )
                if section_items:
                    sections[str(category)] = section_items
        if not sections:
            sections = _sections_from_summaries(summaries)
        if not top_items:
            top_items = _top_items_from_sections(sections, self.app_config.report.top_n)
        return DailyReport(
            title=str(data.get("title") or "TG-Digest 每日简报"),
            top_items=top_items,
            sections=sections,
            group_summaries=summaries,
            usage=combine_usage([*(summary.usage for summary in summaries), usage]),
        )

    def _fallback_report(self, summaries: list[GroupSummary]) -> DailyReport:
        sections = _sections_from_summaries(summaries)
        return DailyReport(
            title="TG-Digest 每日简报",
            top_items=_top_items_from_sections(sections, self.app_config.report.top_n),
            sections=sections,
            group_summaries=summaries,
            usage=combine_usage([summary.usage for summary in summaries]),
        )

    def _empty_report(self, summaries: list[GroupSummary]) -> DailyReport:
        return DailyReport(
            title="今日暂无新消息",
            top_items=[],
            sections={},
            group_summaries=summaries,
            usage=combine_usage([summary.usage for summary in summaries]),
        )


def _json_loads(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:].strip()
    return cast(dict[str, Any], json.loads(stripped))


def _items_from_dicts(
    value: Any,
    *,
    fallback_category: Category,
    group_title: str | None = None,
) -> list[ReportItem]:
    if not isinstance(value, list):
        return []
    items: list[ReportItem] = []
    for raw_item in value:
        if not isinstance(raw_item, dict):
            continue
        item = _item_from_dict(
            raw_item,
            fallback_category=fallback_category,
            group_title=group_title,
        )
        if item is not None:
            items.append(item)
    return items


def _item_from_dict(
    item: dict[str, Any],
    *,
    fallback_category: Category,
    group_title: str | None = None,
) -> ReportItem | None:
    title = item.get("title") or item.get("headline") or item.get("name")
    summary = item.get("summary") or item.get("content") or item.get("description")
    if not title and not summary:
        return None
    links = item.get("links") or []
    if isinstance(links, str):
        links = [links]
    return ReportItem(
        title=str(title or summary)[:80],
        summary=str(summary or ""),
        importance=int(item.get("importance") or 3),
        category=_safe_category(item.get("category"), fallback_category),
        links=[str(link) for link in links],
        mentions_me=bool(item.get("mentions_me", False)),
        group_title=str(item.get("group_title") or group_title)
        if item.get("group_title") or group_title
        else None,
    )


def _safe_category(value: Any, fallback: Category = Category.GENERIC) -> Category:
    try:
        return Category(str(value))
    except Exception:
        return fallback


def _sections_from_summaries(summaries: list[GroupSummary]) -> dict[str, list[ReportItem]]:
    grouped: dict[str, list[ReportItem]] = defaultdict(list)
    for summary in summaries:
        for item in summary.bullets:
            grouped[item.category.value].append(item)
    return dict(grouped)


def _top_items_from_sections(sections: dict[str, list[ReportItem]], top_n: int) -> list[ReportItem]:
    items = [item for section_items in sections.values() for item in section_items]
    return sorted(items, key=lambda item: item.importance)[:top_n]


def _has_reportable_content(summaries: list[GroupSummary]) -> bool:
    return any(summary.bullets for summary in summaries)
