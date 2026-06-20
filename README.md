# TG-Digest

TG-Digest is a self-hosted Telegram morning digest service. It reads selected Telegram chats through a user session, filters noise, summarizes with an OpenAI-compatible LLM, archives the full report on the built-in web UI, and can deliver a compact briefing through Telegram, ntfy, or email.

## What Is Implemented

- Telegram user-source adapter with incremental cursor support.
- SQLModel repositories for groups, messages, cursors, reports, runs, usage, and UI settings.
- Noise, deduplication, and link metadata filters.
- Prompt registry with base + category + optional group override templates.
- LiteLLM client wrapper, map/reduce summarizer, and per-run usage recording.
- Markdown, HTML, and JSON report renderers.
- Web, Telegram bot, ntfy, and email deliverers.
- FastAPI management UI with HTMX, Alpine.js, Tailwind CDN, dark mode, local demo mode, report history, costs, run status, group configuration, and LLM/budget settings.
- APScheduler daily cron job with missed-run backfill.
- Loguru console/file logging with secret redaction patterns.
- Dockerfile and Docker Compose deployment skeleton.

## Safety Model

Real credentials belong only in `.env`, which is ignored by Git. The repository includes `.env.example` with key names and empty placeholders. Runtime data, session files, logs, and virtual environments are also ignored.

Never put these values in source files, config YAML, tests, commit messages, or logs:

- `TG_API_ID`, `TG_API_HASH`, `TG_PHONE`
- Telegram login codes or session files
- `TG_BOT_TOKEN`, `TG_TARGET_CHAT_ID`
- `LLM_API_KEY`, `LLM_BASE_URL`
- `WEB_AUTH_USER`, `WEB_AUTH_PASS`
- `NTFY_*`, `SMTP_*`

## Local Development

The current workspace uses the project-local virtual environment at `venv/`.

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pytest -q
venv\Scripts\python.exe -m ruff check src tests
venv\Scripts\python.exe -m src.main
```

Open:

- <http://localhost:8080/> for the management UI
- <http://localhost:8080/healthz> for the health check
- <http://localhost:8080/reports/latest> for the latest report

Without `.env`, the UI still loads and can seed demo dialogs/reports for local validation.

## Configuration

Copy `.env.example` to `.env` and fill only the values needed for the gate you are testing.

```powershell
Copy-Item .env.example .env
```

Non-secret defaults live in `config/settings.yaml`:

- schedule cron and time window
- default models and concurrency
- filter limits
- renderers and enabled delivery channels
- daily budget and warning ratio
- web host/port

The management UI can persist runtime overrides for LLM and budget settings in the database.

## Proxy

For networks that require a local VPN/proxy, configure proxy URLs in `.env`.

```dotenv
PROXY_URL=
TG_PROXY_URL=socks://127.0.0.1:10808
LLM_PROXY_URL=http://127.0.0.1:10808
```

`TG_PROXY_URL` is used by Telethon. `LLM_PROXY_URL` is applied to LiteLLM/OpenAI-compatible HTTP calls and optional HTTP delivery clients. If a channel-specific value is empty, `PROXY_URL` is used as the fallback.

## First Telegram Login

Telegram user collection requires a one-time MTProto session.

1. Create Telegram API credentials at <https://my.telegram.org>.
2. Put `TG_API_ID`, `TG_API_HASH`, and `TG_PHONE` in `.env`.
3. Run:

```powershell
venv\Scripts\python.exe -m src.ingest.login
```

Enter the Telegram verification code when prompted. If the account has 2FA, enter the 2FA password. The session is written under `data/session/`, which is ignored by Git.

If interactive stdin is unreliable on Windows terminals, use the two-step flow:

```powershell
venv\Scripts\python.exe -m src.ingest.login --request-code
```

After Telegram sends the code:

```powershell
"123456" | venv\Scripts\python.exe -m src.ingest.login --complete
```

For accounts with 2FA, pipe the code and password on separate lines.

## LLM Setup

Use any OpenAI-compatible provider supported by LiteLLM.

Set in `.env`:

```dotenv
LLM_API_KEY=
LLM_BASE_URL=
```

Set models in the UI or `config/settings.yaml`:

```yaml
llm:
  litellm_provider: "openai"
  map_model: "provider/model"
  reduce_model: "provider/model"
```

The checked-in default model split is:

- `deepseek-ai/DeepSeek-V4-Flash` for map summaries
- `deepseek-ai/DeepSeek-V4-Pro` for final reduce reports

## Delivery

Delivery channels are configured in `config/settings.yaml`:

```yaml
deliver:
  enabled: ["web", "telegram"]
```

Credential requirements:

- `telegram`: `TG_BOT_TOKEN`, `TG_TARGET_CHAT_ID`
- `ntfy`: `NTFY_URL`
- `email`: `SMTP_HOST`, `SMTP_FROM` or `SMTP_USER`, `SMTP_TO`, optional `SMTP_PASS`

## Docker

```powershell
docker compose -f docker/docker-compose.yml up --build
```

The compose file mounts:

- `data/session` for Telethon session files
- `data/db` for SQLite
- `data/reports` for rendered reports
- `data/logs` for rotating application logs
- `config` for editable prompts and settings

The `.env` file is optional for booting the zero-secret UI, but required for real Telegram/LLM/delivery integration.

## Current Integration Gate

Phase A is designed to run without real credentials. Phase B begins with Telegram user login and real network validation. At that point the required values are `TG_API_ID`, `TG_API_HASH`, and `TG_PHONE` in `.env`.
