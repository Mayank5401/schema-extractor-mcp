"""Local Streamlit interface for trying the schema extractor.

One card holds the inputs and the only primary button; every run outcome (running,
success, self-repair, errors) appears in the Result card. Page and model text is never
rendered as Markdown or HTML.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
import time
from datetime import datetime
from typing import Any, get_args

import pandas as pd
import streamlit as st
from pydantic import BaseModel
from streamlit.runtime.scriptrunner_utils.exceptions import ScriptControlException

from schema_extractor import extractor, public_demo, ui_helpers
from schema_extractor.compare import agreement, compare_rows, speed_note
from schema_extractor.custom import (
    EDITOR_COLUMNS,
    MAX_DESCRIPTION,
    MAX_NAME,
    CustomSchemaError,
    FieldType,
    apply_editor_state,
    build_model,
    fields_signature,
    parse_fields,
)
from schema_extractor.schemas import KEY_FIELDS, SCHEMAS
from schema_extractor.stats import ExtractionRun, ExtractionStats
from schema_extractor.ui_errors import MISSING_SCHEME, ErrorView, describe_error, needs_scheme
from schema_extractor.ui_helpers import (
    BACKEND_LABELS,
    BEST_FOR,
    EMPTY,
    MODEL_OPTION_LABELS,
    SCHEMA_LABELS,
    RunStore,
    cell,
    changed_settings,
    download_name,
    field_label,
    is_record_list,
    join_words,
    literal_markdown,
    mcp_call_json,
    mcp_client_config,
    python_snippet,
    repair_story,
    schema_fields,
    short_backend,
    short_url,
    timing_rows,
    timing_summary,
)
from schema_extractor.ui_style import page_css, timing_bar_html, timing_segments

SAMPLE_URL = "https://www.apple.com/newsroom/2025/01/apple-reports-first-quarter-results/"
# Public earnings releases with verified golden values (see evals/dataset.py). Only pages
# that allow automated browsers belong here; NVIDIA's investor site answers HTTP 403.
SAMPLES = {
    "Apple Q1 FY25": SAMPLE_URL,
    "Apple Q4 FY25": "https://www.apple.com/newsroom/2025/10/apple-reports-fourth-quarter-results/",
}
# The public demo's samples: one per built-in schema, each on a site it may read.
PUBLIC_SAMPLES = {
    "Apple Q1 FY25 earnings": (SAMPLE_URL, "earnings"),
    "Hacker News front page": ("https://news.ycombinator.com/", "news"),
    "Bulbasaur product page": ("https://scrapeme.live/shop/Bulbasaur/", "product"),
}
# Headline fields shown as large tiles above the full result table.
HIGHLIGHTS = {
    "earnings": ("revenue", "net_income", "diluted_eps"),
    "product": ("price", "currency", "in_stock"),
}
HOSTED = {
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL", "claude-haiku-4-5", "Anthropic"),
    "gemini": ("GEMINI_API_KEY", "GEMINI_MODEL", "gemini-3.5-flash-lite", "Google"),
}
RUN_KEY = "last_run"
COMPARE_KEY = "last_compare"
SCHEMA_OPTIONS = [*SCHEMAS, "custom"]
# The starting rows of the custom-fields editor: they work on almost any article page.
CUSTOM_EXAMPLE = [
    {"name": "title", "type": "text", "required": True,
     "description": "Main headline of the page"},
    {"name": "summary", "type": "text", "required": False,
     "description": "One or two sentences on what the page is about"},
    {"name": "key_figures", "type": "list of text", "required": False,
     "description": "Important numbers on the page, with their units"},
]
CUSTOM_PRESETS = {
    "Article": CUSTOM_EXAMPLE,
    "Product": [
        {"name": "title", "type": "text", "required": True, "description": "Product name"},
        {"name": "price", "type": "number", "required": False,
         "description": "Price as a number, without the currency"},
        {"name": "in stock", "type": "boolean", "required": False, "description": ""},
    ],
}
DEMO_MODEL_HELP = ("This public demo runs on the site owner's API key. The page text is sent "
                   "to the model's provider. Run it yourself for a free local model.")
DEMO_LIMITS_HELP = ("A shared demo, so runs are limited per visit and per day. Run it yourself "
                    "for any page and no limits.")
THEMES = ("Light", "Dark")

SUBTITLE = (
    "Paste a public web page, pick what to extract, and get **data validated by Pydantic**. "
    "If the model's answer is empty or invalid, the agent reads the page again and repairs it."
)
READY_HINT = ("Ready to run: an Apple earnings release is filled in. Press **Extract structured "
              "data**, or paste your own page.")
EDIT_HINT = "Paste any public http(s) page, or pick a sample."
URL_HINT = "Paste any public http(s) page."
URL_HELP = "Public http(s) pages only. Pages behind a login or on a private network are refused."
MODEL_HELP = ("Ollama runs on this machine. Hosted models receive the page text and may incur "
              "API charges.")
THEME_HELP = "Switch between light and dark. Your inputs and last result are kept."
THEME_HELP_RUNNING = "Available when the run finishes."
RUNNING_POINTER = ":material/hourglass_top: Working… the result appears in the Result panel."
EMPTY_LEAD = "What happens when you press **Extract structured data**:"
VALID_HELP = "Every field passed Pydantic validation for this schema."
MOSTLY_EMPTY_HELP = ("The schema's key fields are empty even after the agent looked again, so "
                     "the page probably holds a different kind of data.")
EMPTY_LEGEND = "— means the field wasn't found on the page."
CUSTOM_LEAD = ("One row per field, for any page. A required field left empty makes the agent "
               "retry.")
COMPARE_HELP = ("Run a second model on the same page at the same time and see both answers "
                "side by side. Leave it off to use one model.")
COMPARE_LEAD = ("Both models get the same page and schema. Their answers appear side by side, "
                "with a field-by-field check of where they agree.")
SAME_MODEL = "Pick two different models to compare."
INTERRUPTED = ("The run was interrupted before it finished. Press **Extract structured data** "
               "to run it again.")
STALE_TEMPLATE = ("This is your previous result. Changed since it ran: {changes}. Press "
                  "**Extract structured data** to update it.")

# Applies a theme choice: Streamlit reads this localStorage key when the page loads.
THEME_JS = """
export default function(component) {
  const { data } = component;
  if (!data || (data.theme !== "Light" && data.theme !== "Dark")) return;
  const key = `stActiveTheme-${window.location.pathname}-v2`;
  window.localStorage.setItem(key, JSON.stringify(data.theme));
  window.location.reload();
}
"""
# Locks the inputs card and top bar while a run is in progress. CSS pointer-events alone
# lets keyboard users press Extract again (a second, possibly paid run) or edit a field,
# and any widget change makes Streamlit cancel the run. `inert` blocks focus and input.
LOCK_JS = """
export default function(component) {
  const lock = Boolean(component.data && component.data.lock);
  for (const el of document.querySelectorAll('.st-key-card_inputs, .st-key-topbar')) {
    el.inert = lock;
  }
  if (lock && document.activeElement instanceof HTMLElement) document.activeElement.blur();
}
"""


@st.cache_resource
def input_lock() -> Any:
    return st.components.v2.component("schema_extractor_input_lock", js=LOCK_JS)


@st.cache_resource
def theme_applier() -> Any:
    """Registered once per server, not on every rerun."""
    return st.components.v2.component("schema_extractor_apply_theme", js=THEME_JS)


@st.cache_resource
def run_store() -> RunStore:
    """Recent results, so switching theme (which reloads the page) keeps them."""
    return RunStore(capacity=64)


@st.cache_data(ttl=10, show_spinner=False)
def ollama_status() -> str:
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    return ui_helpers.ollama_status(base_url, os.getenv("OLLAMA_MODEL", "qwen3:8b"))


def ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL", "qwen3:8b")


def model_id(backend: str) -> str:
    if backend == "ollama":
        return ollama_model()
    _, env, default, _ = HOSTED[backend]
    return os.getenv(env, default)


def has_key(backend: str) -> bool:
    if backend == "gemini":  # the Google client reads either name
        return bool(os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY"))
    return bool(os.getenv(HOSTED[backend][0]))


def samples() -> dict[str, tuple[str, str]]:
    """Sample pages and the schema each one fits, keyed by the label on its button."""
    if DEMO:
        return {label: spec for label, spec in PUBLIC_SAMPLES.items()
                if public_demo.host_allowed(spec[0], DEMO.hosts)}
    return {name: (url, "earnings") for name, url in SAMPLES.items()}


def backend_options() -> list[str]:
    return list(DEMO.backends) if DEMO else list(BACKEND_LABELS)


def demo_runs_left() -> int:
    assert DEMO is not None
    return max(DEMO.session_runs - st.session_state.get("demo_runs", 0), 0)


def demo_hosts() -> str:
    """The demo's sites as code spans, so Markdown can't turn them into links."""
    assert DEMO is not None
    return join_words([f"`{host.replace('`', '')}`" for host in DEMO.hosts])


def demo_refusal(url: str) -> str | None:
    """Why the public demo won't run this, or None after using one run of each allowance."""
    assert DEMO is not None
    try:
        extractor._validate_url(url)
    except ValueError:
        return None  # refused by the extractor before any page load or model call
    if not public_demo.host_allowed(url, DEMO.hosts):
        return (f"This public demo only reads pages on {demo_hosts()}. Pick a sample, or run "
                "the app yourself for any page.")
    if st.session_state.backend != "ollama" and not has_key(st.session_state.backend):
        return "This demo isn't set up yet. Please try again later."
    if not demo_runs_left():
        return (f"You've used this visit's {DEMO.session_runs} runs. Run the app yourself for "
                "unlimited runs.")
    if not public_demo.daily_budget(DEMO.daily_runs).take():
        return "The demo has reached today's run limit. Please try again tomorrow."
    st.session_state.demo_runs = st.session_state.get("demo_runs", 0) + 1
    return None


def editor_key() -> str:
    """Versioned, so resetting or restoring the field list starts a fresh editor."""
    return f"custom_fields_{st.session_state.custom_version}"


def clean_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Editor rows with every column present and typed, so they can seed a new editor."""
    return [{"name": str(row.get("name") or ""), "type": str(row.get("type") or "text"),
             "required": bool(row.get("required")),
             "description": str(row.get("description") or "")} for row in rows]


def keep_custom_edits() -> None:
    """Fold the editor's edits into its base rows while it is hidden.

    Streamlit drops a widget's state on the first run that does not draw it, so without
    this, switching to another schema and back would lose every edit.
    """
    state = st.session_state
    rows = clean_rows(custom_rows())
    if rows != clean_rows(state.custom_base):
        state.custom_base = rows
        state.custom_version += 1


def custom_rows() -> list[dict[str, Any]]:
    """The custom-field rows as the user sees them, including edits not yet rendered."""
    state = st.session_state
    return apply_editor_state(state.custom_base, state.get(editor_key()))


def custom_spec() -> tuple[list[dict[str, Any]] | None, str | None]:
    """(normalised fields, None) when the rows form a valid schema, else (None, reason)."""
    try:
        return [field.model_dump() for field in parse_fields(custom_rows())], None
    except CustomSchemaError as exc:
        return None, str(exc)


def fields_sig(schema: str) -> str:
    return fields_signature(custom_rows()) if schema == "custom" else ""


def schema_class_name(run: dict[str, Any]) -> str:
    return "CustomSchema" if run["schema"] == "custom" else SCHEMAS[run["schema"]].__name__


# ---------- callbacks ----------


def use_sample() -> None:
    """Copy the picked sample into the URL box; samples are earnings releases."""
    state = st.session_state
    if (picked := state.sample) and picked in samples():
        state.url, schema = samples()[picked]
        if state.schema != schema:
            state.schema_switched = SCHEMA_LABELS[schema]
        state.schema = schema
    state.sample = None


def load_sample() -> None:
    st.session_state.url = SAMPLE_URL
    st.session_state.schema = "earnings"
    st.session_state.pop("last_error", None)


def set_url(url: str) -> None:
    st.session_state.url = url
    st.session_state.pop("input_error", None)


def recheck_ollama() -> None:
    ollama_status.clear()
    st.session_state.pop("last_error", None)


def start_run() -> None:
    st.session_state.pending = True
    # Kept in session state: the script (and any module-level counter) restarts every run.
    st.session_state.run_token = st.session_state.get("run_token", 0) + 1
    for key in ("last_error", "input_error", RUN_KEY, COMPARE_KEY):
        st.session_state.pop(key, None)
    # A crashed run must never leave an older result looking current, even after a reload.
    st.query_params.pop("run", None)


def pick_second_model() -> None:
    """When comparison is switched on, start with the last choice, unless it is the first model."""
    state = st.session_state
    choice = state.get("backend_b", state.second_choice)
    if state.compare and choice == state.backend:
        choice = next(name for name in BACKEND_LABELS if name != state.backend)
    state.second_choice = state.backend_b = choice


def remember_second_model() -> None:
    # The selectbox's own state is dropped while comparison is off; this copy is not.
    st.session_state.second_choice = st.session_state.backend_b


def reset_custom(preset: str = "Article") -> None:
    """Replace the field list with a ready-made one (a fresh editor, so no edits linger)."""
    st.session_state.custom_base = copy.deepcopy(CUSTOM_PRESETS[preset])
    st.session_state.custom_version += 1


def snapshot() -> dict[str, Any]:
    """What a reload must bring back: the inputs as they are now, the result and any error."""
    state = st.session_state
    return {"inputs": current_settings()[:3], "custom_rows": custom_rows(),
            "compare": (bool(state.get("compare")), state.get("backend_b", state.second_choice)),
            RUN_KEY: state.get(RUN_KEY), COMPARE_KEY: state.get(COMPARE_KEY),
            "last_error": state.get("last_error"), "input_error": state.get("input_error")}


def request_theme() -> None:
    st.session_state.pending_theme = THEMES[1] if st.session_state.dark_mode else THEMES[0]
    # The theme applies on reload, which starts a new session; the URL carries this back.
    # The visit's run count rides along once: a link shared later must not carry it.
    st.query_params["run"] = run_store().put(
        {**snapshot(), "demo_runs": st.session_state.get("demo_runs", 0)})


# ---------- page setup ----------


def restore_from_url() -> None:
    """Bring back what a theme switch (page reload) carried in the URL, once per session."""
    state = st.session_state
    if state.get("restore_checked"):
        return
    state.restore_checked = True
    saved = run_store().get(st.query_params.get("run"))
    if saved is None:
        st.query_params.pop("run", None)
        return
    state.url, state.schema, state.backend = saved["inputs"]
    if saved.get("custom_rows") is not None:
        state.custom_base = clean_rows(saved["custom_rows"])
        state.custom_version += 1
    state.compare, state.second_choice = saved.get("compare", (False, state.second_choice))
    # Read once (the theme reload), then dropped so a shared link starts a fresh visit.
    state.demo_runs = max(state.get("demo_runs", 0), saved.pop("demo_runs", 0))
    for key in (RUN_KEY, COMPARE_KEY, "last_error", "input_error"):
        if saved.get(key) is not None:
            state[key] = saved[key]


def current_settings() -> tuple[str, str, str, str]:
    """Page, schema, model and (for custom schemas) the field list, as they are now."""
    state = st.session_state
    return (state.url.strip(), state.schema, state.backend, fields_sig(state.schema))


def second_model() -> str:
    """The comparison model, or "" when comparison is off."""
    state = st.session_state
    return state.get("backend_b", state.second_choice) if state.get("compare") else ""


def run_settings() -> tuple[str, str, str, str, str]:
    """Everything one press of Extract depends on, including the comparison model."""
    return (*current_settings(), second_model())


def ran_with(run: dict[str, Any]) -> tuple[str, str, str, str]:
    return (run["url"], run["schema"], run["backend"], run.get("fields_sig", ""))


def is_stale(run: dict[str, Any] | None) -> bool:
    return bool(run) and ran_with(run) != current_settings()


def shown_stale() -> bool:
    """Whether the result on screen was made with other settings than the current ones."""
    state = st.session_state
    if state.get("compare"):
        comparison = state.get(COMPARE_KEY)
        return bool(comparison) and comparison["settings"] != run_settings()
    return is_stale(state.get(RUN_KEY))


# ---------- top bar ----------


def render_topbar(running: bool) -> None:
    with st.container(horizontal=True, horizontal_alignment="distribute",
                      vertical_alignment="center", key="topbar"):
        with st.container(width="stretch", gap="small", key="brand"):
            st.title("Schema Extractor", anchor=False)
            st.markdown(SUBTITLE)
        with st.container(horizontal=True, width="content", vertical_alignment="center",
                          gap="medium", key="topbar_controls"):
            with st.popover("Use as an MCP tool", icon=":material/hub:", type="tertiary"):
                st.markdown("**Run it as an MCP server**")
                st.caption("The same extractor is an MCP tool for Claude Desktop, Cursor, "
                           "Claude Code and Codex.")
                st.code("schema-extractor-mcp", language="bash")
                st.code(mcp_client_config(st.session_state.backend), language="json")
                st.markdown(
                    "**Tools**\n"
                    "- `extract_structured(url, schema, backend)`: a built-in schema\n"
                    "- `extract_custom(url, fields, backend)`: fields you define\n"
                    "- `extract_news_with_selectors(url, backend)`: news listings\n"
                    "- `list_schemas()`"
                )
                st.caption("Setup for each client is in the README.")
            if DEMO and DEMO.source_url.startswith(("https://", "http://")):
                st.link_button("Source", DEMO.source_url, icon=":material/code:",
                               type="tertiary", help="The code, and how to run it yourself")
            st.toggle("Dark mode", key="dark_mode", on_change=request_theme,
                      help=THEME_HELP_RUNNING if running else THEME_HELP)


# ---------- inputs ----------


def render_readiness(backend: str) -> None:
    if backend == "ollama":
        model = ollama_model()
        status = ollama_status()
        if status == "ok":
            st.caption(f":material/check_circle: Ollama is running · {literal_markdown(model)} "
                       "installed · free")
        elif status == "missing_model":
            st.caption(f":material/download: Ollama is running, but {literal_markdown(model)} "
                       f"isn't installed. Run `ollama pull {model}`.")
        else:
            st.caption(":material/error: Ollama isn't running. Start it with `ollama serve`, "
                       "then press Extract.")
        return
    key, _, _, account = HOSTED[backend]
    if DEMO:
        if not has_key(backend):
            st.caption(f":material/key: This demo isn't set up yet: the site owner needs to add "
                       f"`{key}` as a secret.")
        st.caption(f":material/public: Runs on {short_backend(backend)} "
                   f"({literal_markdown(model_id(backend))}); the page text is sent to "
                   f"{account}.")
        return
    if not has_key(backend):
        st.caption(f":material/key: No `{key}` found. Add it to `.env` and restart the app.")
    st.caption(f":orange[:material/payments: {short_backend(backend)} "
               f"({literal_markdown(model_id(backend))}) is paid: it may incur API charges on "
               f"your {account} account. Nothing is sent until you press **Extract structured "
               "data**.]")


def render_inputs(running: bool) -> st.delta_generator.DeltaGenerator:
    """The inputs card; returns the slot under the button for input-validation errors."""
    state = st.session_state
    with st.container(border=True, key="card_inputs"):
        st.markdown("#### Try it", anchors=False)
        at_sample = state.url == SAMPLE_URL and state.schema == "earnings"
        samples_shown = state.schema != "custom" and not state.get("compare") and samples()
        if at_sample and DEMO and DEMO.hosts:
            st.caption("Ready to run: an Apple earnings release is filled in. Press **Extract "
                       f"structured data**, pick another sample, or paste a page from "
                       f"{demo_hosts()}.")
        elif at_sample:
            st.caption(READY_HINT)
        elif DEMO and DEMO.hosts:
            st.caption(f"{'Pick a sample, or paste' if samples_shown else 'Paste'} a page from "
                       f"{demo_hosts()}.")
        else:
            st.caption(EDIT_HINT if samples_shown else URL_HINT)
        st.text_input("Web page address", key="url", type="url", icon=":material/link:",
                      placeholder="https://investor.example.com/news/q3-results", help=URL_HELP)
        # The custom-field table and the second model make the card tall; samples (earnings
        # releases) are least useful there, so they step aside to keep Extract in view.
        if samples_shown:
            st.pills("Or try a sample", options=list(samples()), key="sample",
                     on_change=use_sample,
                     format_func=(lambda name: name) if DEMO else (lambda name: f"{name} earnings"))
        schema_col, backend_col = st.columns(2)
        schema = schema_col.selectbox("What to extract", options=SCHEMA_OPTIONS, key="schema",
                                      format_func=SCHEMA_LABELS.get)
        backend = backend_col.selectbox(
            "Model", options=backend_options(), key="backend",
            format_func=(BACKEND_LABELS if DEMO else MODEL_OPTION_LABELS).get,
            help=DEMO_MODEL_HELP if DEMO else MODEL_HELP)
        # A comparison doubles the cost of a run, so the public demo leaves it out.
        compare = False if DEMO else st.toggle("Compare with a second model", key="compare",
                                               help=COMPARE_HELP, on_change=pick_second_model)
        second = None
        if compare:
            if "backend_b" not in state:
                state.backend_b = state.second_choice
            second = st.selectbox("Second model", options=list(BACKEND_LABELS), key="backend_b",
                                  format_func=MODEL_OPTION_LABELS.get, help=MODEL_HELP,
                                  on_change=remember_second_model)
            if second == backend:
                st.caption(f":material/error: {SAME_MODEL}")
        if schema == "custom":
            render_custom_editor()
        elif not compare:  # the Result card lists the fields too; keep the card short
            fields = schema_fields(SCHEMAS[schema])
            leaves = [row["Field"] for row in fields if not row["Type"].startswith("List of ")]
            st.caption(f"Best for {BEST_FOR[schema]}. You'll get: " + ", ".join(leaves))
        render_readiness(backend)
        if second and second != backend:
            render_readiness(second)
        st.button("Extract structured data", key="extract", type="primary",
                  icon=":material/auto_awesome:", width="stretch", on_click=start_run)
        if running:
            pass  # a pointer is drawn below the (dimmed) card instead
        elif second == backend:
            pass  # the "pick two different models" hint is already shown above
        elif second:
            st.caption("Runs both models at the same time on the same page.")
        elif DEMO:
            st.caption(f"Sends the page text to {short_backend(backend)}. "
                       f"{demo_runs_left()} of {DEMO.session_runs} runs left this visit.",
                       help=DEMO_LIMITS_HELP)
        elif backend == "ollama":
            st.caption("Usually under 15 s for a page on this machine. Nothing is sent to a "
                       "model until you press the button.")
        else:
            st.caption(f"Sends the page text to {short_backend(backend)}.")
        return st.container()


def render_custom_editor() -> None:
    """The field list of a custom schema, edited as a table."""
    st.caption(CUSTOM_LEAD)
    # The base rows never change between reruns (only on reset or restore, under a new key):
    # feeding the edited rows back in as data would make Streamlit discard the edits.
    # A DataFrame keeps the four columns even when every row has been deleted.
    st.data_editor(
        pd.DataFrame(clean_rows(st.session_state.custom_base),
                     columns=list(EDITOR_COLUMNS)).astype({"required": bool}),
        key=editor_key(), num_rows="dynamic", hide_index=True,
        width="stretch",
        column_config={
            "name": st.column_config.TextColumn("Field", max_chars=MAX_NAME, width=110,
                                                help="e.g. price or release date"),
            "type": st.column_config.SelectboxColumn("Type", options=list(get_args(FieldType)),
                                                     required=True, default="text", width=90),
            "required": st.column_config.CheckboxColumn("Req.", default=False, width=70,
                                                        help="Required"),
            "description": st.column_config.TextColumn(
                "Hint", max_chars=MAX_DESCRIPTION, width="large",
                help="Optional hint for the model, e.g. Price in USD"),
        },
    )
    spec, error = custom_spec()
    with st.container(horizontal=True, horizontal_alignment="distribute",
                      vertical_alignment="center"):
        if error:
            st.caption(f":material/error: {literal_markdown(error)}")
        else:
            required = sum(field["required"] for field in spec)
            noun = "field" if len(spec) == 1 else "fields"
            st.caption(f":material/check_circle: {len(spec)} {noun}, {required} required")
        with st.container(horizontal=True, width="content", gap="small",
                          vertical_alignment="center"):
            st.caption("Start from:")
            for preset in CUSTOM_PRESETS:
                st.button(preset, type="tertiary", on_click=reset_custom, args=(preset,),
                          key=f"preset_{preset.lower()}")


def render_input_error(slot: st.delta_generator.DeltaGenerator) -> None:
    state = st.session_state
    if not (error := state.get("input_error")):
        return
    stale_fields = "fields" in error and error["fields"] != fields_sig(state.schema)
    stale_models = "models" in error and error["models"] != (state.backend, second_model())
    if error["url"] != state.url.strip() or stale_fields or stale_models:  # no longer applies
        state.pop("input_error")
        return
    with slot:
        st.error(error["message"], icon=":material/error:")
        if fix := error.get("fix"):
            st.button(f"Use {literal_markdown(fix)}", type="tertiary",
                      icon=":material/auto_fix_high:", on_click=set_url, args=(fix,))


# ---------- running ----------


async def drive(url: str, schema: str | type[BaseModel], backend: str,
                clock: Any) -> ExtractionRun:
    """Run the extraction on this thread while a clock ticks in the status box."""
    started = time.perf_counter()
    # Looked up at call time so tests can replace the extractor.
    # A public demo also refuses pages that redirect off its site list.
    limits = {"allowed_hosts": DEMO.hosts} if DEMO and DEMO.hosts else {}
    task = asyncio.ensure_future(extractor.extract_with_stats(url, schema=schema, backend=backend,
                                                              **limits))
    while not task.done():
        clock.html(f'<div class="se-clock">{time.perf_counter() - started:.1f} s</div>')
        await asyncio.wait({task}, timeout=0.25)
    return task.result()


async def drive_pair(url: str, schema: str | type[BaseModel], backends: tuple[str, str],
                     clock: Any) -> dict[str, tuple[ExtractionRun | None, Exception | None, float]]:
    """Run two models at once; each side ends with (run, None, s) or (None, error, s)."""
    started = time.perf_counter()
    tasks = {name: asyncio.ensure_future(extractor.extract_with_stats(url, schema=schema,
                                                                       backend=name))
             for name in backends}
    finished: dict[str, float] = {}
    while True:
        now = time.perf_counter() - started
        for name, task in tasks.items():
            if task.done() and name not in finished:
                finished[name] = now
        parts = [f"{short_backend(name)} {finished[name]:.1f} s ✓" if name in finished
                 else f"{short_backend(name)} {now:.1f} s · running" for name in backends]
        clock.html(f'<div class="se-clock se-pair">{"&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts)}</div>')
        waiting = [task for task in tasks.values() if not task.done()]
        if not waiting:
            break
        await asyncio.wait(waiting, timeout=0.25, return_when=asyncio.FIRST_COMPLETED)
    sides = {}
    for name, task in tasks.items():
        error = task.exception()
        if error is None:
            sides[name] = (task.result(), None, finished[name])
        elif isinstance(error, Exception):  # one model failing must not hide the other
            sides[name] = (None, error, finished[name])
        else:
            raise error
    return sides


def run_record(url: str, schema: str, backend: str, fields: list[dict[str, Any]] | None,
               sig: str, elapsed: float, run: ExtractionRun) -> dict[str, Any]:
    """What the Result card needs from one successful extraction."""
    return {
        "url": url, "schema": schema, "backend": backend,
        "fields": fields, "fields_sig": sig,
        "elapsed": elapsed,
        "output": run.output.model_dump(mode="json"),
        "json": run.output.model_dump_json(indent=2),
        "stats": run.stats,
        "finished_at": datetime.now(),
    }


def run_extraction() -> None:
    """Validate the inputs, run once, store the outcome, then rerun to show it.

    A press of Extract runs at most once per set of inputs. A newer rerun can interrupt a
    run (Streamlit stops the old script): if a table edit reached the server just after
    the click, the inputs differ and the run starts again with them; otherwise the run is
    reported as interrupted rather than repeated, since it may already have cost money.
    """
    state = st.session_state
    token = state.get("run_token")
    settings = run_settings()
    started = state.get("run_started")
    if (token is not None and state.get("run_done") == token) or started == (token, settings):
        state.pending = False
        if state.get("run_done") != token:
            state.input_error = {"message": INTERRUPTED, "url": settings[0]}
        st.rerun()
    state.run_started = (token, settings)
    try:
        attempt_extraction(settings)
    except ScriptControlException:
        raise  # interrupted: the next run decides, using run_started and run_done
    except BaseException:
        state.pending = False  # a crash must not leave the inputs locked
        raise
    state.pending = False
    st.rerun()


def attempt_extraction(settings: tuple[str, str, str, str, str]) -> None:
    """Check the inputs and, if they are usable, extract once; the outcome goes to state.

    ``run_done`` is set as soon as an outcome is stored, before anything else is drawn,
    so a rerun arriving after that point never repeats the extraction.
    """
    state = st.session_state
    url, schema, backend, sig, second = settings
    target: str | type[BaseModel] = schema
    fields, fields_error = custom_spec() if schema == "custom" else (None, None)
    if not url:
        state.input_error = {"message": "Enter a public page URL first.", "url": url}
    elif needs_scheme(url):
        state.input_error = {"message": MISSING_SCHEME, "fix": f"https://{url}", "url": url}
    elif fields_error:
        state.input_error = {"message": "Fix the custom fields first: "
                                        + literal_markdown(fields_error),
                             "url": url, "fields": sig}
    elif second == backend:
        state.input_error = {"message": SAME_MODEL, "url": url, "models": (backend, second)}
    elif DEMO and (refusal := demo_refusal(url)):
        state.input_error = {"message": refusal, "url": url}
    if state.get("input_error"):  # start_run cleared any older one
        state.run_done = state.get("run_token")
    else:
        if fields is not None:
            target = build_model(fields)
        if second:
            compare_models(settings, target, fields)
            return
        started = time.perf_counter()
        label = SCHEMA_LABELS[schema]
        with st.status(f"Extracting with {BACKEND_LABELS[backend]}…", expanded=True,
                       state="running"):
            clock = st.empty()
            st.markdown(f"1. Loading the page in a browser  \n2. Asking "
                        f"{literal_markdown(model_id(backend))} to fill {label}  \n3. Validating "
                        "with Pydantic  \n4. If rejected, retrying with the reason")
            try:
                run = asyncio.run(drive(url, target, backend, clock))
            except (ValueError, RuntimeError, TimeoutError) as exc:
                state.last_error = {"view": describe_error(exc, backend, schema),
                                    "settings": settings[:4]}
                state.run_done = state.get("run_token")
            else:
                state[RUN_KEY] = run_record(url, schema, backend, fields, sig,
                                            time.perf_counter() - started, run)
                state.run_done = state.get("run_token")
                st.query_params["run"] = run_store().put(snapshot())


def compare_models(settings: tuple[str, str, str, str, str], target: str | type[BaseModel],
                   fields: list[dict[str, Any]] | None) -> None:
    """Run both models at once and store both outcomes, whatever each one's result."""
    state = st.session_state
    url, schema, backend, sig, second = settings
    names = (backend, second)
    with st.status(f"Comparing {short_backend(backend)} and {short_backend(second)}…",
                   expanded=True, state="running"):
        clock = st.empty()
        st.markdown(f"Both models get the same page and fill {SCHEMA_LABELS[schema]}. Each is "
                    "validated by Pydantic and repaired on its own.")
        outcomes = asyncio.run(drive_pair(url, target, names, clock))
    sides = []
    for name in names:
        run, error, elapsed = outcomes[name]
        sides.append({
            "backend": name,
            "run": run_record(url, schema, name, fields, sig, elapsed, run) if run else None,
            "error": describe_error(error, name, schema) if error else None,
            "error_text": f"{type(error).__name__}: {error}" if error else None,
        })
    state[COMPARE_KEY] = {"settings": settings, "sides": sides, "finished_at": datetime.now()}
    state.run_done = state.get("run_token")
    st.query_params["run"] = run_store().put(snapshot())


# ---------- result ----------


def render_error(error: ErrorView, key: str = "error") -> None:
    """An error with its hint and one next step; ``key`` keeps two of them apart."""
    st.error(error.message, icon=":material/error:")
    if error.hint:
        st.caption(error.hint)
    if error.code:
        st.code(error.code, language="bash")
    if error.action == "sample" and (not DEMO or public_demo.host_allowed(SAMPLE_URL, DEMO.hosts)):
        st.button("Try the Apple sample instead", icon=":material/restart_alt:",
                  on_click=load_sample, key=f"{key}_sample")
    elif error.action == "recheck":
        st.button("Check again", icon=":material/refresh:",
                  on_click=recheck_ollama, key=f"{key}_recheck")


def render_empty(schema: str, backend: str, second: str = "") -> None:
    st.caption(EMPTY_LEAD)
    who = (f"{short_backend(backend)} and {short_backend(second)} each fill"
           if second and second != backend else f"{short_backend(backend)} fills")
    st.markdown(
        ":gray-badge[1 · Load] A real browser opens the page.  \n"
        f":violet-badge[2 · Extract] {who} {SCHEMA_LABELS[schema]}.  \n"
        ":green-badge[3 · Validate] Pydantic checks every field.  \n"
        ":orange-badge[4 · Repair] Empty or invalid? The reason goes back to the model, up to "
        "3 retries."
    )
    if schema == "custom":
        return  # the field table on the left already shows them
    st.markdown("**Fields you'll get**")
    st.dataframe(
        schema_fields(SCHEMAS[schema]),
        hide_index=True,
        column_config={"Type": st.column_config.TextColumn(width="medium"),
                       "Required": st.column_config.CheckboxColumn("Required"),
                       "Description": st.column_config.TextColumn(width="large")},
    )


def mostly_empty(run: dict[str, Any]) -> bool:
    """Every key field is still empty: the page likely holds another kind of data."""
    keys = KEY_FIELDS.get(run["schema"], ())
    return bool(keys) and len(extractor.missing_key_fields(run["schema"], run["output"])) == len(keys)


def render_highlights(schema: str, output: dict[str, Any]) -> None:
    """Headline tiles for the key values that were found (empty ones stay in the table)."""
    names = [name for name in HIGHLIGHTS.get(schema, ())
             if name in output and cell(output[name]) != EMPTY]
    # Equal-width tiles; st.columns stacks them full-width on narrow screens.
    for column, name in zip(st.columns(len(names)) if names else [], names):
        column.metric(field_label(name), literal_markdown(cell(output[name])), border=True)


def render_tables(output: dict[str, Any]) -> None:
    scalars = [
        {"Field": field_label(key), "Value": cell(value)}
        for key, value in output.items()
        if not is_record_list(value)
    ]
    if scalars:
        st.dataframe(
            scalars,
            hide_index=True,
            column_config={"Field": st.column_config.TextColumn(width="small")},
        )
    for key, value in output.items():
        if is_record_list(value):
            st.markdown(f"**{field_label(key)}** · {len(value)} rows", anchors=False)
            rows = [{field_label(col): cell(item) for col, item in rec.items()} for rec in value]
            st.dataframe(rows, hide_index=True)


def render_timing(stats: ExtractionStats, backend: str) -> None:
    """Where the run's time went: a bar, the summary line and the full table."""
    label = short_backend(backend)
    st.markdown("**:material/timeline: Where the time went**")
    st.html(timing_bar_html(timing_segments(stats)))
    st.caption(f":material/timer: {timing_summary(stats, label)}")
    if story := repair_story(stats):
        st.info(story, icon=":material/autorenew:")
    with st.expander("Timing breakdown", icon=":material/timer:", expanded=stats.retries > 0):
        st.dataframe(
            timing_rows(stats, label),
            hide_index=True,
            column_config={"Details": st.column_config.TextColumn(width="large")},
        )
        model = f"Model: {literal_markdown(stats.model_name)}. " if stats.model_name else ""
        st.caption(
            f"{model}Model times are measured by Pydantic AI for each request. A retry "
            "sends the whole page again, so it costs time and input tokens."
        )


def render_result(run: dict[str, Any]) -> None:
    output: dict[str, Any] = run["output"]
    stats: ExtractionStats | None = run.get("stats")
    filled = sum(cell(value) != EMPTY for value in output.values())
    with st.container(key="result_body"):
        settings = ran_with(run)
        if changes := changed_settings(settings, current_settings()):
            st.warning(STALE_TEMPLATE.format(changes=join_words(changes)),
                       icon=":material/history:")
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge(f"Validated against {schema_class_name(run)}",
                     icon=":material/verified:", color="green", help=VALID_HELP)
            if mostly_empty(run):
                st.badge(f"Mostly empty · {filled} of {len(output)} fields found",
                         icon=":material/warning:", color="orange", help=MOSTLY_EMPTY_HELP)
            elif stats and stats.retries:
                noun = "retry" if stats.retries == 1 else "retries"
                st.badge(f"Self-repaired · {stats.retries} {noun}", icon=":material/autorenew:",
                         color="violet")
            else:
                st.badge("Passed on first try", icon=":material/check:", color="gray")
        if mostly_empty(run):
            st.caption(f":material/lightbulb: This page may not contain {SCHEMA_LABELS[run['schema']]} "
                       f"data. Try another schema (this one is best for {BEST_FOR[run['schema']]}).")
        model = f" · {literal_markdown(stats.model_name)}" if stats and stats.model_name else ""
        st.caption(f"{filled} of {len(output)} fields filled · {run['elapsed']:.1f} s · "
                   f"{BACKEND_LABELS[run['backend']]}{model}")
        st.link_button(f"Source: {literal_markdown(short_url(run['url']))}", run["url"],
                       type="tertiary", icon=":material/open_in_new:", help="Open the source page")
        if not mostly_empty(run):
            render_highlights(run["schema"], output)
        if stats:
            render_timing(stats, run["backend"])
        fields_tab, json_tab, code_tab = st.tabs(
            [":material/table: Fields", ":material/data_object: JSON", ":material/code: Use in code"])
        with fields_tab:
            render_tables(output)
            if any(cell(value) == EMPTY for value in output.values()):
                st.caption(EMPTY_LEGEND)
        with json_tab:
            st.code(run["json"], language="json", wrap_lines=True)
        with code_tab:
            st.caption("Same extraction from an MCP client:")
            st.code(mcp_call_json(*settings[:3], fields=run.get("fields")), language="json",
                    wrap_lines=True)
            st.caption("Or from Python:")
            st.code(python_snippet(*settings[:3], fields=run.get("fields")), language="python",
                    wrap_lines=True)


def comparison_json(comparison: dict[str, Any]) -> str:
    url, schema = comparison["settings"][:2]
    results = {
        side["backend"]: side["run"]["output"] if side["run"] else {"error": side["error_text"]}
        for side in comparison["sides"]
    }
    return json.dumps({"url": url, "schema": schema, "results": results}, indent=2,
                      ensure_ascii=False)


def render_side(side: dict[str, Any]) -> None:
    """One model's half of a comparison: outcome, speed and cost."""
    name = side["backend"]
    run, error = side["run"], side["error"]
    with st.container(border=True, key=f"side_{name}"):
        st.markdown(f"**{BACKEND_LABELS[name]}**")
        if error:
            st.badge("Failed", icon=":material/error:", color="red")
            render_error(error, key=f"side_{name}")
            return
        stats: ExtractionStats | None = run.get("stats")
        if mostly_empty(run):
            st.badge("Mostly empty", icon=":material/warning:", color="orange",
                     help=MOSTLY_EMPTY_HELP)
        elif stats and stats.retries:
            noun = "retry" if stats.retries == 1 else "retries"
            st.badge(f"Self-repaired · {stats.retries} {noun}", icon=":material/autorenew:",
                     color="violet")
        else:
            st.badge("Passed on first try", icon=":material/check:", color="gray")
        output = run["output"]
        filled = sum(cell(value) != EMPTY for value in output.values())
        model = f" · {literal_markdown(stats.model_name)}" if stats and stats.model_name else ""
        st.caption(f"{filled} of {len(output)} fields · {run['elapsed']:.1f} s{model}")
        if stats:
            st.html(timing_bar_html(timing_segments(stats), compact=True))
            st.caption(timing_summary(stats, short_backend(name)))


def render_comparison(comparison: dict[str, Any]) -> None:
    """Two models' answers to the same page, side by side, and where they agree."""
    with st.container(key="result_body"):  # the stale style greys everything after the warning
        draw_comparison(comparison)


def draw_comparison(comparison: dict[str, Any]) -> None:
    settings = comparison["settings"]
    first, second = comparison["sides"]
    if changes := changed_settings(settings, run_settings()):
        st.warning(STALE_TEMPLATE.format(changes=join_words(changes)), icon=":material/history:")
    runs = [side["run"] for side in (first, second)]
    labels = (short_backend(first["backend"]), short_backend(second["backend"]))
    rows = compare_rows(*(run["output"] if run else None for run in runs), labels)
    if all(runs):
        same, filled = agreement(rows)
        if not filled:
            st.badge("Neither model found any of the fields", icon=":material/warning:",
                     color="orange", help=MOSTLY_EMPTY_HELP)
        else:
            st.badge(f"Agree on {same} of {filled} filled fields",
                     icon=":material/compare_arrows:",
                     color="green" if same == filled else "orange",
                     help="Values count as the same when they match after ignoring case, "
                          "spacing and number formatting such as 63 vs 63.00 or 1,200 vs "
                          "1200. A different currency symbol still counts as different.")
        if note := speed_note(runs, labels):
            st.caption(f":material/speed: {note}")
    st.link_button(f"Source: {literal_markdown(short_url(settings[0]))}", settings[0],
                   type="tertiary", icon=":material/open_in_new:", help="Open the source page")
    for column, side in zip(st.columns(2), (first, second)):
        with column:
            render_side(side)
    if any(runs):
        st.markdown("**Field by field**")
        marks = {"Same": "✓ Same", "Different": "✕ Different"}
        shown = [{**row, "Agreement": marks.get(row["Agreement"], row["Agreement"])}
                 for row in rows]
        st.dataframe(shown, hide_index=True,
                     column_config={"Field": st.column_config.TextColumn(width="small")})
    tabs = st.tabs([f":material/data_object: {label} JSON" for label in labels])
    for tab, run, side in zip(tabs, runs, (first, second)):
        with tab:
            if run:
                st.code(run["json"], language="json", wrap_lines=True)
            else:
                st.caption(f"No result: {side['error'].message}")


def current_error() -> bool:
    """An extraction error is shown only while the page, schema and model are unchanged."""
    state = st.session_state
    error = state.get("last_error")
    if error and error["settings"] != current_settings():
        state.pop("last_error")
        return False
    return bool(error)


def render_result_card(running: bool) -> None:
    state = st.session_state
    last_run: dict[str, Any] | None = state.get(RUN_KEY)
    with st.container(border=True, key="card_result"):
        with st.container(horizontal=True, horizontal_alignment="distribute",
                          vertical_alignment="center"):
            st.markdown("#### Result", anchors=False)
            comparison = state.get(COMPARE_KEY) if state.get("compare") else None
            if comparison and not running:
                st.download_button(
                    "Download JSON", data=comparison_json(comparison),
                    file_name=download_name("compare", comparison["settings"][0],
                                            comparison["finished_at"]),
                    mime="application/json", icon=":material/download:", type="tertiary",
                    on_click="ignore",
                )
            elif last_run and not running and not state.get("compare"):
                st.download_button(
                    "Download JSON", data=last_run["json"],
                    file_name=download_name(last_run["schema"], last_run["url"],
                                            last_run.get("finished_at") or datetime.now()),
                    mime="application/json", icon=":material/download:", type="tertiary",
                    on_click="ignore",
                )
        if running:
            run_extraction()
        elif state.get("compare"):
            if comparison := state.get(COMPARE_KEY):
                render_comparison(comparison)
            else:
                st.caption(COMPARE_LEAD)
                render_empty(state.schema, state.backend, second_model())
        elif current_error():
            render_error(state.last_error["view"])
        elif last_run:
            render_result(last_run)
        else:
            render_empty(state.schema, state.backend)
        with st.expander("How it works and what is sent where", icon=":material/info:"):
            st.markdown(
                "1. **Fetch:** Playwright loads the page and keeps its visible text.\n"
                "2. **Extract:** the model fills in the schema you chose.\n"
                "3. **Validate:** Pydantic checks types and required fields.\n"
                "4. **Repair:** if the answer is empty or invalid, a `ModelRetry` sends the "
                "reason back to the model, up to 3 times.\n\n"
                "Ollama runs on this machine; hosted models receive the page text. Page and "
                "model text is shown as plain text, never as HTML."
            )


def show_toasts() -> None:
    """Only for changes made elsewhere on the page; results speak for themselves in the card."""
    if label := st.session_state.pop("schema_switched", None):
        st.toast(f"Sample loaded. Switched to {label} to match it.",
                 icon=":material/swap_horiz:")


# ---------- page ----------

st.set_page_config(page_title="Schema Extractor", page_icon=":material/data_object:", layout="wide")
try:
    DEMO = public_demo.demo_config()
except ValueError as exc:
    st.error(f"Public demo settings: {exc}", icon=":material/settings:")
    st.stop()
# A public demo whose site list leaves out Apple starts on its first sample instead.
START = ((SAMPLE_URL, "earnings") if not DEMO or public_demo.host_allowed(SAMPLE_URL, DEMO.hosts)
         else next(iter(samples().values()), ("", "earnings")))
st.session_state.setdefault("url", START[0])
st.session_state.setdefault("schema", START[1])
st.session_state.setdefault("backend", DEMO.backends[0] if DEMO else "ollama")
st.session_state.setdefault("custom_base", copy.deepcopy(CUSTOM_EXAMPLE))
st.session_state.setdefault("custom_version", 0)
st.session_state.setdefault("second_choice", "claude")
restore_from_url()
if DEMO:  # also covers a restored run, or a model taken away since it ran
    if st.session_state.backend not in DEMO.backends:
        st.session_state.backend = DEMO.backends[0]
    st.session_state.compare = False
if st.session_state.schema != "custom":
    keep_custom_edits()

pending_theme = st.session_state.pop("pending_theme", None)
if pending_theme not in THEMES:
    pending_theme = None
    st.session_state.dark_mode = st.context.theme.type == "dark"
running = bool(st.session_state.get("pending"))
mode = st.context.theme.type if st.context.theme.type in ("light", "dark") else None
stale = shown_stale()
st.html(f"<style>{page_css(mode, stale=stale, running=running)}</style>")
input_lock()(data={"lock": running}, key="input_lock")
if pending_theme:
    theme_applier()(data={"theme": pending_theme}, key="apply_theme")

render_topbar(running)
inputs_col, result_col = st.columns([5, 7], gap="large")
with inputs_col:
    input_slot = render_inputs(running)
    if running:
        st.caption(RUNNING_POINTER)
with result_col:
    render_result_card(running)
render_input_error(input_slot)
show_toasts()
