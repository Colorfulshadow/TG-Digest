# Decisions

## 2026-06-20

- The local virtual environment already exists as `venv/`. The project will use that environment for all installs and commands instead of creating a duplicate `.venv/`; both names remain ignored by Git. This preserves the R1 rule that all Python work happens inside a project-local virtual environment.
- Phase A defaults delivery to `web` only. Telegram, LLM, ntfy, and email live behind configuration and credential gates so tests and local startup work with zero real secrets.
- The management UI seeds local demo dialogs and a demo report when no Telegram source or orchestrator is attached. In the production composition root, the same routes use the real `TelegramSource` and `Orchestrator`.
- Docker Compose marks `.env` as optional so the zero-secret GUI can still boot during Phase A. Real integration gates still require `.env` values and never hard-code them.
- The UI should not expose a full plaintext `.env` editor. A future credential panel may offer write-only secret updates with empty inputs, masked configured/missing status, and no value echoing.
- Telegram login can be moved into the UI later, but verification codes and 2FA passwords must be one-time form inputs only. They should never be persisted in the database, config YAML, logs, or rendered HTML.
- `Run now` should use the real orchestrator whenever Telegram user credentials and LLM credentials are configured, even when the app was started through the FastAPI factory for local preview. Demo reports are only a zero-secret fallback.
- Media understanding is best-effort enrichment, not a hard dependency. Image messages are retained,
  downloaded into ignored runtime storage, combined into a labeled contact sheet, and sent to the
  configured vision model when possible; if vision input fails, summarization continues with text,
  media metadata, and source links. Videos stay as Telegram source links rather than being downloaded
  or transcoded.
- Image contact-sheet analysis uses a dedicated `media.vision_model`, defaulting to
  `Qwen/Qwen3.6-35B-A3B`, so text map/reduce models can remain optimized for cost and summarization.
- Telegram bot delivery uses Bot API HTML formatting and block-based chunking. The bot message is a
  readable preview, while the web report remains the complete archive.
- Image-derived report items carry structured media attachments. Web/HTML/Markdown reports render
  those images inline, and Telegram bot delivery sends matched local images as photo messages while
  retaining source links for provenance.
