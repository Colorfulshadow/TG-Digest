# TG-Digest

TG-Digest is a self-hosted Telegram morning digest service. It reads selected Telegram chats through a user session, filters noise, summarizes with an OpenAI-compatible LLM, archives the full report on the built-in web UI, and can deliver a compact briefing through Telegram, ntfy, or email.

## Current Phase

Implementation is in progress following `AGENTS.md` and `tg-digest-软件编写计划书.md`.

## Local Development

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m src.main
```

Open <http://localhost:8080/healthz> to confirm the service is alive.

## Configuration

Copy `.env.example` to `.env` and fill only the values you want to enable. Real credentials must stay in `.env`; they are ignored by Git and are never hard-coded.

Non-secret runtime configuration lives in `config/settings.yaml`.

## Docker

```powershell
docker compose -f docker/docker-compose.yml up --build
```

The container mounts `data/session`, `data/db`, `data/reports`, and `data/logs` so runtime state survives rebuilds.
