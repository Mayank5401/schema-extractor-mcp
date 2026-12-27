# Demo script: Schema Extractor (about 5 minutes)

What the video should show, in order: a validated extraction with its timing; self-repair
when the page holds the wrong kind of data; a clear error and recovery; custom fields; two
models compared side by side; dark mode; and the same extractor called over MCP from Codex.

The demo model is **Claude Haiku**, used only in scene 6. Every other scene runs on local
Ollama and costs nothing. Expected Claude cost for the whole recording is about $0.01–0.02
(one run is roughly 5k input and 100 output tokens). Do a full rehearsal on Ollama, then a
take that includes scene 6.

---

## Before you record (10 minutes)

1. **Ollama.** Start the Ollama app (or `ollama serve`), then warm the model so the first
   take isn't slow:
   ```bash
   ollama run qwen3:8b "hi"
   ```
2. **Claude key.** `.env` holds `ANTHROPIC_API_KEY`, and `CLAUDE_MODEL` is unset or
   `claude-haiku-4-5`. Check your Anthropic console's monthly limit is still in place.
3. **Start the UI** from the project root:
   ```bash
   .venv/bin/streamlit run src/schema_extractor/ui.py --server.address 127.0.0.1
   ```
   Open `http://127.0.0.1:8501` in a fresh window. Zoom the browser to 110–125% so the
   text reads well on video. Start in **light** mode (dark mode is shown in scene 7).
4. **Clean slate.** Reload the page so no previous result is shown. The status line under
   the model picker should read *"Ollama is running · qwen3:8b installed · free"*.
5. **Codex.** Its MCP config already has the `schema-extractor` server with
   `tool_timeout_sec = 180`. **Start a new Codex session** after pulling the latest code
   (the server is loaded when the session starts), and check `schema-extractor` is listed
   as connected.
6. **Tabs to have ready** (in a text file to paste from):
   - `https://news.ycombinator.com/`
   - `https://investor.nvidia.com/`
   - `https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html`
   - `https://scrapeme.live/shop/Bulbasaur/`

---

## Cold open (10 s)

Start on the result, not on the empty page. Before recording, run scene 2 once so the
Apple result is on screen.

**Show:** the validated Apple result: the green *Validated against EarningsSummary* badge,
the revenue and EPS tiles, and the timing bar.

**Say:** "This is a press release I've never seen before, turned into validated JSON in
about six seconds, by a model running on my laptop. And when the model gets it wrong, the
agent notices and fixes it. Here's how."

Then reload the page (clean slate) and go to scene 1.

## Scene 1 — What it is (20 s)

**Show:** the page as it loads.

**Say:** "This is Schema Extractor. You give it a public web page and a Pydantic schema. An
LLM agent fills in the schema, Pydantic validates the answer, and if the answer is empty or
invalid the agent reads the page again and repairs it. The same code runs on a local model
or on Claude, and it's exposed as an MCP server."

Open **Use as an MCP tool** in the top bar: it shows the `schema-extractor-mcp` command and
the four tools. "Everything you'll see is also an MCP tool. I'll call it from Codex at the
end." Close it again.

## Scene 2 — A validated extraction (45 s)

**Do:** the Apple Q1 FY25 earnings release is already filled in, with **Earnings report**
and **Ollama**. Press **Extract structured data**.

**Expect:** a live clock, then in about 6–15 s: *Validated against EarningsSummary*,
*Passed on first try*, and tiles for revenue (**124.3 billion**) and diluted EPS
(**2.40**). The local model sometimes drops the "$"; Claude keeps it.

**Say:** "That ran locally, for free. Everything shown passed Pydantic validation."

Point at **Where the time went**: "About two seconds loading the page in a real browser
(dark grey), the rest in the one model call that passed (purple), with tokens counted." Open the
**Use in code** tab: "And here's the same call as an MCP tool call and as Python."

## Scene 3 — Self-repair on the wrong page (45 s)

**Do:** replace the address with `https://news.ycombinator.com/`, keep **Earnings report**,
and press **Extract structured data**.

**Expect (about 8–15 s):** *Mostly empty* (orange), and a note that the page may not hold
earnings data. **Where the time went** shows *Page load*, then *Call 1 ✕* in amber and the
accepted call in purple. The blue box reads *Self-repair kicked in. Call 1 was rejected:
Revenue and Diluted EPS came back empty…*

**Say:** "Hacker News has no earnings figures. The model's first answer left revenue and
EPS empty, so the validator sent that reason back and asked again. It still found
nothing, so instead of inventing numbers, the app says the result is mostly empty."

> If the model happens to pass on the first try here, that's fine: point at *Mostly
> empty* and move on.

## Scene 4 — A clear error and one next step (25 s)

**Do:** paste `https://investor.nvidia.com/` and press **Extract structured data**.

**Expect (a few seconds):** an error saying the site blocks automated browsers (HTTP 403),
with a **Try the Apple sample instead** button under it. No model is called.

**Say:** "Some sites block automated browsers. The error names the cause and offers one
next step." Press **Try the Apple sample instead** to show the recovery (no need to run
it again).

## Scene 5 — Custom fields (50 s)

**Do:** paste the *A Light in the Attic* book page. In **What to extract**, choose
**Custom fields**. Under the table, next to **Start from:**, press **Product**. The table
now reads:

| Field | Type | Req. | Hint |
|---|---|---|---|
| title | text | ✓ | Product name |
| price | number |  | Price as a number, without the currency |
| in stock | boolean |  |  |

Point at a cell: "I can rename, retype or add rows here." Press **Extract structured
data**.

**Expect (about 8–12 s):** *Validated against CustomSchema*. **Title** is *A Light in the
Attic*, **Price** is *51.77* and **In stock** is *Yes*.

**Say:** "When no built-in schema fits, you describe the fields you need. They become a
real Pydantic model, so the same validation and self-repair apply. Required fields left
empty trigger a retry. This is also an MCP tool, `extract_custom`."

## Scene 6 — Two models side by side (60 s) · *the only paid scene*

**Do:** paste `https://scrapeme.live/shop/Bulbasaur/`, choose **Product details**, turn on
**Compare with a second model**, and leave **Second model** on **Claude (hosted, paid)**.
Point at the charges warning: "Nothing is sent to Claude until I press the button." Press
**Extract structured data**.

**Expect:** the clock shows both models ticking (*· running* next to the one still
working). Claude usually finishes first (about 3–5 s), and Ollama after about 5–15 s. You then see two cards, an *Agree on N of 4 filled
fields* badge, a speed note such as *Claude was 3× faster*, and the **Field by field**
table.

**Say, depending on what happens:**
- **If they agree** (the usual case now: both read *Bulbasaur*, *£63.00*): "Both models
  agree on every field, and the hosted model was faster. For this page the free local
  model is good enough."
- **If they disagree** (Ollama has picked a related product such as *Nidoqueen* before):
  "Both answers are valid against the schema, but they disagree on the name and price.
  Validation checks the shape, not the truth. Running a second model side by side shows
  where to look. Claude read the page correctly: Bulbasaur, £63.00."

Point at the token counts on each card: "And here's what each one cost in tokens."

> Comparison is optional: with the toggle off, the app uses a single model, as in the
> earlier scenes.

## Scene 7 — Dark mode (10 s)

**Do:** switch **Dark mode** on in the top bar.

**Expect:** the page reloads in dark mode with the inputs and the comparison still there.

**Say:** "Theme switches keep your inputs and results."

## Scene 8 — The same tools over MCP, from Codex (50 s)

**Do:** in Codex, paste:

> Use the schema-extractor MCP server's extract_custom tool on
> https://books.toscrape.com/catalogue/tipping-the-velvet_999/index.html with fields
> title (text, required), price (number, "price in GBP") and in stock (boolean). Use the
> ollama backend. Show me the JSON.

**Expect (about 10–20 s):** Codex calls `extract_custom` and shows `title` *Tipping the
Velvet*, `price` *53.74* and `in_stock` *true*.

If there's time, a second prompt shows a built-in schema over MCP:

> Use schema-extractor's extract_structured tool on https://news.ycombinator.com/ with
> the news schema and the ollama backend. List the top five headlines.

Codex calls `extract_structured` and lists the headlines from the validated JSON.

**Say:** "The extraction engine is an MCP server, so any MCP client (Claude Desktop,
Cursor, Claude Code, Codex) can call it with a schema and get validated JSON back. Without
a backend argument, it uses the local model, so nobody gets charged by accident."

## Close (15 s)

**Say:** "So: structured data from any public page, validated by Pydantic, repaired when
it's wrong, local or hosted, as a UI or as an MCP tool. The code is on GitHub."

Show the repository page, `github.com/Mayank5401/schema-extractor-mcp`.

---

## If something goes wrong

| What happens | What to do |
|---|---|
| *Ollama isn't running* | Start the Ollama app, press **Check again**, retake the scene. |
| The first Ollama run takes over 30 s | The model was cold. Warm it (`ollama run qwen3:8b "hi"`) and retake. |
| Claude: *needs an API key* | Add `ANTHROPIC_API_KEY` to `.env` and **restart** Streamlit (keys are read at start-up). |
| Claude: rate limit or credit error | Check the Anthropic console; Ollama scenes still work. |
| A site times out | Retake; the page was slow. `PAGE_TIMEOUT_MS` in `.env` raises the limit. |
| An old result is greyed with *Changed since it ran* | Expected after you edit an input; press **Extract structured data**. |
| Codex says the tool timed out | Check `tool_timeout_sec = 180` in `~/.codex/config.toml` and that Ollama is warm. |
