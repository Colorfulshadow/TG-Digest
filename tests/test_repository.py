from __future__ import annotations

from datetime import UTC, datetime

from src.core.models import Category, GroupConfig, RawMessage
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
