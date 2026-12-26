# AGENTS.md

Project context for Codex and other agents lives in **[CLAUDE.md](CLAUDE.md)**: read it
first. It is the single source of truth, so this file only points to it.

Quick reference:

- Self-repairing web-extraction agent exposed as an MCP server (`python -m schema_extractor.server`).
- Backends: `ollama` (local, free, default), `claude`, `gemini`, chosen per call or by `MODEL_BACKEND`.
- Tests: `.venv/bin/python -m pytest -q`. Demo UI: `streamlit run src/schema_extractor/ui.py`.
- Never hardcode API keys (use `.env`), and do not call hosted models or publish packages
  without explicit approval.
