from __future__ import annotations

from datetime import UTC, datetime

from src.config.group_config import GroupConfigStore
from src.core.models import Category, DialogInfo, GroupConfig, RawMessage
from src.store.db import create_db_engine, init_db
from src.store.repositories import Repository


def make_repo(tmp_path) -> Repository:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'repo.sqlite3'}")
    init_db(engine)
    return Repository(engine)


def test_repository_upserts_groups_and_cursors(tmp_path):
    repo = make_repo(tmp_path)
    group = repo.upsert_group(
        GroupConfig(
            tg_chat_id=-1001,
            title="News",
            category=Category.NEWS,
            enabled=True,
            max_messages=5,
            max_tokens=500,
        )
    )

    saved = repo.save_messages(
        group,
        [
            RawMessage(tg_chat_id=-1001, tg_msg_id=1, text="a", ts=datetime.now(UTC)),
            RawMessage(tg_chat_id=-1001, tg_msg_id=2, text="b", ts=datetime.now(UTC)),
        ],
    )
    duplicate = repo.save_messages(
        group,
        [RawMessage(tg_chat_id=-1001, tg_msg_id=2, text="b", ts=datetime.now(UTC))],
    )

    assert saved == 2
    assert duplicate == 0
    assert repo.cursor_for(group.id) == 2
    assert repo.enabled_groups()[0].title == "News"


def test_dialog_sync_preserves_existing_group_settings(tmp_path):
    repo = make_repo(tmp_path)
    repo.upsert_group(
        GroupConfig(
            tg_chat_id=-1001,
            title="Old title",
            dialog_type="channel",
            unread_count=1,
            category=Category.NEWS,
            enabled=True,
            custom_prompt="Keep this",
            max_messages=50,
            max_tokens=4000,
        )
    )
    store = GroupConfigStore(repo, default_max_messages=200, default_max_tokens=8000)

    synced = store.sync_dialogs(
        [
            DialogInfo(
                tg_chat_id=-1001,
                title="New title",
                dialog_type="channel",
                unread_count=9,
            )
        ]
    )[0]

    assert synced.title == "New title"
    assert synced.unread_count == 9
    assert synced.enabled is True
    assert synced.category == Category.NEWS
    assert synced.custom_prompt == "Keep this"
    assert synced.max_messages == 50
    assert synced.max_tokens == 4000


def test_save_messages_can_skip_cursor_advance(tmp_path):
    repo = make_repo(tmp_path)
    group = repo.upsert_group(
        GroupConfig(
            tg_chat_id=-1001,
            title="News",
            category=Category.NEWS,
            enabled=True,
        )
    )

    repo.save_messages(
        group,
        [RawMessage(tg_chat_id=-1001, tg_msg_id=10, text="a", ts=datetime.now(UTC))],
        advance_cursor=False,
    )

    assert repo.cursor_for(group.id) == 0


def test_repository_stores_feedback_preference_prompt(tmp_path):
    repo = make_repo(tmp_path)

    repo.save_feedback(
        run_id=1,
        item_ref="top-0",
        label="like",
        title="Medical guideline",
        summary="Useful",
        category="medical",
    )
    repo.save_feedback(
        run_id=1,
        item_ref="top-1",
        label="dislike",
        title="Off-topic chat",
        summary="Noise",
        category="groupchat",
    )

    prompt = repo.preference_prompt()

    assert "Medical guideline" in prompt
    assert "Off-topic chat" in prompt
    assert "更感兴趣" in prompt
