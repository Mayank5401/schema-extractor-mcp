"""Pure formatting helpers for the Streamlit demo (no Streamlit calls, easy to test)."""
from __future__ import annotations

import json
import re
from types import UnionType
from typing import Any, Union, get_args, get_origin
from urllib.parse import urlparse

from pydantic import BaseModel

from schema_extractor.stats import ExtractionStats

ACRONYMS = {"eps": "EPS", "url": "URL"}
PLAIN_TYPES: dict[Any, str] = {str: "Text", bool: "Yes / No", int: "Number", float: "Number"}
EMPTY = "—"
# Every ASCII punctuation mark CommonMark can escape, plus Streamlit's ":" and "$" directives.
MARKDOWN_SPECIALS = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~:$&\"'=])")


def type_label(annotation: Any) -> str:
    """Describe a field annotation in plain language, e.g. ``str | None`` -> ``Text``."""
    origin = get_origin(annotation)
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
    """One line on where the time went, e.g. ``Page fetch 2.2 s · Claude 12.9 s · …``."""
    known = [call.seconds for call in stats.model_calls if call.seconds is not None]
    model_time = seconds_text(sum(known)) if known else EMPTY
    parts = [
        f"Page fetch {seconds_text(stats.fetch_seconds)}",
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
