from __future__ import annotations

import asyncio
import json
import re
from collections import defaultdict
from pathlib import Path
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
    MediaAttachment,
    ReportItem,
    Usage,
)
from src.enrichment.links import enrich_link_contexts
from src.enrichment.media import analyze_contact_sheet, build_contact_sheet, fallback_media_context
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
                    media_usage = Usage()
                    if self.app_config.media.fetch_link_context:
                        messages = await enrich_link_contexts(
                            messages,
                            max_links=self.app_config.media.max_links_per_group,
                            max_chars=self.app_config.media.link_context_chars,
                        )
                    media_context, media_usage = await self._media_context(group, messages)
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
                        media_context=media_context,
                    )
                    result = await self.llm_client.complete(
                        prompt, self.app_config.llm.map_model, stage="map"
                    )
                    usage = combine_usage([media_usage, result.usage])
                    summary = self._parse_group_summary(group, messages, result.text, usage)
                    log.info(
                        "Group summary completed title={} bullets={} tokens={} cost={:.6f}",
                        group.title,
                        len(summary.bullets),
                        usage.total_tokens,
                        usage.cost_usd,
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

    async def _media_context(
        self, group: GroupConfig, messages: list[CleanMessage]
    ) -> tuple[str, Usage]:
        fallback = fallback_media_context(messages)
        sheet_path = build_contact_sheet(
            messages,
            Path(self.app_config.media.media_dir) / "contact_sheets",
        )
        if sheet_path is None:
            return fallback, Usage()
        try:
            analysis, usage = await analyze_contact_sheet(
                llm_client=self.llm_client,
                model=self.app_config.media.vision_model,
                sheet_path=sheet_path,
                messages=messages,
            )
            log.info("Media analysis completed group={} sheet={}", group.title, sheet_path)
            context = "\n".join(
                item
                for item in [
                    f"图片合集分析:\n{analysis}",
                    fallback,
                    f"contact_sheet={sheet_path}",
                ]
                if item
            )
            return context, usage
        except Exception as exc:
            log.warning("Media analysis skipped group={} error={}", group.title, exc)
            return fallback, Usage()

    async def reduce(self, summaries: list[GroupSummary]) -> DailyReport:
        if not _has_reportable_content(summaries):
            log.info("No reportable messages in this run; returning empty daily report")
            return self._empty_report(summaries)

        summaries_json = json.dumps(_reduce_payload(summaries), ensure_ascii=False)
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
            log.exception("Reduce summary failed error={}", exc)
            return self._fallback_report(summaries)

    def _parse_group_summary(
        self, group: GroupConfig, messages: list[CleanMessage], text: str, usage: Usage
    ) -> GroupSummary:
        data = _json_loads(text)
        bullets = _items_from_dicts(
            data.get("bullets", []),
            fallback_category=group.category,
            group_title=group.title,
        )
        bullets = _attach_message_media(
            bullets,
            messages,
            media_dir=self.app_config.media.media_dir,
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
        top_items = _attach_summary_media(top_items, summaries)
        sections = {
            category: _attach_summary_media(items, summaries)
            for category, items in sections.items()
        }
        personal_items = _personal_items(top_items, sections, self.app_config.report.top_n)
        top_items = [item for item in top_items if not item.mentions_me][
            : self.app_config.report.top_n
        ]
        return DailyReport(
            title=str(data.get("title") or "TG-Digest 每日简报"),
            personal_items=personal_items,
            top_items=top_items,
            sections=sections,
            group_summaries=summaries,
            usage=combine_usage([*(summary.usage for summary in summaries), usage]),
        )

    def _fallback_report(self, summaries: list[GroupSummary]) -> DailyReport:
        sections = _sections_from_summaries(summaries)
        personal_items = _personal_items([], sections, self.app_config.report.top_n)
        return DailyReport(
            title="TG-Digest 每日简报",
            personal_items=personal_items,
            top_items=[
                item
                for item in _top_items_from_sections(sections, self.app_config.report.top_n)
                if not item.mentions_me
            ][: self.app_config.report.top_n],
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
    message_ids = _message_ids_from_value(
        item.get("message_ids") or item.get("msg_ids") or item.get("message_id")
    )
    message_ids.extend(_message_ids_from_text(f"{title or ''}\n{summary or ''}"))
    media = _media_from_value(item.get("media") or item.get("images") or [])
    return ReportItem(
        title=str(title or summary)[:80],
        summary=str(summary or ""),
        importance=int(item.get("importance") or 3),
        category=_safe_category(item.get("category"), fallback_category),
        links=[str(link) for link in links],
        media=media,
        message_ids=_unique_ints(message_ids),
        mentions_me=bool(item.get("mentions_me", False)),
        group_title=str(item.get("group_title") or group_title)
        if item.get("group_title") or group_title
        else None,
    )


def _media_from_value(value: Any) -> list[MediaAttachment]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str):
            result.append(MediaAttachment(url=item))
        elif isinstance(item, dict):
            try:
                result.append(MediaAttachment.model_validate(item))
            except Exception:
                continue
    return result


def _message_ids_from_value(value: Any) -> list[int]:
    if value is None:
        return []
    if isinstance(value, int):
        return [value]
    if isinstance(value, str):
        return _message_ids_from_text(value)
    if isinstance(value, list):
        result = []
        for item in value:
            try:
                result.append(int(item))
            except Exception:
                result.extend(_message_ids_from_text(str(item)))
        return result
    return []


def _message_ids_from_text(value: str) -> list[int]:
    return [int(item) for item in re.findall(r"(?:msg_id|message_id|id)\s*[=:]\s*(\d+)", value)]


def _unique_ints(values: list[int]) -> list[int]:
    result = []
    seen = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _attach_message_media(
    items: list[ReportItem],
    messages: list[CleanMessage],
    *,
    media_dir: str,
) -> list[ReportItem]:
    attachments_by_id: dict[int, MediaAttachment] = {}
    attachments_by_link: dict[str, MediaAttachment] = {}
    for message in messages:
        if message.meta.get("media_kind") != "image" or not message.meta.get("media_path"):
            continue
        attachment = MediaAttachment(
            kind="image",
            path=str(message.meta["media_path"]),
            url=_media_url(str(message.meta["media_path"]), media_dir),
            source_link=message.link,
            message_id=message.tg_msg_id,
        )
        attachments_by_id[message.tg_msg_id] = attachment
        if message.link:
            attachments_by_link[message.link] = attachment

    result = []
    for item in items:
        item_message_ids = list(item.message_ids)
        attachments = list(item.media)
        for link in item.links:
            link_attachment = attachments_by_link.get(link)
            if link_attachment:
                attachments.append(link_attachment)
                if link_attachment.message_id is not None:
                    item_message_ids.append(link_attachment.message_id)
        for message_id in item.message_ids:
            id_attachment = attachments_by_id.get(message_id)
            if id_attachment:
                attachments.append(id_attachment)
        result.append(
            item.model_copy(
                update={
                    "media": _unique_media(attachments),
                    "message_ids": _unique_ints(item_message_ids),
                }
            )
        )
    return result


def _attach_summary_media(
    items: list[ReportItem], summaries: list[GroupSummary]
) -> list[ReportItem]:
    media_by_link: dict[str, list[MediaAttachment]] = defaultdict(list)
    media_by_id: dict[int, list[MediaAttachment]] = defaultdict(list)
    media_by_title: dict[str, list[MediaAttachment]] = defaultdict(list)
    ids_by_title: dict[str, list[int]] = defaultdict(list)
    for summary in summaries:
        for bullet in summary.bullets:
            if not bullet.media:
                continue
            for link in bullet.links:
                media_by_link[link].extend(bullet.media)
            for message_id in bullet.message_ids:
                media_by_id[message_id].extend(bullet.media)
            key = _item_key(bullet)
            media_by_title[key].extend(bullet.media)
            ids_by_title[key].extend(bullet.message_ids)

    result = []
    for item in items:
        attachments = list(item.media)
        message_ids = list(item.message_ids)
        for link in item.links:
            attachments.extend(media_by_link.get(link, []))
        for message_id in item.message_ids:
            attachments.extend(media_by_id.get(message_id, []))
        key = _item_key(item)
        attachments.extend(media_by_title.get(key, []))
        message_ids.extend(ids_by_title.get(key, []))
        result.append(
            item.model_copy(
                update={
                    "media": _unique_media(attachments),
                    "message_ids": _unique_ints(message_ids),
                }
            )
        )
    return result


def _item_key(item: ReportItem) -> str:
    return f"{item.title}\n{item.summary}".strip().lower()


def _unique_media(items: list[MediaAttachment]) -> list[MediaAttachment]:
    result: list[MediaAttachment] = []
    seen: set[tuple[str | None, str | None, int | None]] = set()
    for item in items:
        key = (item.path, item.url, item.message_id)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _media_url(path: str, media_dir: str) -> str:
    media_path = Path(path)
    base = Path(media_dir)
    try:
        relative = media_path.resolve().relative_to(base.resolve())
    except Exception:
        relative = Path(media_path.name)
    return "/media/" + relative.as_posix()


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


def _personal_items(
    top_items: list[ReportItem], sections: dict[str, list[ReportItem]], limit: int
) -> list[ReportItem]:
    seen: set[tuple[str, str]] = set()
    result: list[ReportItem] = []
    for item in [*top_items, *(item for items in sections.values() for item in items)]:
        if not item.mentions_me:
            continue
        key = (item.title, item.summary)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= limit:
            break
    return result


def _has_reportable_content(summaries: list[GroupSummary]) -> bool:
    return any(summary.bullets for summary in summaries)


def _reduce_payload(summaries: list[GroupSummary]) -> list[dict[str, Any]]:
    payload = []
    for summary in summaries:
        payload.append(
            {
                "group": {
                    "id": summary.group.id,
                    "title": summary.group.title,
                    "category": summary.group.category.value,
                },
                "headline": summary.headline,
                "bullets": [
                    {
                        "title": item.title,
                        "summary": item.summary,
                        "importance": item.importance,
                        "category": item.category.value,
                        "links": item.links,
                        "message_ids": item.message_ids,
                        "mentions_me": item.mentions_me,
                        "group_title": item.group_title,
                    }
                    for item in summary.bullets
                ],
                "key_items": summary.key_items,
                "links": summary.links,
                "error": summary.error,
            }
        )
    return payload
