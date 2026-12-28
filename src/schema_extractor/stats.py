"""Timing and token statistics for one extraction run.

The extractor records how long each page-fetch step took, and reads each model call's
duration, token usage and retry reason from the Pydantic AI message history.
"""
from __future__ import annotations

import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse

MAX_REASON_CHARS = 200
# What self-repair tells the model. Kept here so the UI can summarise each reason in a
# few words (ui_helpers.short_reason) without matching free-form text.
EMPTY_RETRY = (
    "The extraction came back empty. Re-inspect the HTML, locate the repeating elements "
    "that actually hold the data, and extract them again."
)
KEY_FIELDS_RETRY_PREFIX = "These key fields came back empty: "


def key_fields_retry(missing: list[str]) -> str:
    return (
        f"{KEY_FIELDS_RETRY_PREFIX}{', '.join(missing)}. Look through the visible text and "
        "tables again and fill any that are on the page. If the page really does not "
        "contain them, return null for them again."
    )

# Fetch-step timings for the extraction running in the current task, or None when the
# caller is not collecting them (e.g. the news-selector tool).
_fetch_steps: ContextVar[dict[str, float] | None] = ContextVar("fetch_steps", default=None)


@contextmanager
def collecting_fetch_steps() -> Iterator[dict[str, float]]:
    """Collect fetch-step timings in the current task until the block exits."""
    steps: dict[str, float] = {}
    token = _fetch_steps.set(steps)
    try:
        yield steps
    finally:
        _fetch_steps.reset(token)


def mark_step(step: str, started: float) -> float:
    """Record `step` as having run since `started`, if collecting; return the current time."""
    now = time.perf_counter()
    steps = _fetch_steps.get()
    if steps is not None:
        steps[step] = steps.get(step, 0.0) + now - started
    return now


@dataclass(frozen=True)
class ModelCall:
    """One request to the model and its response."""

    seconds: float | None
    input_tokens: int
    output_tokens: int
    retry_reason: str | None = None
    """Why the previous answer was rejected, if this call is a retry."""


@dataclass(frozen=True)
class ExtractionStats:
    """Where the time went in one extraction."""

    model_name: str | None
    setup_seconds: float
    """Creating the model client and agent, and configuring tracing on first use."""
    fetch_steps: dict[str, float]
    fetch_seconds: float
    agent_seconds: float
    total_seconds: float
    model_calls: tuple[ModelCall, ...]

    @property
    def retries(self) -> int:
        return max(len(self.model_calls) - 1, 0)

    @property
    def model_seconds(self) -> float:
        return sum(call.seconds or 0.0 for call in self.model_calls)

    @property
    def other_seconds(self) -> float:
        """Agent time not spent waiting on the model: validation and framework work."""
        return max(self.agent_seconds - self.model_seconds, 0.0)

    @property
    def input_tokens(self) -> int:
        return sum(call.input_tokens for call in self.model_calls)

    @property
    def output_tokens(self) -> int:
        return sum(call.output_tokens for call in self.model_calls)


@dataclass(frozen=True)
class ExtractionRun:
    """A validated extraction and the statistics of the run that produced it."""

    output: BaseModel
    stats: ExtractionStats


def _truncate(text: str) -> str:
    """Collapse whitespace and cut long text at a word boundary, ending with "…"."""
    text = " ".join(text.split())
    if len(text) <= MAX_REASON_CHARS:
        return text
    cut = text[: MAX_REASON_CHARS - 1]
    # Cut at a space only when it is near the limit, so a long URL or path keeps its text.
    if cut.rfind(" ") > MAX_REASON_CHARS // 2:
        cut = cut.rsplit(" ", 1)[0]
    return (cut.rstrip(" .,;:") or cut) + "…"


def retry_reason(content: Any) -> str:
    """Summarise why an answer was rejected: a ModelRetry message or validation errors."""
    if isinstance(content, str):
        return _truncate(content)
    errors = [error for error in content if isinstance(error, dict)] if content else []
    if not errors:
        return _truncate(str(content))
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = first.get("msg", "invalid value")
    detail = f"{location}: {message}" if location else message
    more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
    return _truncate(f"Failed validation, {detail}{more}")


def _rejections(request: ModelRequest) -> list[str]:
    """Reasons in `request` that tell the model its previous answer was rejected."""
    reasons = []
    for part in request.parts:
        retried_tool = part.part_kind == "tool-return" and getattr(part, "outcome", None) == "retried"
        if retried_tool or part.part_kind in ("retry-prompt", "retry-feedback"):
            reasons.append(retry_reason(part.content))
    return reasons


def _call_seconds(response: ModelResponse) -> float | None:
    """The model's own duration for this response, plus any failed attempts before it.

    Pydantic AI added these fields in 2.55; on older versions the time is unknown (None).
    """
    duration = getattr(response, "duration", None)
    if duration is None:
        return None
    failed = sum(
        (attempt.duration.total_seconds()
         for attempt in getattr(response, "failed_attempts", None) or ()),
        0.0,
    )
    return duration.total_seconds() + failed


def model_calls(messages: Iterable[ModelMessage]) -> tuple[ModelCall, ...]:
    """Read every model call from a run's message history, in order."""
    calls: list[ModelCall] = []
    pending: list[str] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            pending.extend(_rejections(message))
        elif isinstance(message, ModelResponse):
            calls.append(
                ModelCall(
                    seconds=_call_seconds(message),
                    input_tokens=message.usage.input_tokens or 0,
                    output_tokens=message.usage.output_tokens or 0,
                    retry_reason="; ".join(pending) or None,
                )
            )
            pending = []
    return tuple(calls)


def model_name(messages: Sequence[ModelMessage]) -> str | None:
    """The name the provider reported for the model that answered last."""
    for message in reversed(messages):
        if isinstance(message, ModelResponse) and message.model_name:
            return message.model_name
    return None
