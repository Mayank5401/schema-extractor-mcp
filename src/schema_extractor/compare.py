"""Side-by-side comparison of two models' extractions of the same page."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from schema_extractor.ui_helpers import EMPTY, cell, field_label, is_record_list


FAILED = "(failed)"
# A number written as text, optionally with a currency symbol: "63", "£63.00", "1,200.5".
_NUMBER = re.compile(r"^([£$€¥₹]?)\s*(-?[\d,]*\.?\d+)$")


def _number(text: str) -> str | None:
    """``"£63.00"`` -> ``"£63"``, so formatting differences don't count as disagreement."""
    match = _NUMBER.match(text.strip())
    if not match:
        return None
    try:
        value = Decimal(match.group(2).replace(",", ""))
    except InvalidOperation:
        return None
    return f"{match.group(1)}{value.normalize():f}"


def _comparable(value: Any) -> Any:
    """A form for deciding whether two models agree on a value.

    Case, spacing and number formatting (63 vs 63.00, 1,200 vs 1200) are ignored. Lists of records are compared row by row, by
    content, so two tables with the same number of rows still differ if their cells do.
    """
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if is_record_list(value):
        return [{key: _comparable(item) for key, item in record.items()} for record in value]
    if isinstance(value, dict):
        return {key: _comparable(item) for key, item in value.items()}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if isinstance(value, str) and (number := _number(value)) is not None:
        return number
    return " ".join(cell(value).split()).casefold()


def _shown(output: dict[str, Any] | None, name: str) -> str:
    if output is None:
        return FAILED
    value = output.get(name)
    return f"{len(value)} rows" if is_record_list(value) else cell(value)


def compare_rows(first: dict[str, Any] | None, second: dict[str, Any] | None,
                 labels: tuple[str, str]) -> list[dict[str, str]]:
    """Field-by-field view of two models' outputs, with whether they agree.

    ``None`` stands for a model that failed: its column says so instead of showing the
    "not found" mark, which would blame the page.
    """
    rows = []
    for name in list(dict.fromkeys([*(first or {}), *(second or {})])):
        shown = (_shown(first, name), _shown(second, name))
        if FAILED in shown:
            failed = [label for label, text in zip(labels, shown) if text == FAILED]
            verdict = f"{' and '.join(failed)} failed"
        elif shown == (EMPTY, EMPTY):
            verdict = "Both empty"
        elif EMPTY in shown:
            verdict = f"Only {labels[1] if shown[0] == EMPTY else labels[0]}"
        else:
            same = _comparable(first.get(name)) == _comparable(second.get(name))
            verdict = "Same" if same else "Different"
        rows.append({"Field": field_label(name), labels[0]: shown[0], labels[1]: shown[1],
                     "Agreement": verdict})
    return rows


def agreement(rows: list[dict[str, str]]) -> tuple[int, int]:
    """(fields both models filled with the same value, fields at least one model filled)."""
    filled = [row for row in rows if row["Agreement"] != "Both empty"]
    return sum(row["Agreement"] == "Same" for row in filled), len(filled)


def speed_note(runs: list[dict[str, Any]], labels: tuple[str, str]) -> str | None:
    """e.g. "Claude was 3.1× faster (4.0 s vs 12.4 s)."."""
    times = [run["elapsed"] for run in runs]
    if min(times) <= 0:
        return None
    fast = times.index(min(times))
    ratio = max(times) / min(times)
    if ratio < 1.1:
        return f"Both took about {min(times):.1f} s."
    return (f"{labels[fast]} was {ratio:.1f}× faster "
            f"({times[fast]:.1f} s vs {times[1 - fast]:.1f} s).")
