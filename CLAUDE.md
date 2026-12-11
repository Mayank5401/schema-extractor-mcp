# CLAUDE.md — project brief & context

This file is the context handoff. Claude Code / Cursor read it automatically when you
open this folder, so a fresh AI session here already knows the plan below.

## What this is

A **self-repairing web-extraction agent, exposed as an MCP server**. Give it a URL and a
Pydantic schema; an LLM agent extracts the structured data, validates it against the
schema, and when extraction comes back empty or invalid it re-inspects the page and
retries. It is **model-agnostic**: the same code runs against a local Ollama model or
hosted Claude / Gemini.

## Why it's built this way (it's a job-application demo)

This is a portfolio project meant to target three specific roles at once. Keep these in
mind when making tradeoffs:

- **Kadoa** (web-scraping agents for hedge funds) → the **self-repair loop** + Pydantic
  validation + Playwright is the headline. The demo must *show a break and an auto-recovery.*
- **Zyte – Software Engineer, AI Integrations** → they want a **Python package published to
  PyPI**, an **MCP / tool-calling interface**, LangChain, and integrations usable from
  **Claude Code / Cursor**. Keep the MCP server clean and the packaging real.
- **Pydantic** → built on **Pydantic** schemas, ships a **pydantic-evals** suite, traces in
  **Logfire**. Shows the agent-infra + evals mindset.

So the differentiators to preserve: structured outputs, retries/self-repair, evals,
tracing, and graceful failure — the production concerns, not just a working happy path.

## Decisions already made

- **Model-agnostic via Pydantic AI.** `src/schema_extractor/models.py` returns a backend
  by name (`ollama` | `claude` | `gemini`), chosen by the `MODEL_BACKEND` env var.
- **Develop on Ollama (free); record the demo on Claude Haiku.** Small local models are
  weaker at code/structured output, so the final video uses Haiku for reliability. Budget
  is capped at ~₹250/month in the Anthropic console.
- **Self-repair = a Pydantic AI `output_validator` that raises `ModelRetry`** on empty/invalid
  output, fed back to the model (`retries=3`).

## MVP scope (build this first)

1. MCP server exposing `extract_structured(url, schema, backend)` — `server.py` (done, stub).
2. Extraction agent + Playwright fetch + schema validation — `extractor.py` (done, stub).
3. Self-repair loop — `extractor.py` output validator (done, stub).
4. README + a 2-minute Loom showing a break-and-repair.

## Add-ons (after MVP — each unlocks a role)

- `pydantic-evals` suite over ~5 real public pages with golden outputs → Pydantic.
- Logfire tracing (tokens, latency, repair attempts) → Pydantic.
- Publish to PyPI + MCP config snippet for Claude/Cursor → Zyte.
- **Stretch for Kadoa:** a mode where the agent generates reusable CSS/XPath selectors
  (not just LLM extraction) so a real selector break can trigger visible repair.

## Stack

Python ≥3.10, Pydantic AI, Playwright, `mcp` (FastMCP), pydantic-evals, Logfire (optional),
pytest. Target **public** finance / investor-relations pages only.

## Conventions

- Type hints everywhere; keep functions small and testable.
- Never hardcode API keys — everything via `.env` (see `.env.example`).
- Keep the MCP tool surface small and well-documented (external devs are the audience).

## Status

Scaffold only. The agent loop, schemas and server are stubs that run but need hardening:
better HTML cleaning, more schemas, real eval cases, and the selector-mode stretch.
