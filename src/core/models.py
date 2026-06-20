from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Column, UniqueConstraint
from sqlalchemy.types import JSON
from sqlmodel import Field as SQLField
from sqlmodel import SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class Category(StrEnum):
    MEDICAL = "medical"
    NEWS = "news"
    MILITARY = "military"
    GROUPCHAT = "groupchat"
    GENERIC = "generic"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    PARTIAL = "partial"
    SKIPPED = "skipped"


class Group(SQLModel, table=True):
    __tablename__ = "groups"

    id: int | None = SQLField(default=None, primary_key=True)
    tg_chat_id: int = SQLField(index=True, unique=True)
    title: str
    dialog_type: str = "unknown"
    unread_count: int = 0
    enabled: bool = False
    category: str = Category.GENERIC.value
    custom_prompt: str | None = None
    max_messages: int = 200
    max_tokens: int = 8000
    created_at: datetime = SQLField(default_factory=utc_now)
    updated_at: datetime = SQLField(default_factory=utc_now)


class MessageRecord(SQLModel, table=True):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("group_id", "tg_msg_id", name="uq_messages_group_tg_msg"),)

    id: int | None = SQLField(default=None, primary_key=True)
    group_id: int = SQLField(foreign_key="groups.id", index=True)
    tg_msg_id: int = SQLField(index=True)
    sender: str | None = None
    text: str
    ts: datetime = SQLField(index=True)
    link: str | None = None
    created_at: datetime = SQLField(default_factory=utc_now)


class Cursor(SQLModel, table=True):
    __tablename__ = "cursors"

    id: int | None = SQLField(default=None, primary_key=True)
    group_id: int = SQLField(foreign_key="groups.id", index=True, unique=True)
    last_message_id: int = 0
    updated_at: datetime = SQLField(default_factory=utc_now)


class ReportRecord(SQLModel, table=True):
    __tablename__ = "reports"

    id: int | None = SQLField(default=None, primary_key=True)
    report_date: date = SQLField(index=True)
    title: str
    markdown_path: str | None = None
    html_path: str | None = None
    json_blob: dict[str, Any] = SQLField(default_factory=dict, sa_column=Column(JSON))
    search_text: str = SQLField(default="", index=True)
    created_at: datetime = SQLField(default_factory=utc_now)


class RunRecord(SQLModel, table=True):
    __tablename__ = "runs"

    id: int | None = SQLField(default=None, primary_key=True)
    started_at: datetime = SQLField(default_factory=utc_now, index=True)
    finished_at: datetime | None = None
    status: str = RunStatus.RUNNING.value
    error: str | None = None
    created_report_id: int | None = SQLField(default=None, foreign_key="reports.id")


class UsageRecord(SQLModel, table=True):
    __tablename__ = "usage"

    id: int | None = SQLField(default=None, primary_key=True)
    run_id: int | None = SQLField(default=None, foreign_key="runs.id", index=True)
    stage: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    elapsed_ms: int = 0
    created_at: datetime = SQLField(default_factory=utc_now, index=True)


class PreferenceFeedback(SQLModel, table=True):
    __tablename__ = "preference_feedback"

    id: int | None = SQLField(default=None, primary_key=True)
    run_id: int | None = SQLField(default=None, index=True)
    item_ref: str = SQLField(index=True)
    label: str = SQLField(index=True)
    title: str
    summary: str = ""
    category: str = Category.GENERIC.value
    created_at: datetime = SQLField(default_factory=utc_now, index=True)


class SettingsKV(SQLModel, table=True):
    __tablename__ = "settings_kv"

    key: str = SQLField(primary_key=True)
    value: dict[str, Any] = SQLField(default_factory=dict, sa_column=Column(JSON))
    updated_at: datetime = SQLField(default_factory=utc_now)


class GroupConfig(BaseModel):
    id: int | None = None
    tg_chat_id: int
    title: str
    dialog_type: str = "unknown"
    unread_count: int = 0
    enabled: bool = False
    category: Category = Category.GENERIC
    custom_prompt: str | None = None
    max_messages: int = 200
    max_tokens: int = 8000


class DialogInfo(BaseModel):
    tg_chat_id: int
    title: str
    dialog_type: str = "unknown"
    unread_count: int = 0


class RawMessage(BaseModel):
    group_id: int | None = None
    tg_chat_id: int
    tg_msg_id: int
    sender: str | None = None
    text: str = ""
    ts: datetime
    link: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class CleanMessage(BaseModel):
    group_id: int | None = None
    tg_chat_id: int
    tg_msg_id: int
    sender: str | None = None
    text: str
    ts: datetime
    link: str | None = None
    fingerprint: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    elapsed_ms: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMResult(BaseModel):
    text: str
    usage: Usage = Field(default_factory=Usage)


class MediaAttachment(BaseModel):
    kind: str = "image"
    path: str | None = None
    url: str | None = None
    source_link: str | None = None
    message_id: int | None = None


class ReportItem(BaseModel):
    title: str
    summary: str
    importance: int = 3
    category: Category = Category.GENERIC
    links: list[str] = Field(default_factory=list)
    media: list[MediaAttachment] = Field(default_factory=list)
    message_ids: list[int] = Field(default_factory=list)
    mentions_me: bool = False
    group_title: str | None = None


class GroupSummary(BaseModel):
    group: GroupConfig
    headline: str
    bullets: list[ReportItem] = Field(default_factory=list)
    key_items: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    raw_text: str = ""
    usage: Usage = Field(default_factory=Usage)
    error: str | None = None


class DailyReport(BaseModel):
    report_date: date = Field(default_factory=date.today)
    title: str = "TG-Digest Morning Brief"
    personal_items: list[ReportItem] = Field(default_factory=list)
    top_items: list[ReportItem] = Field(default_factory=list)
    sections: dict[str, list[ReportItem]] = Field(default_factory=dict)
    group_summaries: list[GroupSummary] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    generated_at: datetime = Field(default_factory=utc_now)
    run_id: int | None = None

    def search_text(self) -> str:
        parts = [self.title]
        parts.extend(item.title + " " + item.summary for item in self.personal_items)
        parts.extend(item.title + " " + item.summary for item in self.top_items)
        for items in self.sections.values():
            parts.extend(item.title + " " + item.summary for item in items)
        parts.extend(summary.headline for summary in self.group_summaries)
        return "\n".join(parts)


class RenderedReport(BaseModel):
    markdown: str | None = None
    html: str | None = None
    json_data: dict[str, Any] | None = None
    markdown_path: str | None = None
    html_path: str | None = None
