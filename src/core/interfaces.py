from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from src.core.models import (
    CleanMessage,
    DailyReport,
    DialogInfo,
    GroupConfig,
    GroupSummary,
    LLMResult,
    RawMessage,
)


class Source(Protocol):
    async def list_dialogs(self) -> list[DialogInfo]: ...

    async def fetch(self, group: GroupConfig, since_id: int | None = None) -> list[RawMessage]: ...


class Filter(Protocol):
    def apply(self, messages: Sequence[RawMessage | CleanMessage]) -> list[CleanMessage]: ...


class LLMClient(Protocol):
    async def complete(self, messages: list[dict[str, Any]], model: str, **opts) -> LLMResult: ...


class SummarizerProtocol(Protocol):
    async def map(
        self, groups: list[GroupConfig], messages_by_group: dict[int, list[CleanMessage]]
    ) -> list[GroupSummary]: ...

    async def reduce(self, summaries: list[GroupSummary]) -> DailyReport: ...


class ReportRenderer(Protocol):
    name: str

    def render(self, report: DailyReport) -> str: ...


class Deliverer(Protocol):
    name: str

    async def deliver(self, report: DailyReport) -> None: ...
