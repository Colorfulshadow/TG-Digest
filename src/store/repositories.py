from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from sqlalchemy import func
from sqlmodel import Session, select

from src.core.models import (
    Category,
    Cursor,
    DailyReport,
    Group,
    GroupConfig,
    MessageRecord,
    PreferenceFeedback,
    RawMessage,
    ReportRecord,
    RunRecord,
    RunStatus,
    SettingsKV,
    Usage,
    UsageRecord,
    utc_now,
)


class Repository:
    def __init__(self, engine):
        self.engine = engine

    def enabled_groups(self) -> list[GroupConfig]:
        with Session(self.engine) as session:
            enabled_col = cast(Any, Group.enabled)
            groups = session.exec(
                select(Group).where(enabled_col.is_(True)).order_by(Group.title)
            ).all()
            return [self._to_group_config(group) for group in groups]

    def list_groups(self, include_disabled: bool = True) -> list[GroupConfig]:
        with Session(self.engine) as session:
            query = select(Group).order_by(Group.title)
            if not include_disabled:
                enabled_col = cast(Any, Group.enabled)
                query = query.where(enabled_col.is_(True))
            return [self._to_group_config(group) for group in session.exec(query).all()]

    def upsert_group(self, group_config: GroupConfig) -> GroupConfig:
        with Session(self.engine) as session:
            group = session.exec(
                select(Group).where(Group.tg_chat_id == group_config.tg_chat_id)
            ).first()
            if group is None:
                group = Group(tg_chat_id=group_config.tg_chat_id, title=group_config.title)
            group.title = group_config.title
            group.dialog_type = group_config.dialog_type
            group.unread_count = group_config.unread_count
            group.enabled = group_config.enabled
            group.category = group_config.category.value
            group.custom_prompt = group_config.custom_prompt
            group.max_messages = group_config.max_messages
            group.max_tokens = group_config.max_tokens
            group.updated_at = utc_now()
            session.add(group)
            session.commit()
            session.refresh(group)
            return self._to_group_config(group)

    def sync_dialogs(self, dialogs: list[GroupConfig]) -> list[GroupConfig]:
        return [self.upsert_group(dialog) for dialog in dialogs]

    def cursor_for(self, group_id: int | None) -> int:
        if group_id is None:
            return 0
        with Session(self.engine) as session:
            cursor = session.exec(select(Cursor).where(Cursor.group_id == group_id)).first()
            return cursor.last_message_id if cursor else 0

    def update_cursor(self, group_id: int | None, last_message_id: int) -> None:
        if group_id is None:
            return
        with Session(self.engine) as session:
            cursor = session.exec(select(Cursor).where(Cursor.group_id == group_id)).first()
            if cursor is None:
                cursor = Cursor(group_id=group_id)
            cursor.last_message_id = max(cursor.last_message_id, last_message_id)
            cursor.updated_at = utc_now()
            session.add(cursor)
            session.commit()

    def save_messages(
        self, group: GroupConfig, messages: list[RawMessage], *, advance_cursor: bool = True
    ) -> int:
        saved = 0
        if group.id is None:
            return saved
        with Session(self.engine) as session:
            for message in messages:
                exists = session.exec(
                    select(MessageRecord).where(
                        MessageRecord.group_id == group.id,
                        MessageRecord.tg_msg_id == message.tg_msg_id,
                    )
                ).first()
                if exists:
                    continue
                session.add(
                    MessageRecord(
                        group_id=group.id,
                        tg_msg_id=message.tg_msg_id,
                        sender=message.sender,
                        text=message.text,
                        ts=message.ts,
                        link=message.link,
                    )
                )
                saved += 1
            session.commit()
        if messages and advance_cursor:
            self.update_cursor(group.id, max(message.tg_msg_id for message in messages))
        return saved

    def create_run(self) -> RunRecord:
        with Session(self.engine) as session:
            run = RunRecord()
            session.add(run)
            session.commit()
            session.refresh(run)
            return run

    def finish_run(
        self,
        run_id: int | None,
        status: RunStatus,
        error: str | None = None,
        report_id: int | None = None,
    ) -> None:
        if run_id is None:
            return
        with Session(self.engine) as session:
            run = session.get(RunRecord, run_id)
            if not run:
                return
            run.status = status.value
            run.error = error
            run.created_report_id = report_id
            run.finished_at = utc_now()
            session.add(run)
            session.commit()

    def save_usage(self, run_id: int | None, stage: str, model: str, usage: Usage) -> None:
        with Session(self.engine) as session:
            session.add(
                UsageRecord(
                    run_id=run_id,
                    stage=stage,
                    model=model,
                    prompt_tokens=usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens,
                    cost_usd=usage.cost_usd,
                    elapsed_ms=usage.elapsed_ms,
                )
            )
            session.commit()

    def save_feedback(
        self,
        *,
        run_id: int | None,
        item_ref: str,
        label: str,
        title: str,
        summary: str = "",
        category: str = Category.GENERIC.value,
    ) -> PreferenceFeedback:
        with Session(self.engine) as session:
            item = session.exec(
                select(PreferenceFeedback).where(
                    PreferenceFeedback.run_id == run_id,
                    PreferenceFeedback.item_ref == item_ref,
                )
            ).first()
            if item is None:
                item = PreferenceFeedback(
                    run_id=run_id,
                    item_ref=item_ref,
                    label=label,
                    title=title[:240],
                    summary=summary[:600],
                    category=category,
                )
            item.label = label
            item.title = title[:240]
            item.summary = summary[:600]
            item.category = category
            item.created_at = utc_now()
            session.add(item)
            session.commit()
            session.refresh(item)
            return item

    def preference_prompt(self, limit: int = 30) -> str:
        with Session(self.engine) as session:
            rows = list(
                session.exec(
                    select(PreferenceFeedback)
                    .order_by(cast(Any, PreferenceFeedback.created_at).desc())
                    .limit(limit)
                ).all()
            )
        if not rows:
            return ""
        likes = [item for item in rows if item.label == "like"]
        dislikes = [item for item in rows if item.label == "dislike"]
        parts = []
        if likes:
            parts.append("用户更感兴趣的内容:")
            parts.extend(f"- [{item.category}] {item.title}" for item in likes[:10])
        if dislikes:
            parts.append("用户不太感兴趣、可降低优先级的内容:")
            parts.extend(f"- [{item.category}] {item.title}" for item in dislikes[:10])
        return "\n".join(parts)

    def save_report(
        self,
        report: DailyReport,
        markdown_path: Path | str | None = None,
        html_path: Path | str | None = None,
    ) -> ReportRecord:
        with Session(self.engine) as session:
            record = ReportRecord(
                report_date=report.report_date,
                title=report.title,
                markdown_path=str(markdown_path) if markdown_path else None,
                html_path=str(html_path) if html_path else None,
                json_blob=report.model_dump(mode="json"),
                search_text=report.search_text(),
            )
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def latest_report(self) -> ReportRecord | None:
        with Session(self.engine) as session:
            return session.exec(
                select(ReportRecord).order_by(cast(Any, ReportRecord.created_at).desc())
            ).first()

    def get_report(self, report_id: int) -> ReportRecord | None:
        with Session(self.engine) as session:
            return session.get(ReportRecord, report_id)

    def list_reports(self, query: str | None = None, limit: int = 50) -> list[ReportRecord]:
        with Session(self.engine) as session:
            created_col = cast(Any, ReportRecord.created_at)
            statement = select(ReportRecord).order_by(created_col.desc()).limit(limit)
            if query:
                like = f"%{query}%"
                statement = (
                    select(ReportRecord)
                    .where(cast(Any, ReportRecord.search_text).like(like))
                    .order_by(created_col.desc())
                    .limit(limit)
                )
            return list(session.exec(statement).all())

    def recent_runs(self, limit: int = 20) -> list[RunRecord]:
        with Session(self.engine) as session:
            return list(
                session.exec(
                    select(RunRecord).order_by(cast(Any, RunRecord.started_at).desc()).limit(limit)
                ).all()
            )

    def usage_for_run(self, run_id: int) -> list[UsageRecord]:
        with Session(self.engine) as session:
            return list(session.exec(select(UsageRecord).where(UsageRecord.run_id == run_id)).all())

    def daily_cost(self, day: date | None = None) -> float:
        day = day or date.today()
        start = datetime.combine(day, datetime.min.time(), tzinfo=UTC)
        end = start + timedelta(days=1)
        with Session(self.engine) as session:
            value = session.exec(
                select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(
                    UsageRecord.created_at >= start,
                    UsageRecord.created_at < end,
                )
            ).one()
            return float(value or 0.0)

    def get_setting(self, key: str, default: dict[str, Any] | None = None) -> dict[str, Any]:
        with Session(self.engine) as session:
            item = session.get(SettingsKV, key)
            return item.value if item else (default or {})

    def set_setting(self, key: str, value: dict[str, Any]) -> None:
        with Session(self.engine) as session:
            item = session.get(SettingsKV, key)
            if item is None:
                item = SettingsKV(key=key)
            item.value = value
            item.updated_at = utc_now()
            session.add(item)
            session.commit()

    @staticmethod
    def _to_group_config(group: Group) -> GroupConfig:
        return GroupConfig(
            id=group.id,
            tg_chat_id=group.tg_chat_id,
            title=group.title,
            dialog_type=group.dialog_type,
            unread_count=group.unread_count,
            enabled=group.enabled,
            category=Category(group.category),
            custom_prompt=group.custom_prompt,
            max_messages=group.max_messages,
            max_tokens=group.max_tokens,
        )
