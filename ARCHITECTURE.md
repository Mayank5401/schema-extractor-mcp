# Architecture

How `schema-extractor-mcp` works, end to end.

## What it does

Give it a **URL** and a **Pydantic schema** (the shape you want the data in). It loads the
page, asks an LLM to extract that data, validates the result against the schema, and if the
result is broken it makes the LLM try again — then returns clean, typed data through an
**MCP** tool interface that Claude Desktop, Cursor, or any MCP client can call.

## Runtime flow

```
MCP client (Claude Desktop / Cursor)
      │  calls tool: extract_structured(url, schema="news", backend="claude")
      ▼
server.py ──▶ extractor.extract(url, schema, backend)
      │
      ├─ get_model(backend)      pick the LLM (Ollama / Claude / Gemini)
      ├─ fetch_page(url)         validate URL, render page, return text + HTML
      ├─ Agent.run(prompt)       LLM returns data shaped like the schema
      ├─ Pydantic validates      output must match the schema exactly
      ├─ output_validator        empty/broken? raise ModelRetry -> LLM retries (<= 3x)
      ▼
  validated object -> .model_dump() -> dict back to the client
```

## Components

### `schemas.py` — the contract
Pydantic models define exactly what the output must look like (e.g. `NewsList` = a list of
`NewsItem{title, url, date}`). The LLM cannot return free text — its answer must match this
shape or it is rejected. To extract something new, add a model here and register it in
`SCHEMAS`.

### `models.py` — the model layer (model-agnostic)
`get_model(backend)` returns an LLM object for `"ollama"`, `"claude"`, or `"gemini"`, all
behind the same interface. Nothing else in the code knows which model is in use — that is
what lets you develop free on a local model and demo on Claude by changing one env var
(`MODEL_BACKEND`).

### `extractor.py` — the brain
- **`fetch_page(url)`** launches headless Chromium via Playwright and returns visible text
  plus cleaned HTML. It accepts only HTTP(S), rejects non-public IP addresses, resolves
  hostnames, and checks every browser request—including redirects and subresources—before
  allowing it. Set `PAGE_TIMEOUT_MS` to configure the navigation timeout. Network egress
  restrictions are still recommended because DNS can change between validation and use.
- **`extract(url, schema, backend)`** builds a Pydantic AI `Agent(model, output_type=…,
  retries=3)`. `agent.run()` forces the model's answer into the schema type — this is
  **structured output**: you get a typed object back, not a string to parse.
- **Self-repair loop** — the headline feature. After the model answers, the
  `@agent.output_validator` runs `_looks_empty()`. If the extraction is empty or broken, it
  raises **`ModelRetry(...)`**, which Pydantic AI feeds back to the model as a correction so
  it tries again, up to `retries=3`. The system heals itself when a page changes instead of
  silently returning garbage.

### `server.py` — the MCP wrapper
**MCP (Model Context Protocol)** is the standard way to expose a tool to an LLM app.
`FastMCP` exposes `extract_structured`, `extract_news_with_selectors`, and `list_schemas`.
Known input, fetch, selector-cache, and timeout errors are returned as tool errors rather
than successful-looking data.

### `selectors.py` — reusable news selectors
For news listings, the model can produce a CSS plan for repeated item, title, link, and
date elements. The plan is cached in a local file whose name is a hash of the URL. Later
calls reuse it without another model request. If it stops matching, a validator raises
`ModelRetry`, the plan is regenerated, and the cache is atomically replaced. This selector
mode currently supports the `news` schema only.

### `evals/dataset.py` — the proof
Runs five verified earnings-release cases (four Apple quarters and one NVIDIA quarter).
The evaluator scores the fraction of golden company, period, revenue, and EPS values found
in the output. It runs only Ollama by default; hosted backends must be selected explicitly
through `EVAL_BACKENDS`.

### Optional Logfire tracing
Setting `LOGFIRE_TOKEN` enables Pydantic AI tracing. The integration excludes prompt and
page content, and is not configured when the token is absent.

### Glue
`__init__.py` loads `.env`; `pyproject.toml` declares dependencies; `CLAUDE.md` carries
project context into your editor's AI assistant. The MCP SDK dependency is limited to
version 1 because the server uses its `FastMCP` API.

## Key concepts (name these in an interview)

1. **Structured output** — a Pydantic schema as a hard contract on the LLM's response.
2. **Self-repair / validate-then-retry** — a validator raises `ModelRetry`, feeding the
   error back to the model.
3. **Model-agnostic design** — one interface, swappable backends.
4. **MCP** — a standard tool protocol so any LLM app can call the extractor.

## Extension points

- **New data type to extract** → add a Pydantic model in `schemas.py` and register it.
- **New model backend** → add a branch in `models.py`.
- **Stronger repair** → extend `_looks_empty()` or add field-level validators that raise
  `ModelRetry` with specific feedback.
- **More selector modes** → extend the existing CSS plan beyond news listings.

## Demo note

Run `python examples/demo_repair.py` to rehearse a deterministic, offline break-and-repair.
The script returns blank required values on the first attempt and valid values on retry.
For the recording, show the validate → `ModelRetry` → recover path with a public page, but
do not depend on a live page failing unpredictably.
