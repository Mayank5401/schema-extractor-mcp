"""Local Streamlit interface for trying the schema extractor."""
from __future__ import annotations

import asyncio
import time
from typing import Any

import streamlit as st
from pydantic import BaseModel
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError

from schema_extractor.extractor import PageFetchError, extract_with_stats
from schema_extractor.schemas import SCHEMAS
from schema_extractor.stats import ExtractionStats
from schema_extractor.ui_helpers import (
    EMPTY,
    cell,
    field_label,
    is_record_list,
    literal_markdown,
    schema_fields,
    short_url,
    timing_rows,
    timing_summary,
)

SAMPLE_URL = "https://www.apple.com/newsroom/2025/01/apple-reports-first-quarter-results/"
# Public earnings releases with verified golden values (see evals/dataset.py). Only pages
# that allow automated browsers belong here; NVIDIA's investor site answers HTTP 403.
SAMPLES = {
    "Apple Q1 FY25": SAMPLE_URL,
    "Apple Q4 FY25": "https://www.apple.com/newsroom/2025/10/apple-reports-fourth-quarter-results/",
}
# Statuses that mean the site refused this client rather than the page being missing.
REFUSED_STATUSES = {
    401: "requires a login",
    403: "blocks automated browsers",
    429: "is rate-limiting requests",
}
BACKEND_LABELS = {
    "ollama": "Ollama (local)",
    "claude": "Claude (hosted)",
    "gemini": "Gemini (hosted)",
}
# Headline fields shown as large tiles above the full result table.
HIGHLIGHTS = {
    "earnings": ("revenue", "net_income", "diluted_eps"),
    "product": ("price", "currency", "in_stock"),
}
RUN_KEY = "last_run"


def error_message(exc: Exception, backend: str) -> str:
    """Return a user-facing message for a failed extraction."""
    # A model API error without an HTTP status means no response arrived at all.
    if isinstance(exc, ModelAPIError) and not isinstance(exc, ModelHTTPError):
        if backend == "ollama":
            return (
                "Could not reach Ollama. Start it with `ollama serve` in a separate "
                "terminal (or check `OLLAMA_BASE_URL`), then try again."
            )
        return (
            f"Could not reach {BACKEND_LABELS[backend]}. "
            "Check your network connection, then try again."
        )
    if isinstance(exc, PageFetchError) and exc.status in REFUSED_STATUSES:
        return (
            f"This site {REFUSED_STATUSES[exc.status]} (HTTP {exc.status}), so the page "
            "could not be loaded. Try another public page."
        )
    return f"Extraction failed: {exc}"


def step_header(number: int, title: str, hint: str) -> None:
    st.markdown(f"##### :violet-badge[Step {number}] {title}", anchors=False)
    st.caption(hint)


def use_sample() -> None:
    """Copy the picked sample into the URL box; samples are earnings releases."""
    if picked := st.session_state.sample:
        st.session_state.url = SAMPLES[picked]
        st.session_state.schema = "earnings"
    st.session_state.sample = None


def render_hero() -> None:
    st.badge("Self-repairing extraction agent", icon=":material/auto_fix_high:", color="violet")
    st.title("Schema Extractor", anchor=False)
    st.markdown(
        "Turn a public web page into **structured data validated by Pydantic**. If the "
        "model's answer is empty or invalid, the agent re-reads the page and tries again."
    )


def render_schema_preview(model: type[BaseModel]) -> None:
    fields = schema_fields(model)
    leaves = [row["Field"] for row in fields if not row["Type"].startswith("List of ")]
    st.caption("You'll get: " + ", ".join(leaves))
    with st.expander(f"Field reference for {model.__name__}", icon=":material/schema:"):
        st.dataframe(
            fields,
            hide_index=True,
            column_config={"Required": st.column_config.CheckboxColumn("Required")},
        )


def run_extraction(url: str, schema: str, backend: str) -> str | None:
    """Run one extraction and store it in session state; return an error message on failure."""
    # Clear first, so a run that crashes never leaves an older result looking current.
    st.session_state.pop(RUN_KEY, None)
    started_at = time.perf_counter()
    progress = st.empty()
    try:
        with progress.status(f"Extracting with {BACKEND_LABELS[backend]}…", expanded=True):
            st.caption(
                f"Loading the page, filling {SCHEMAS[schema].__name__} and validating it. "
                "Invalid answers go back to the model. Usually 10–60 s."
            )
            run = asyncio.run(extract_with_stats(url, schema=schema, backend=backend))
    except (ValueError, RuntimeError, TimeoutError) as exc:
        return error_message(exc, backend)
    finally:
        progress.empty()
    st.session_state[RUN_KEY] = {
        "url": url,
        "schema": schema,
        "backend": backend,
        "elapsed": time.perf_counter() - started_at,
        "output": run.output.model_dump(mode="json"),
        "json": run.output.model_dump_json(indent=2),
        "stats": run.stats,
    }
    return None


def render_empty_state() -> None:
    st.markdown("**:material/table_view: No data yet**", anchors=False)
    st.caption("Pick a page and press **Extract structured data**. Validated fields appear here.")


def render_how_it_works() -> None:
    with st.expander("How self-repair works", icon=":material/auto_fix_high:"):
        st.markdown(
            "1. **Fetch:** Playwright loads the page and keeps its visible text.\n"
            "2. **Extract:** the model fills in the schema you chose.\n"
            "3. **Validate:** Pydantic checks types and required fields.\n"
            "4. **Repair:** if the answer is empty or invalid, a `ModelRetry` sends the "
            "reason back to the model, up to 3 times."
        )


def render_highlights(schema: str, output: dict[str, Any]) -> None:
    names = [name for name in HIGHLIGHTS.get(schema, ()) if name in output]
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
    """Show where the run's time went; opened by default when self-repair kicked in."""
    label = BACKEND_LABELS[backend].split(" (")[0]
    st.caption(f":material/timer: {timing_summary(stats, label)}")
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


def render_result(run: dict[str, Any], is_stale: bool) -> None:
    output: dict[str, Any] = run["output"]
    filled = sum(cell(value) != EMPTY for value in output.values())
    if is_stale:
        st.warning(
            "This is your previous result. Press **Extract structured data** to run "
            "again with the current settings.",
            icon=":material/history:",
        )
    with st.container(horizontal=True, horizontal_alignment="distribute",
                      vertical_alignment="center"):
        st.badge(
            f"Validated against {SCHEMAS[run['schema']].__name__}",
            icon=":material/verified:",
            color="green",
        )
        st.download_button(
            "Download JSON",
            data=run["json"],
            file_name=f"{run['schema']}-extraction.json",
            mime="application/json",
            icon=":material/download:",
            type="tertiary",
            on_click="ignore",
        )
    st.caption(
        f"{filled} of {len(output)} fields filled · {run['elapsed']:.1f} s · "
        f"{BACKEND_LABELS[run['backend']]}"
    )
    if stats := run.get("stats"):
        render_timing(stats, run["backend"])
    st.link_button(literal_markdown(short_url(run["url"])), run["url"], type="tertiary",
                   icon=":material/open_in_new:", help="Open the source page")
    render_highlights(run["schema"], output)
    fields_tab, json_tab = st.tabs([":material/table: All fields", ":material/data_object: JSON"])
    with fields_tab:
        render_tables(output)
    with json_tab:
        st.code(run["json"], language="json")


st.set_page_config(page_title="Schema Extractor", page_icon=":material/data_object:", layout="wide")
st.session_state.setdefault("url", SAMPLE_URL)
st.session_state.setdefault("schema", "earnings")
render_hero()

inputs_col, result_col = st.columns([5, 6], gap="large")
with inputs_col:
    with st.container(border=True):
        step_header(1, "Choose a page", "Public http(s) pages only.")
        url = st.text_input("Public page URL", key="url", icon=":material/link:",
                            placeholder="https://example.com/investor-relations/results")
        st.pills("Or try an earnings release", options=list(SAMPLES), key="sample",
                 on_change=use_sample)

    with st.container(border=True):
        step_header(2, "Choose what to extract", "The schema decides which fields come back.")
        schema_col, backend_col = st.columns(2)
        schema = schema_col.selectbox(
            "Output schema",
            options=list(SCHEMAS),
            key="schema",
            format_func=lambda value: value.replace("_", " ").title(),
        )
        backend = backend_col.selectbox(
            "Model",
            options=list(BACKEND_LABELS),
            format_func=lambda value: BACKEND_LABELS[value],
            help="Ollama runs locally. Hosted model calls may incur API charges.",
        )
        render_schema_preview(SCHEMAS[schema])
        if backend == "ollama":
            st.caption(":material/computer: Runs on your own machine at no cost.")
        else:
            st.warning(f"{BACKEND_LABELS[backend]} may incur API charges. Nothing is sent "
                       "until you press **Extract structured data**.", icon=":material/payments:")

    clicked = st.button("Extract structured data", type="primary",
                        icon=":material/auto_awesome:", width="stretch",
                        help="Usually 10–60 seconds. Hosted models may incur API charges.")

with result_col, st.container(border=True):
    step_header(3, "Result", "Only data that passes Pydantic validation appears here.")
    error = None
    if clicked and not url.strip():
        error = "Enter a public page URL first."
    elif clicked:
        error = run_extraction(url.strip(), schema, backend)
    if error:
        st.error(error, icon=":material/error:")
    last_run: dict[str, Any] | None = st.session_state.get(RUN_KEY)
    if last_run:
        settings = (last_run["url"], last_run["schema"], last_run["backend"])
        render_result(last_run, is_stale=settings != (url.strip(), schema, backend))
    elif not error:
        render_empty_state()
    render_how_it_works()

st.divider()
st.caption(":material/hub: The same extractor runs as an MCP server for Claude Desktop and "
           "Cursor: `python -m schema_extractor.server` (see the README).")
