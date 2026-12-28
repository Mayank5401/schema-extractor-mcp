"""Pure formatting helpers for the Streamlit demo (no Streamlit calls, easy to test)."""
from __future__ import annotations

import json
import re
import secrets
import threading
import urllib.request
from collections import OrderedDict
from datetime import datetime
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin
from urllib.parse import urlparse

from pydantic import BaseModel

from schema_extractor.stats import EMPTY_RETRY, KEY_FIELDS_RETRY_PREFIX, ExtractionStats

ACRONYMS = {"eps": "EPS", "url": "URL"}
PLAIN_TYPES: dict[Any, str] = {str: "Text", bool: "Yes / No", int: "Number", float: "Number"}
EMPTY = "—"
# Every ASCII punctuation mark CommonMark can escape, plus Streamlit's ":" and "$" directives.
MARKDOWN_SPECIALS = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~:$&\"'=])")


def type_label(annotation: Any) -> str:
    """Describe a field annotation in plain language, e.g. ``str | None`` -> ``Text``."""
    origin = get_origin(annotation)
    if origin is Annotated:  # constraints such as "not blank" don't change the type
        return type_label(get_args(annotation)[0])
    args = [arg for arg in get_args(annotation) if arg is not type(None)]
    if origin is list and args:
        return f"List of {type_label(args[0])}"
    if origin in (Union, UnionType) and args:
        return type_label(args[0])
    return PLAIN_TYPES.get(annotation, getattr(annotation, "__name__", str(annotation)))


def nested_model(annotation: Any) -> type[BaseModel] | None:
    """Return the model inside ``list[Model]`` (or ``Model``), if any."""
    if get_origin(annotation) is list:
        annotation = get_args(annotation)[0]
    is_model = isinstance(annotation, type) and issubclass(annotation, BaseModel)
    return annotation if is_model else None


def schema_fields(model: type[BaseModel], prefix: str = "") -> list[dict[str, Any]]:
    """Flatten a schema into rows; list items appear as ``items[].title``."""
    rows: list[dict[str, Any]] = []
    for name, field in model.model_fields.items():
        rows.append({
            "Field": prefix + name,
            "Type": type_label(field.annotation),
            "Required": field.is_required(),
            "Description": field.description or EMPTY,
        })
        if child := nested_model(field.annotation):
            marker = "[]." if get_origin(field.annotation) is list else "."
            rows.extend(schema_fields(child, prefix + name + marker))
    return rows


def cell(value: Any) -> str:
    """Render any extracted value as plain text (never HTML)."""
    if value is None or value == "" or value == []:
        return EMPTY
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict) or is_record_list(value):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return ", ".join(cell(item) for item in value)
    return str(value)


def literal_markdown(text: str) -> str:
    """Escape untrusted text for widgets that always parse Markdown (e.g. st.metric)."""
    return MARKDOWN_SPECIALS.sub(r"\\\1", " ".join(text.split()))


def is_record_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def field_label(name: str) -> str:
    """Turn a schema key into a readable label, e.g. ``diluted_eps`` -> ``Diluted EPS``."""
    words = [ACRONYMS.get(word, word) for word in name.split("_")]
    return " ".join([words[0][:1].upper() + words[0][1:], *words[1:]])


def seconds_text(seconds: float | None) -> str:
    """Format a duration: milliseconds under a tenth of a second, else seconds."""
    if seconds is None:
        return EMPTY
    return f"{seconds * 1000:.0f} ms" if seconds < 0.1 else f"{seconds:.1f} s"


def tokens_text(count: int) -> str:
    return f"{count / 1000:.1f}k" if count >= 1000 else str(count)


def _plural(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else plural or word + 's'}"


def timing_summary(stats: ExtractionStats, model_label: str) -> str:
    """One line on where the time went, e.g. ``Page load 2.2 s · Claude 12.9 s · …``.

    The numbers match the timing bar above it: setup counts as page load, and validation
    as model time. The timing breakdown table lists each step on its own.
    """
    known = [call.seconds for call in stats.model_calls if call.seconds is not None]
    model_time = seconds_text(sum(known) + stats.other_seconds) if known else EMPTY
    parts = [
        f"Page load {seconds_text(stats.setup_seconds + stats.fetch_seconds)}",
        f"{model_label} {model_time}",
        _plural(len(stats.model_calls), "call"),
    ]
    if stats.input_tokens or stats.output_tokens:
        parts.append(
            f"{tokens_text(stats.input_tokens)} in / {tokens_text(stats.output_tokens)} "
            "out tokens"
        )
    parts.append(_plural(stats.retries, "retry", "retries") if stats.retries else "no retries")
    return " · ".join(parts)


def timing_rows(stats: ExtractionStats, model_label: str) -> list[dict[str, str]]:
    """Rows for the timing table; the times add up to the run's total."""
    total = stats.total_seconds

    def row(stage: str, step: str, seconds: float | None, details: str = "") -> dict[str, str]:
        share = EMPTY if seconds is None or total <= 0 else f"{seconds / total:.0%}"
        return {"Stage": stage, "Step": step, "Time": seconds_text(seconds),
                "Share": share, "Details": details}

    rows = [row("Setup", "Model client and agent", stats.setup_seconds)]
    rows += [row("Page fetch", step, seconds) for step, seconds in stats.fetch_steps.items()]
    unaccounted = stats.fetch_seconds - sum(stats.fetch_steps.values())
    if not stats.fetch_steps:
        rows.append(row("Page fetch", "Fetch page", stats.fetch_seconds))
    elif unaccounted >= 0.05:
        rows.append(row("Page fetch", "Other (URL check, cleanup)", unaccounted))

    for number, call in enumerate(stats.model_calls, start=1):
        details = f"{tokens_text(call.input_tokens)} in / {tokens_text(call.output_tokens)} out tokens"
        if call.retry_reason:
            details = f"Retried because: {call.retry_reason} · {details}"
        step = f"Call {number}" + (" (retry)" if call.retry_reason else "")
        rows.append(row(model_label, step, call.seconds, details))

    rows.append(row("Validation", "Pydantic validation and agent overhead", stats.other_seconds))
    rows.append(row("Total", "", total))
    return rows


def short_url(url: str, limit: int = 48) -> str:
    """Return ``host/path`` cut to ``limit`` characters for a compact link label."""
    parts = urlparse(url)
    text = parts.netloc + parts.path
    return text if len(text) <= limit else text[: limit - 1] + "…"


class RunStore:
    """The last few results, kept in memory so a page reload can bring them back.

    Switching between light and dark mode reloads the page, which starts a new Streamlit
    session. The URL carries a random run id, and the new session restores that run.
    Results are never written to disk and the oldest are dropped past `capacity`.
    """

    def __init__(self, capacity: int = 32) -> None:
        self.capacity = capacity
        self._runs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, run: dict[str, Any]) -> str:
        run_id = secrets.token_urlsafe(9)
        with self._lock:
            self._runs[run_id] = run
            while len(self._runs) > self.capacity:
                self._runs.popitem(last=False)
        return run_id

    def get(self, run_id: str | None) -> dict[str, Any] | None:
        if not run_id:
            return None
        with self._lock:
            return self._runs.get(run_id)


BACKEND_LABELS = {
    "ollama": "Ollama (local)",
    "claude": "Claude (hosted)",
    "gemini": "Gemini (hosted)",
}
MODEL_OPTION_LABELS = {
    "ollama": "Ollama (local, free)",
    "claude": "Claude (hosted, paid)",
    "gemini": "Gemini (hosted, paid)",
}
SCHEMA_LABELS = {
    "news": "News headlines",
    "product": "Product details",
    "investor_release": "Press release",
    "earnings": "Earnings report",
    "financial_table": "Financial table",
    "custom": "Custom fields",
}
BEST_FOR = {
    "news": "a newsroom or blog listing",
    "product": "a single product page",
    "investor_release": "one press release",
    "earnings": "a quarterly results release",
    "financial_table": "a page with one financial table",
    "custom": "any page, with fields you define",
}
SETTING_NAMES = ("page", "schema", "model", "fields", "second model")


def short_backend(backend: str) -> str:
    """``Claude (hosted)`` -> ``Claude``."""
    return BACKEND_LABELS[backend].split(" (")[0]


def changed_settings(ran_with: tuple[str, ...], current: tuple[str, ...]) -> list[str]:
    """Which of page, schema, model and custom fields differ between a result and now."""
    changes = [name for name, old, new in zip(SETTING_NAMES, ran_with, current) if old != new]
    # A different schema already says the fields differ.
    return [name for name in changes if not (name == "fields" and "schema" in changes)]


def join_words(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 2 else words)


def short_reason(reason: str | None) -> str:
    """A retry reason in a few plain words, e.g. "revenue and diluted EPS came back empty".

    The full text stays in the timing breakdown; this is for the one-line explanation.
    """
    text = (reason or "").strip().rstrip("…").strip()
    if not text:
        return "it failed validation"
    if text.startswith(KEY_FIELDS_RETRY_PREFIX):
        names = text[len(KEY_FIELDS_RETRY_PREFIX):].split(".")[0]
        labels = [field_label(name.strip()) for name in names.split(",") if name.strip()]
        return f"{join_words(labels)} came back empty"
    if text.startswith(EMPTY_RETRY.split(".")[0]):
        return "the answer was empty"
    if "Invalid JSON" in text:
        return "the answer wasn't valid JSON"
    if text.startswith("Failed validation, "):
        detail = text[len("Failed validation, "):]
        location, _, message = detail.partition(": ")
        if message:
            name = field_label(location.split(".")[0])
            return f"{name}: {message[:1].lower()}{message[1:]}".rstrip(".")
        return detail.rstrip(".")
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0].rstrip(".")


def repair_story(stats: ExtractionStats) -> str | None:
    """Markdown telling what self-repair did, one short sentence per rejected call."""
    calls = stats.model_calls
    if len(calls) < 2:
        return None
    sentences = []
    for number, call in enumerate(calls[1:], start=1):
        reason = literal_markdown(short_reason(call.retry_reason))
        sentences.append(f"Call {number} was rejected: {reason}.")
    last = len(calls)
    if len(calls) == 2:
        ending = "The reason went back to the model, and call 2 passed validation."
    else:
        ending = f"Each reason went back to the model. Call {last} passed validation."
    return "**Self-repair kicked in.** " + " ".join(sentences) + " " + ending


def mcp_call_json(url: str, schema: str, backend: str,
                  fields: list[dict[str, Any]] | None = None) -> str:
    """The MCP tool call that repeats this extraction."""
    if fields is not None:
        call = {"tool": "extract_custom",
                "arguments": {"url": url, "fields": fields, "backend": backend}}
    else:
        call = {"tool": "extract_structured",
                "arguments": {"url": url, "schema": schema, "backend": backend}}
    return json.dumps(call, indent=2, ensure_ascii=False)


def python_snippet(url: str, schema: str, backend: str,
                   fields: list[dict[str, Any]] | None = None) -> str:
    """Python that repeats this extraction (values inserted as JSON literals)."""
    if fields is not None:
        spec = "[\n" + "".join(f"    {field!r},\n" for field in fields) + "]"  # Python literals
        return (
            "import asyncio\n\n"
            "from schema_extractor.custom import build_model\n"
            "from schema_extractor.extractor import extract\n\n"
            f"schema = build_model({spec})\n"
            f"result = asyncio.run(extract({json.dumps(url)}, schema=schema, "
            f"backend={json.dumps(backend)}))\n"
            "print(result.model_dump_json(indent=2))"
        )
    return (
        "import asyncio\n\n"
        "from schema_extractor.extractor import extract\n\n"
        f"result = asyncio.run(extract({json.dumps(url)}, schema={json.dumps(schema)}, "
        f"backend={json.dumps(backend)}))\n"
        "print(result.model_dump_json(indent=2))"
    )


def mcp_client_config(backend: str) -> str:
    """mcpServers entry for Claude Desktop / Cursor; keys stay in the project's .env."""
    config = {"mcpServers": {"schema-extractor": {
        "command": "/path/to/schema-extractor-mcp/.venv/bin/python",
        "args": ["-m", "schema_extractor.server"],
        "env": {"MODEL_BACKEND": backend},
    }}}
    return json.dumps(config, indent=2)


def download_name(schema: str, url: str, finished_at: datetime) -> str:
    """e.g. ``earnings-www.apple.com-20261224-221530.json``."""
    host = re.sub(r"[^A-Za-z0-9.-]+", "-", urlparse(url).hostname or "page").strip("-") or "page"
    return f"{schema}-{host}-{finished_at:%Y%m%d-%H%M%S}.json"


def ollama_status(base_url: str, model: str, timeout: float = 0.5) -> str:
    """'ok', 'missing_model' or 'down', from Ollama's model list. Sends no prompt or page."""
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/models", timeout=timeout) as response:
            payload = json.load(response)
    except Exception:  # any failure to reach or parse the server just means "not ready"
        return "down"
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return "down"  # answered, but not like Ollama's OpenAI-compatible API
    installed = {item.get("id") for item in items
                 if isinstance(item, dict) and isinstance(item.get("id"), str)}
    return "ok" if model in installed or f"{model}:latest" in installed else "missing_model"

