from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import SQLModel, create_engine

from src.core.models import (
    Cursor,
    Group,
    MessageRecord,
    PreferenceFeedback,
    ReportRecord,
    RunRecord,
    SettingsKV,
    UsageRecord,
)

_MODEL_IMPORTS = (
    Cursor,
    Group,
    MessageRecord,
    PreferenceFeedback,
    ReportRecord,
    RunRecord,
    SettingsKV,
    UsageRecord,
)


def create_db_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite:///"):
        db_path = Path(database_url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return create_engine(database_url, connect_args={"check_same_thread": False})
    return create_engine(database_url)


def init_db(engine: Engine) -> None:
    SQLModel.metadata.create_all(engine)
