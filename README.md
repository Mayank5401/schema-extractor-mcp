# schema-extractor-mcp

A **self-repairing web-extraction agent, exposed as an MCP server.** Give it a URL and a
Pydantic schema; an LLM agent extracts the structured data, validates it against the
schema, and when extraction comes back empty or invalid it re-inspects the page and
retries. It is **model-agnostic** — the same code runs against a local Ollama model or
hosted Claude / Gemini.

```
URL + Pydantic schema ──▶ [Playwright fetch] ──▶ [LLM extract] ──▶ [validate]
                                                      ▲                 │ fail
                                                      └──── retry ◀─────┘
```

## Quickstart

```bash
# 1. Install
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[evals,dev]"
playwright install chromium

# 2. Configure
cp .env.example .env            # defaults to Claude Haiku; set ANTHROPIC_API_KEY

# 3a. Free / local: pull a model with Ollama (https://ollama.com)
ollama pull qwen2.5-coder:7b
# Then set MODEL_BACKEND=ollama in .env

# 3b. Or use Claude: put ANTHROPIC_API_KEY in .env and set MODEL_BACKEND=claude
# PAGE_TIMEOUT_MS controls the Playwright navigation timeout (default: 30000).

# 4. Try it
python -m schema_extractor.extractor https://example.com
```

## Run as an MCP server (Claude Desktop / Cursor)

```bash
python -m schema_extractor.server
```

Add it to your MCP client with `mcp-config.example.json` (point `command` at your venv's
python). The client has three tools: `extract_structured(url, schema, backend)`,
`extract_news_with_selectors(url, backend)`, and `list_schemas()`.

The selector tool is for news listings. It caches the generated CSS selector plan locally
under `~/.cache/schema-extractor-mcp/` by default, reuses it on later calls, and asks the
model to repair and replace the cache if the plan stops matching. Set `SELECTOR_CACHE_DIR`
to choose another local cache directory. Its result includes the extracted data, selectors,
and whether a stale plan was repaired.

## Run the evals

```bash
EVAL_BACKENDS=ollama python -m evals.dataset
# Hosted evaluation is explicit because it may incur API charges:
EVAL_BACKENDS=claude python -m evals.dataset
```

The suite checks extracted company, fiscal period, revenue, and diluted EPS against
golden values from four Apple earnings releases and one NVIDIA release. By default, only
the local Ollama backend runs; set `EVAL_BACKENDS` to compare other supported backends.

## Optional tracing

Install `pip install -e ".[trace]"` and set `LOGFIRE_TOKEN` in `.env`. Tracing is off
unless the token is set. Pydantic AI call metadata is sent to Logfire, but prompt and page
content are excluded.

## Layout

| Path | What |
|---|---|
| `src/schema_extractor/models.py` | backend factory: ollama / claude / gemini |
| `src/schema_extractor/schemas.py` | Pydantic output schemas (add yours here) |
| `src/schema_extractor/extractor.py` | the agent, Playwright fetch, self-repair loop |
| `src/schema_extractor/selectors.py` | reusable CSS selector cache and repair |
| `src/schema_extractor/server.py` | the MCP server |
| `evals/dataset.py` | backend comparison with pydantic-evals |
| `examples/demo_repair.py` | deterministic offline repair demo |
| `CLAUDE.md` | project brief — Claude Code / Cursor read this automatically |

## Package release check

Build and inspect the wheel before publishing:

```bash
python -m pip wheel --no-deps --wheel-dir dist .
```

Publishing requires a configured PyPI account and an explicit release; it is not part of
the local build.

## Demo workflow (2 min)

First rehearse the deterministic, offline break-and-repair:

```bash
python examples/demo_repair.py
```

It intentionally returns blank required values once, then recovers on retry. For the
recording, run the MCP server from the configured virtual environment and call
`extract_structured` on a public earnings release. Narrate the validate → `ModelRetry` →
recover path rather than relying on a live page to break unpredictably.

## Demo video (2 min)

Show the loop end to end on a public page, then trigger a repair — e.g. a stricter schema
or a messier page where the first pass returns empty and the retry recovers. Narrate the
validate → ModelRetry → recover path. That recovery is the moment that sells it.

> Portfolio project. Target public pages only; respect each site's robots.txt and terms.
>
> The fetcher accepts only public HTTP(S) hosts and checks browser requests, including
> redirects, before allowing them. Deployments that accept untrusted URLs should also
> restrict outbound network access to defend against DNS rebinding.
