"""Settings and limits for running the demo UI as a public website.

Off unless ``PUBLIC_DEMO`` is set. A public demo runs on the site owner's API key, so it
offers only the configured models, reads only the listed sites, and caps runs per visitor
session and per day. The caps are kept in memory: restarting the app resets them, so keep
a spending limit with the model provider as well.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

BACKENDS = ("ollama", "claude", "gemini")
# The sample pages: they allow automated browsers and hold data for the built-in schemas.
DEFAULT_HOSTS = ("www.apple.com", "news.ycombinator.com", "scrapeme.live", "books.toscrape.com")
DEFAULT_SESSION_RUNS = 10
DEFAULT_DAILY_RUNS = 200
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"", "0", "false", "no", "off"}


@dataclass(frozen=True)
class DemoConfig:
    backends: tuple[str, ...]
    hosts: tuple[str, ...]  # empty: any public page
    session_runs: int
    daily_runs: int
    source_url: str = ""


def _flag(name: str) -> bool:
    value = os.getenv(name, "").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ValueError(f"{name} must be one of: 1, true, yes, on, 0, false, no, off")


def _items(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    items = tuple(dict.fromkeys(part.strip().lower() for part in raw.split(",") if part.strip()))
    return items or default


def _count(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise ValueError(f"{name} must be a whole number of at least 1")
    return value


def demo_config() -> DemoConfig | None:
    """The public demo settings, or None when PUBLIC_DEMO is off."""
    if not _flag("PUBLIC_DEMO"):
        return None
    backends = _items("PUBLIC_DEMO_BACKENDS", ("gemini",))
    unknown = [name for name in backends if name not in BACKENDS]
    if unknown:
        raise ValueError(f"PUBLIC_DEMO_BACKENDS: unknown model {unknown[0]!r}. "
                         f"Use any of: {', '.join(BACKENDS)}")
    hosts = _items("PUBLIC_DEMO_HOSTS", DEFAULT_HOSTS)
    return DemoConfig(
        backends=backends,
        hosts=() if "*" in hosts else hosts,
        session_runs=_count("PUBLIC_DEMO_SESSION_RUNS", DEFAULT_SESSION_RUNS),
        daily_runs=_count("PUBLIC_DEMO_DAILY_RUNS", DEFAULT_DAILY_RUNS),
        source_url=os.getenv("PUBLIC_DEMO_SOURCE_URL", "").strip(),
    )


def host_allowed(url: str, hosts: tuple[str, ...]) -> bool:
    """Whether the demo may read ``url``: its host is listed exactly (or any host is allowed).

    The fetcher separately keeps every connection the browser makes on public addresses,
    and refuses a page that redirected to a host off this list.
    """
    if not hosts:
        return True
    try:
        host = (urlsplit(url.strip()).hostname or "").rstrip(".")
    except ValueError:
        return False
    return host in hosts


@dataclass
class DailyBudget:
    """Runs left today for the whole site, shared by every visitor (thread-safe)."""

    limit: int
    _day: date = field(default_factory=date.today)
    _used: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _roll(self) -> None:
        today = date.today()
        if today != self._day:
            self._day, self._used = today, 0

    def take(self) -> bool:
        """Use one run if any are left today."""
        with self._lock:
            self._roll()
            if self._used >= self.limit:
                return False
            self._used += 1
            return True

    def remaining(self) -> int:
        with self._lock:
            self._roll()
            return max(self.limit - self._used, 0)


_budgets: dict[int, DailyBudget] = {}
_budgets_lock = threading.Lock()


def daily_budget(limit: int) -> DailyBudget:
    """The site-wide budget for this process.

    Kept in this module rather than a Streamlit cache, which any visitor can clear.
    """
    with _budgets_lock:
        return _budgets.setdefault(limit, DailyBudget(limit))
