"""Turn extraction failures into a message, a hint and one next step (no Streamlit calls).

Exception text can quote the page or the model, so it is always Markdown-escaped before
it reaches a Streamlit element.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError, UnexpectedModelBehavior, UserError

from schema_extractor.extractor import DEFAULT_PAGE_TIMEOUT_MS, PageFetchError
from schema_extractor.ui_helpers import BACKEND_LABELS, BEST_FOR, SCHEMA_LABELS, literal_markdown

Action = Literal["sample", "recheck"]

REFUSED_STATUSES = {
    401: "requires a login",
    403: "blocks automated browsers",
    429: "is rate-limiting requests",
}
API_KEYS = {"claude": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}
MISSING_SCHEME = "That address needs to start with https://."
_UNRESOLVED_HOST = re.compile(r"Unable to resolve URL host '([^']+)'")


@dataclass(frozen=True)
class ErrorView:
    message: str
    hint: str | None = None
    code: str | None = None
    action: Action | None = None


def _failed(exc: BaseException) -> str:
    return f"Extraction failed: {literal_markdown(str(exc))}"


def needs_scheme(url: str) -> bool:
    """True for input like ``example.com/page`` that is missing ``http(s)://``."""
    text = url.strip()
    return bool(text) and urlparse(text).scheme.lower() not in ("http", "https") and "://" not in text


def _timeout_seconds() -> float:
    try:
        return int(os.getenv("PAGE_TIMEOUT_MS", DEFAULT_PAGE_TIMEOUT_MS)) / 1000
    except ValueError:
        return DEFAULT_PAGE_TIMEOUT_MS / 1000


def _url_error(exc: ValueError) -> ErrorView:
    text = str(exc)
    if "non-public" in text or "public IP" in text:
        return ErrorView("This address points to a private or local network, so it was refused "
                         "for safety. Use a public website.")
    if "credentials" in text:
        return ErrorView("Remove the username or password from the address, then try again.")
    if match := _UNRESOLVED_HOST.search(text):
        return ErrorView(f"Couldn't find the website {literal_markdown(match.group(1))}. "
                         "Check the spelling of the address.")
    return ErrorView(_failed(exc))


def _model_http_error(exc: ModelHTTPError, backend: str) -> ErrorView:
    if backend == "ollama" and exc.status_code == 404:
        model = os.getenv("OLLAMA_MODEL", "qwen3:8b")
        return ErrorView(_failed(exc), hint="If the model isn't installed:", code=f"ollama pull {model}")
    if backend in API_KEYS and exc.status_code in (401, 403):
        # The Google client prefers GOOGLE_API_KEY when both are set.
        key = ("`GOOGLE_API_KEY` (or `GEMINI_API_KEY`)" if backend == "gemini"
               else f"`{API_KEYS[backend]}`")
        return ErrorView(_failed(exc), hint=f"Check {key} in `.env`, then restart the app.")
    return ErrorView(_failed(exc))


def describe_error(exc: BaseException, backend: str, schema: str) -> ErrorView:
    """A user-facing explanation of why the extraction failed and what to do next."""
    # A model API error without an HTTP status means no response arrived at all.
    if isinstance(exc, ModelHTTPError):
        return _model_http_error(exc, backend)
    if isinstance(exc, ModelAPIError):
        if backend == "ollama":
            return ErrorView(
                "Could not reach Ollama. Start it with `ollama serve` in a separate terminal "
                "(or check `OLLAMA_BASE_URL`), then try again.",
                code="ollama serve",
                action="recheck",
            )
        return ErrorView(f"Could not reach {BACKEND_LABELS[backend]}. "
                         "Check your network connection, then try again.")
    if isinstance(exc, PageFetchError):
        if exc.status in REFUSED_STATUSES:
            return ErrorView(
                f"This site {REFUSED_STATUSES[exc.status]} (HTTP {exc.status}), so the page "
                "could not be loaded. Try another public page.",
                hint="Wait a minute, then try again." if exc.status == 429 else None,
                action="sample",
            )
        return ErrorView(_failed(exc), hint="Check that the address opens in your browser.")
    if isinstance(exc, TimeoutError):
        return ErrorView(
            f"The page didn't finish loading within {_timeout_seconds():.0f} s.",
            hint="Try again, or raise `PAGE_TIMEOUT_MS` in `.env` for slow sites.",
        )
    if isinstance(exc, UnexpectedModelBehavior) and "Exceeded maximum" in str(exc):
        label = SCHEMA_LABELS.get(schema, schema)
        if schema == "custom":
            hint = ("The page may not hold your required fields. Make fewer fields required, "
                    "describe them more precisely, or try a hosted model.")
        else:
            hint = (f"This page may not contain that kind of data. Try another schema (best for "
                    f"{BEST_FOR.get(schema, 'its page type')}) or a hosted model.")
        return ErrorView(
            "Self-repair gave up after 3 retries: the model's answers never passed validation "
            f"for {label}.",
            hint=hint,
        )
    if isinstance(exc, UserError) and "API_KEY" in str(exc) and backend in API_KEYS:
        return ErrorView(
            f"{BACKEND_LABELS[backend].split(' (')[0]} needs an API key. Add `{API_KEYS[backend]}` "
            "to `.env`, restart the app, then press **Extract structured data** again."
        )
    if isinstance(exc, ValueError):
        return _url_error(exc)
    return ErrorView(_failed(exc))
