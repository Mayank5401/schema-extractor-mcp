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
ollama pull qwen3:8b
# Then set MODEL_BACKEND=ollama in .env

# 3b. Or use Claude: put ANTHROPIC_API_KEY in .env and set MODEL_BACKEND=claude
# PAGE_TIMEOUT_MS controls the Playwright navigation timeout (default: 30000).

# 4. Try it
python -m schema_extractor.extractor https://example.com
```

## Try the local demo UI

Install the optional UI dependency and start Streamlit from the project root:

```bash
pip install -e ".[demo]"
streamlit run src/schema_extractor/ui.py --server.address 127.0.0.1
```

Make sure the Ollama app is running first. If it is not, start `ollama serve` in a
separate terminal.

Open the local address Streamlit prints (usually `http://127.0.0.1:8501`). The page walks
through three steps:

1. **Choose a page.** A public Apple earnings release is filled in. The sample buttons
   below the URL box load other verified earnings releases and select the `earnings` schema.
2. **Choose what to extract.** Pick a schema (the fields it returns are listed under the
   selector) and a model. Ollama is selected by default; the local model defaults to
   `qwen3:8b` and can be changed with `OLLAMA_MODEL` in `.env`. Choosing Claude or Gemini
   shows a charges warning. Nothing is sent to any model until you press
   **Extract structured data**, and pressing Enter in the URL box does not start a run.
3. **Result.** Only data that passed Pydantic validation is shown, as headline values, a
   field table and raw JSON, with a **Download JSON** button. The last result stays on screen
   if you change the settings, and is marked as a previous result until you run again.
   A one-line summary and a **Timing breakdown** table show where the time went: setup,
   each page-fetch step, every model call with its tokens, and why any retry happened. The
   table opens on its own when self-repair needed a retry.

The theme lives in `.streamlit/config.toml`, so start Streamlit from the project root. It
follows your system's light or dark setting, and it hides Streamlit's developer menu for
clean recordings; set `toolbarMode = "developer"` there while debugging.

## Run as an MCP server (Claude Desktop / Cursor)

```bash
python -m schema_extractor.server
```

Add it to your MCP client with `mcp-config.example.json` (point `command` at your venv's
python). The client has three tools: `extract_structured(url, schema, backend)`,
`extract_news_with_selectors(url, backend)`, and `list_schemas()`. If a call omits
`backend`, the server uses `MODEL_BACKEND` (default `ollama`), so hosted models are only
called, and charged, when you choose them.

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
