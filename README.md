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
cp .env.example .env            # defaults to Claude Haiku

# 3a. Free / local: pull a model with Ollama (https://ollama.com)
ollama pull qwen2.5-coder:7b

# 3b. Or use Claude: put ANTHROPIC_API_KEY in .env and set MODEL_BACKEND=claude

# 4. Try it
python -m schema_extractor.extractor https://example.com
```

## Run as an MCP server (Claude Desktop / Cursor)

```bash
python -m schema_extractor.server
```

Add it to your MCP client with `mcp-config.example.json` (point `command` at your venv's
python). The client then has two tools: `extract_structured(url, schema, backend)` and
`list_schemas()`.

## Run the eval (local vs Claude Haiku)

```bash
python -m evals.dataset
```

Runs the same cases on each backend and prints accuracy — fill in real pages in
`evals/dataset.py` first.

## Layout

| Path | What |
|---|---|
| `src/schema_extractor/models.py` | backend factory: ollama / claude / gemini |
| `src/schema_extractor/schemas.py` | Pydantic output schemas (add yours here) |
| `src/schema_extractor/extractor.py` | the agent, Playwright fetch, self-repair loop |
| `src/schema_extractor/server.py` | the MCP server |
| `evals/dataset.py` | backend comparison with pydantic-evals |
| `CLAUDE.md` | project brief — Claude Code / Cursor read this automatically |

## What to build next

1. **Harden extraction** — better HTML cleaning before the model sees it; more schemas.
2. **Real eval cases** — 4–5 public investor-relations / listing pages with golden counts.
3. **Logfire tracing** — `pip install -e ".[trace]"`, instrument the agent (tokens, latency,
   repair attempts).
4. **Publish to PyPI** — for the Zyte AI Integrations story.
5. **Stretch (Kadoa):** a selector-generating mode so a real selector break triggers a
   visible repair in the demo video.

## Demo video (2 min)

Show the loop end to end on a public page, then trigger a repair — e.g. a stricter schema
or a messier page where the first pass returns empty and the retry recovers. Narrate the
validate → ModelRetry → recover path. That recovery is the moment that sells it.

> Portfolio project. Target public pages only; respect each site's robots.txt and terms.
