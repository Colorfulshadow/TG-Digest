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
        existing_by_chat_id = {
            group.tg_chat_id: group for group in self.repository.list_groups(include_disabled=True)
        }
        configs = []
        for dialog in dialogs:
            existing = existing_by_chat_id.get(dialog.tg_chat_id)
            configs.append(
                GroupConfig(
                    tg_chat_id=dialog.tg_chat_id,
                    title=dialog.title,
                    dialog_type=dialog.dialog_type,
                    unread_count=dialog.unread_count,
                    enabled=existing.enabled if existing else False,
                    category=existing.category if existing else Category.GENERIC,
                    custom_prompt=existing.custom_prompt if existing else None,
                    max_messages=existing.max_messages if existing else self.default_max_messages,
                    max_tokens=existing.max_tokens if existing else self.default_max_tokens,
                )
            )
        return self.repository.sync_dialogs(configs)

    def update_group(self, group: GroupConfig) -> GroupConfig:
        return self.repository.upsert_group(group)

    def list_groups(self) -> list[GroupConfig]:
        return self.repository.list_groups(include_disabled=True)
