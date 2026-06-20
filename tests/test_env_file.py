from __future__ import annotations

import os

from src.config.env_file import update_env_file


def test_update_env_file_preserves_comments_and_writes_non_empty_values(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("# header\nTG_API_ID=old\nLLM_API_KEY=old-key\n", encoding="utf-8")
    monkeypatch.delenv("TG_API_ID", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    changed = update_env_file(
        {
            "TG_API_ID": "123",
            "LLM_API_KEY": "",
            "LLM_BASE_URL": "https://api.example.test/v1",
            "NOT_ALLOWED": "ignored",
        },
        env_path=env_path,
    )

    text = env_path.read_text(encoding="utf-8")
    assert changed == ["TG_API_ID", "LLM_BASE_URL"]
    assert "# header" in text
    assert "TG_API_ID=123" in text
    assert "LLM_API_KEY=old-key" in text
    assert "LLM_BASE_URL=https://api.example.test/v1" in text
    assert "NOT_ALLOWED" not in text
    assert os.environ["TG_API_ID"] == "123"
