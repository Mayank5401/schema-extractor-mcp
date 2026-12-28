# CLAUDE.md — project brief & context

This file is the context handoff. Claude Code / Cursor read it automatically when you
open this folder, so a fresh AI session here already knows the plan below.

## What this is

A **self-repairing web-extraction agent, exposed as an MCP server**. Give it a URL and a
Pydantic schema; an LLM agent extracts the structured data, validates it against the
schema, and when extraction comes back empty or invalid it re-inspects the page and
retries. It is **model-agnostic**: the same code runs against a local Ollama model or
hosted Claude / Gemini.


## Decisions already made

- **Model-agnostic via Pydantic AI.** `src/schema_extractor/models.py` returns a backend
  by name (`ollama` | `claude` | `gemini`), chosen by the `MODEL_BACKEND` env var.
- **Develop on Ollama (free); record the demo on Claude Haiku.** Small local models are
  weaker at code/structured output, so the final video uses Haiku for reliability. Budget
  is capped at ~₹250/month in the Anthropic console.
- **Self-repair = a Pydantic AI `output_validator` that raises `ModelRetry`** on empty/invalid
  output, fed back to the model (`retries=3`).
- **Key fields** (`KEY_FIELDS` in `schemas.py`): if every key field is empty the agent asks the
  model once more, then reports the result as "mostly empty" instead of retrying to exhaustion.
  Only figures count (earnings: revenue, diluted EPS) because small models fill text fields
  such as the period with filler on pages that hold no such data.
- **Local reasoning is off** (`OLLAMA_REASONING_EFFORT=none`, sent as `reasoning_effort`;
  Ollama's OpenAI-compatible API ignores `think`). With it on, Qwen 3 took minutes per page.
- **MCP tools default to `MODEL_BACKEND`**, never to a paid model.
- **Ollama uses native (schema-constrained) output** (`NativeOutput`, `OLLAMA_OUTPUT_MODE=native`).
  In tool mode Qwen 3 wrote prose before the JSON (30–100 s, invalid-JSON retries, wrong products).
  Native mode does not show field descriptions to the model; putting the schema in the prompt
  made answers worse, so the system prompt only adds a rule to keep currency symbols and units.
  Custom number fields reject inf/nan. `OLLAMA_OUTPUT_MODE=tool` is the slower fallback.
- **Demo UI (`ui.py`) rules:** never change a widget's `disabled=` during a run (Streamlit drops
  the value typed in that rerun); runs are locked with `inert` instead. The theme toggle writes
  Streamlit's `stActiveTheme-<path>-v2` localStorage key and reloads; inputs, result and errors
  come back from an in-memory `RunStore` keyed by `?run=<id>`. Page and model text is never
  rendered as Markdown or HTML. One press of Extract runs at most once (`run_token` /
  `run_done` in session state); an interrupted run restarts only if the inputs changed.

- **Public demo mode** (`PUBLIC_DEMO=1`, `public_demo.py`): the UI runs on the owner's key, so it
  offers only `PUBLIC_DEMO_BACKENDS` (default Gemini's free tier, `gemini-3.5-flash-lite`), reads only
  `PUBLIC_DEMO_HOSTS` (exact host match), hides the comparison, and caps runs per session and per
  day in memory. Refused runs never reach a model. Hosting files are in `deploy/huggingface/`.
- **The page browser can reach public addresses only** (`egress.py`). Playwright routes only the
  first request of a redirect chain, and Chromium does its own DNS lookups, so every connection goes
  through a local proxy that checks the destination and connects to the exact address it checked.
  This covers redirects, fetch/XHR, WebSockets and DNS rebinding; nothing is sent to a refused host.
  NAT64/6to4/IPv4-mapped addresses are judged by the IPv4 address inside; pages get no WebRTC
  (its mDNS lookups would bypass the proxy). Unresolvable subresource hosts fail on their own.
  The route guard stays for early, clearer errors. The daily demo budget lives in `public_demo`,
  not a Streamlit cache, because any client can clear Streamlit's caches.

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
- Streamlit demo UI with light/dark toggle, per-run timing breakdown (`extract_with_stats`,
  `stats.py`), readiness checks, and errors that name a cause and a next step.
- Custom schemas (`custom.py`): caller-defined fields become a Pydantic model; exposed as the
  `extract_custom` MCP tool and a table editor in the UI. Required fields must hold
  non-blank values, so empty ones trigger self-repair.
- Optional side-by-side model comparison in the UI (off by default; `compare.py`): both models
  run at once on the same page, each with its own errors, plus a field-by-field agreement
  table. The single-model flow is unchanged when the toggle is off.

## Stack

Python ≥3.11 (current Pydantic AI 2.x and Streamlit need it), Pydantic AI, Playwright, `mcp` (FastMCP), pydantic-evals, Logfire (optional),
pytest. Target **public** finance / investor-relations pages only.

## Conventions

- Type hints everywhere; keep functions small and testable.
- Never hardcode API keys — everything via `.env` (see `.env.example`).
- Keep the MCP tool surface small and well-documented (external devs are the audience).

## Status

The core MCP server, schemas, Playwright fetcher, URL guard, self-repair validator,
configurable navigation timeout, and optional Logfire instrumentation are implemented.
The evaluation suite uses five public earnings releases with golden field values. News
listing extraction also supports cached CSS selectors that self-repair when stale. The
Streamlit demo UI (`streamlit run src/schema_extractor/ui.py`) is merged.
Custom schemas, the optional model comparison and CI (GitHub Actions: offline tests on
Python 3.11–3.14, package build, `twine check`, and an MCP stdio smoke test of the wheel's
`schema-extractor-mcp` command) are implemented. Publishing to PyPI and recording the demo
remain external release/demo work; do not publish or incur hosted-model charges without
explicit approval.
