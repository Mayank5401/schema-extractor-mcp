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

![Demo: an Apple earnings release extracted and validated on a local model; self-repair on Hacker News, where the first answer is rejected and retried; custom fields on a book page; dark mode](https://raw.githubusercontent.com/Mayank5401/schema-extractor-mcp/main/docs/screenshots/demo.gif)

## Quickstart

Requires Python 3.11 or newer.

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

![Schema Extractor demo UI: a news extraction from blog.python.org with Claude Haiku, showing the validated result, where the time went, and the timing breakdown](https://raw.githubusercontent.com/Mayank5401/schema-extractor-mcp/main/docs/screenshots/demo-ui.png)

Install the optional UI dependency and start Streamlit from the project root:

```bash
pip install -e ".[demo]"
streamlit run src/schema_extractor/ui.py --server.address 127.0.0.1
```

Make sure the Ollama app is running first. If it is not, start `ollama serve` in a
separate terminal.

Open the local address Streamlit prints (usually `http://127.0.0.1:8501`).

- **Try it** (left card). A public Apple earnings release is filled in, so the first run
  needs no setup. Paste any public http(s) page or pick a sample, choose what to extract
  (the fields it returns are listed below the selector) and a model. A status line shows
  whether Ollama is running and the model is installed, or whether a hosted model's API key
  is set. Ollama is the default; choosing Claude or Gemini shows a charges warning. Nothing
  is sent to any model until you press **Extract structured data**, and pressing Enter in
  the address box does not start a run. Choose **Custom fields** to define your own schema
  in a table: a name, a type (text, number, integer, boolean, list of text), whether it is
  required, and an optional hint for the model. **Start from** loads an Article or a Product
  example. Required fields that come back empty make the agent retry.
- **Compare with a second model** (optional, off by default). Turn it on to pick a second
  model; Extract then runs both at the same time on the same page. The Result card shows
  each model's outcome, time and tokens side by side, a field-by-field table of where they
  agree, and each model's JSON. If one model fails, the other's answer is still shown.
  Leave it off to use a single model.
- **Result** (right card). Before a run it previews the four stages (load, extract,
  validate, repair) and the schema's fields. During a run a clock ticks and the inputs are
  locked, so a stray click cannot cancel it. Afterwards it shows only data that passed
  Pydantic validation: a badge for a first-try pass or a self-repair, headline values, a
  **Where the time went** bar (rejected calls in amber), the self-repair explanation when a
  retry happened, the full **Timing breakdown**, and tabs for the fields, the raw JSON, and
  **Use in code** snippets that repeat the same extraction over MCP or from Python. Errors
  name the cause and offer one next step (for example `ollama serve`, or loading the sample
  when a site blocks automated browsers). A result whose settings you have since changed is
  marked as a previous result and names what changed.
- **Top bar.** **Use as an MCP tool** shows the MCP server command, its tools and client
  config. **Dark mode** switches theme; the page reloads and keeps your inputs and result.

The local model defaults to `qwen3:8b` (change it with `OLLAMA_MODEL`). Its "thinking"
mode is turned off for extraction, which cut a typical run from about 45 s to under 15 s;
set `OLLAMA_REASONING_EFFORT` (`low`, `medium`, `high`, or `default`) to turn it back on.

Ollama answers in schema-constrained JSON (`OLLAMA_OUTPUT_MODE=native`, the default), so
the model cannot reply with prose first; that took typical runs from 30–100 s to under
15 s. In this mode the model sees the field names and types but not the field
descriptions or custom-field hints, and on a page without the data it can return a
number where the honest answer is empty. `OLLAMA_OUTPUT_MODE=tool` uses tool calls
instead: more conservative, but often minutes per page. Claude and Gemini always use
tool calls.

The light and dark palettes live in `.streamlit/config.toml`, so start Streamlit from the
project root. The app follows your system setting until you use the toggle, and it hides
Streamlit's developer menu for clean recordings; set `toolbarMode = "developer"` there
while debugging.

### Host it as a public demo

`PUBLIC_DEMO=1` turns the UI into a public demo that runs on your API key with limits:
only the models you list (default Gemini, which has a free tier), only the sample sites,
and a run limit per visit and per day. [docs/public-demo.md](https://github.com/Mayank5401/schema-extractor-mcp/blob/main/docs/public-demo.md) covers the
settings and a free Hugging Face Spaces setup from [`deploy/huggingface/`](https://github.com/Mayank5401/schema-extractor-mcp/tree/main/deploy/huggingface).

## Run as an MCP server (Claude Desktop / Cursor)

```bash
python -m schema_extractor.server     # or the installed command: schema-extractor-mcp
```

Add it to your MCP client with `mcp-config.example.json` (point `command` at your venv's
python). The client has four tools:

- `extract_structured(url, schema, backend)` uses one of the built-in schemas.
- `extract_custom(url, fields, backend)` uses fields the caller defines, for pages no
  built-in schema fits. Each field is `{"name", "type", "required", "description"}`; only
  `name` is needed. Types are `text` (default), `number`, `integer`, `boolean` and
  `list of text`. Names are turned into snake_case (`"Release date"` becomes
  `release_date`), and at most 25 fields are allowed.
- `extract_news_with_selectors(url, backend)` extracts news listings with cached selectors.
- `list_schemas()` lists the built-in schemas.

If a call omits `backend`, the server uses `MODEL_BACKEND` (default `ollama`), so hosted
models are only called, and charged, when you choose them.

```json
{"url": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
 "fields": [{"name": "title", "required": true},
            {"name": "price", "type": "number", "description": "Price in GBP"},
            {"name": "in stock", "type": "boolean"}]}
```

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
| `src/schema_extractor/custom.py` | caller-defined schemas built from a field list |
| `src/schema_extractor/compare.py` | field-by-field comparison of two models' answers |
| `src/schema_extractor/extractor.py` | the agent, Playwright fetch, self-repair loop |
| `src/schema_extractor/selectors.py` | reusable CSS selector cache and repair |
| `src/schema_extractor/server.py` | the MCP server |
| `evals/dataset.py` | backend comparison with pydantic-evals |
| `examples/demo_repair.py` | deterministic offline repair demo |
| `CLAUDE.md` | project brief — Claude Code / Cursor read this automatically |

## Tests and CI

```bash
pip install -e ".[dev,demo,evals]"
python -m pytest -q
```

The tests are offline: the browser and the models are faked, so they need no Ollama, API
key or Playwright browser, and they never call a hosted model. GitHub Actions
(`.github/workflows/ci.yml`) runs them on Python 3.11–3.14 for every pull request and push
to `main`, runs the offline self-repair demo, and builds the package. The build job checks
the metadata with `twine check --strict`, installs the wheel in a clean environment and
starts the `schema-extractor-mcp` command to confirm it lists its MCP tools.

## Package release check

Build and check the sdist and wheel locally (this publishes nothing):

```bash
pip install build twine
python -m build
python -m twine check --strict dist/*
```

The sdist contains only the paths listed in `pyproject.toml`
(`[tool.hatch.build.targets.sdist]`), plus `pyproject.toml`, `.gitignore` and `PKG-INFO`.
Whole directories are listed (`src/schema_extractor`, `tests`), so any file in them that
git does not ignore is packaged too; keep scratch files elsewhere.
Publishing requires a configured PyPI account and an explicit release; it is not part of
the local build or of CI.

## License

MIT. See [LICENSE](LICENSE).
