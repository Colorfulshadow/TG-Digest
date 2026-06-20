from __future__ import annotations

from src.core.models import Category, DialogInfo, GroupConfig
from src.store.repositories import Repository


class GroupConfigStore:
    def __init__(
        self, repository: Repository, default_max_messages: int, default_max_tokens: int
    ) -> None:
        self.repository = repository
        self.default_max_messages = default_max_messages
        self.default_max_tokens = default_max_tokens

    def sync_dialogs(self, dialogs: list[DialogInfo]) -> list[GroupConfig]:
        configs = [
            GroupConfig(
                tg_chat_id=dialog.tg_chat_id,
                title=dialog.title,
                dialog_type=dialog.dialog_type,
                unread_count=dialog.unread_count,
                enabled=False,
                category=Category.GENERIC,
                max_messages=self.default_max_messages,
                max_tokens=self.default_max_tokens,
            )
            for dialog in dialogs
        ]
        return self.repository.sync_dialogs(configs)

    def update_group(self, group: GroupConfig) -> GroupConfig:
        return self.repository.upsert_group(group)

    def list_groups(self) -> list[GroupConfig]:
        return self.repository.list_groups(include_disabled=True)
