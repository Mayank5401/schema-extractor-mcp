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

1. MCP server exposing structured extraction — implemented.
2. Playwright fetch + schema validation + URL checks — implemented.
3. Self-repair loop with `ModelRetry` — implemented and covered by an offline test/demo.
4. README and demo workflow — documented; recording remains external.

## Add-ons

- `pydantic-evals` suite over five public earnings releases with golden field values.
- Optional Logfire tracing; prompt/page content is excluded.
- Reusable CSS selector plan with local caching and repair for news listings.
- PyPI package build and MCP config example are ready; publishing still needs an explicit
  release and account configuration.

## Stack

Python ≥3.10, Pydantic AI, Playwright, `mcp` (FastMCP), pydantic-evals, Logfire (optional),
pytest. Target **public** finance / investor-relations pages only.

## Conventions

- Type hints everywhere; keep functions small and testable.
- Never hardcode API keys — everything via `.env` (see `.env.example`).
- Keep the MCP tool surface small and well-documented (external devs are the audience).

## Status

The core MCP server, schemas, Playwright fetcher, URL guard, self-repair validator,
configurable navigation timeout, and optional Logfire instrumentation are implemented.
The evaluation suite uses five public earnings releases with golden field values. News
listing extraction also supports cached CSS selectors that self-repair when stale.
Publishing to PyPI and recording the demo remain external release/demo work; do not publish
or incur hosted-model charges without explicit approval.
