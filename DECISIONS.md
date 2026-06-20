# Decisions

## 2026-06-20

- The local virtual environment already exists as `venv/`. The project will use that environment for all installs and commands instead of creating a duplicate `.venv/`; both names remain ignored by Git. This preserves the R1 rule that all Python work happens inside a project-local virtual environment.
- Phase A defaults delivery to `web` only. Telegram, LLM, ntfy, and email live behind configuration and credential gates so tests and local startup work with zero real secrets.
