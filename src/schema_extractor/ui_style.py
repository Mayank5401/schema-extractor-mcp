"""Page styling and the timing bar for the Streamlit demo (pure functions, no Streamlit calls).

Colours come in (light, dark) pairs. When the active theme is known the plain value for
that mode is emitted; on the first run of a session it is not, so every colour becomes
``light-dark(L, D)``, which the browser resolves from the theme Streamlit applies.
Contrast notes: captions #475569 / #A3ABBA clear 5.4:1 on the worst background pixel,
and white timing-bar labels clear 4.7:1 on every segment colour.
"""
from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Literal

from schema_extractor.stats import ExtractionStats

Mode = Literal["light", "dark"] | None

PALETTE: dict[str, tuple[str, str]] = {
    "page": ("#F6F7FB", "#0B0D14"),
    "glow_primary": ("rgba(79,70,229,.08)", "rgba(90,92,232,.18)"),
    "glow_secondary": ("rgba(14,165,233,.06)", "rgba(20,184,166,.08)"),
    "dots": ("rgba(15,23,42,.05)", "rgba(226,232,240,.045)"),
    "caption": ("#475569", "#A3ABBA"),
    "card": ("#FFFFFF", "#0F1117"),
    "card_edge": ("0 1px 2px rgba(15,23,42,.04)", "0 1px 0 rgba(255,255,255,.03) inset"),
    "card_shadow": ("0 10px 28px -14px rgba(30,27,75,.16)", "0 14px 36px -18px rgba(0,0,0,.70)"),
    "seg_fetch": ("#475569", "#64748B"),
    "seg_accepted": ("#4F46E5", "#5A5CE8"),
    "stale": ("#B45309", "#F59E0B"),
}
SEGMENT_COLOURS = {"rejected": "#B45309", "validation": "#0F766E"}
MIN_LABEL_SHARE = 0.12  # below this share of the bar a segment shows no text
FULL_LABEL_SHARE = 0.3  # from this share on there is room for "Call 1 ✕ 3.1 s"
MIN_SEGMENT_SHARE = 0.005


def _colour(name: str, mode: Mode) -> str:
    light, dark = PALETTE[name]
    if mode == "light":
        return light
    if mode == "dark":
        return dark
    return f"light-dark({light}, {dark})"


def page_css(mode: Mode, *, stale: bool = False, running: bool = False) -> str:
    """The app's stylesheet: page background, cards, captions, timing bar and clock.

    While a run is in progress the inputs and top bar are locked with CSS rather than
    ``disabled=``: changing a widget's parameters in the rerun that carries its new value
    makes Streamlit drop that value, so the run would silently use the previous URL.
    """
    c = {name: _colour(name, mode) for name in PALETTE}
    css = f"""
.stApp[data-testid="stApp"] {{
  background-color: {c["page"]};
  background-image:
    radial-gradient(1100px 520px at 8% -8%, {c["glow_primary"]}, transparent 60%),
    radial-gradient(900px 480px at 100% 0%, {c["glow_secondary"]}, transparent 55%),
    radial-gradient({c["dots"]} 1px, transparent 1.2px);
  background-size: auto, auto, 22px 22px;
  background-attachment: fixed;
}}
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stMainBlockContainer"] {{ max-width: 1280px; }}
.stApp .st-key-topbar [data-testid="stHeading"] h1 {{
  font-size: 2rem; line-height: 1.2; padding: 0; margin: 0; letter-spacing: -.02em;
}}
/* The keyed block sits inside a flex wrapper; growing the block itself made it 512px tall. */
.stApp [data-testid="stLayoutWrapper"]:has(> .st-key-brand) {{ flex: 1 1 32rem; min-width: 0; }}
.stApp .st-key-brand [data-testid="stMarkdownContainer"] p {{ max-width: 82ch; margin: 0; }}
.stApp .st-key-topbar {{ margin-bottom: .5rem; }}
.stApp [data-testid="stCaptionContainer"] {{ color: {c["caption"]}; opacity: 1; }}
.stApp .st-key-card_inputs, .stApp .st-key-card_result {{
  background: {c["card"]};
  box-shadow: {c["card_edge"]}, {c["card_shadow"]};
}}
.se-bar {{ display: flex; gap: 3px; height: 34px; border-radius: 9px; overflow: hidden;
  margin: .25rem 0 .35rem; }}
.se-seg {{ display: block; min-width: 8px; padding: 0 .35rem; line-height: 34px;
  text-align: center; color: #FFFFFF; font-family: inherit; font-weight: 600;
  font-size: .85rem; font-variant-numeric: tabular-nums;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  transform-origin: left;
  animation: se-grow .45s ease-out both; }}
.se-fetch {{ background: {c["seg_fetch"]}; }}
.se-accepted {{ background: {c["seg_accepted"]}; }}
.se-rejected {{ background: {SEGMENT_COLOURS["rejected"]}; }}
.se-validation {{ background: {SEGMENT_COLOURS["validation"]}; }}
.se-legend {{ display: flex; flex-wrap: wrap; gap: .25rem 1rem; font-size: .8rem;
  color: {c["caption"]}; margin: 0 0 .35rem; }}
.se-legend span {{ display: inline-flex; align-items: center; gap: .35rem; }}
.se-legend i {{ width: .7rem; height: .7rem; border-radius: 3px; display: inline-block; }}
@keyframes se-grow {{ from {{ transform: scaleX(0); }} to {{ transform: scaleX(1); }} }}
.se-clock {{ font: 700 2rem/1 ui-monospace, SFMono-Regular, Menlo, monospace;
  font-variant-numeric: tabular-nums; letter-spacing: -.02em; }}
.se-clock.se-pair {{ font-size: 1.25rem; line-height: 1.4; }}
@media (prefers-reduced-motion: reduce) {{ .se-seg {{ animation: none; }} }}
"""
    if running:
        css += """
.stApp .st-key-card_inputs, .stApp .st-key-topbar_controls { pointer-events: none; opacity: .55; }
"""
    if stale:
        css += f"""
.stApp .st-key-card_result {{ border: 1px dashed {c["stale"]}; }}
.stApp .st-key-result_body > div:not(:first-child) {{ filter: grayscale(1); }}
"""
    return css


@dataclass(frozen=True)
class Segment:
    kind: Literal["fetch", "rejected", "accepted", "validation"]
    label: str
    spoken: str
    seconds: float
    share: float
    short: str = ""  # e.g. "✕ 3.1 s" for segments too narrow for the full label


def _seconds(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms" if seconds < 0.1 else f"{seconds:.1f} s"


def _spoken(seconds: float) -> str:
    return f"{seconds * 1000:.0f} milliseconds" if seconds < 0.1 else f"{seconds:.1f} seconds"


def timing_segments(stats: ExtractionStats) -> list[Segment]:
    """The run's stages in order; every call but the last was rejected by validation.

    Setup (starting the run) is shown as part of loading the page, and validation as part
    of the accepted call: both are usually a sliver that would read as an unlabelled bar.
    The timing breakdown table still lists them separately.
    """
    timed = [(n, call.seconds) for n, call in enumerate(stats.model_calls, 1) if call.seconds]
    last = len(stats.model_calls)
    # (kind, label, short label, spoken, seconds)
    parts: list[tuple[str, str, str, str, float]] = [
        ("fetch", "Page load", "Page", "page load", stats.setup_seconds + stats.fetch_seconds),
    ]
    validation = stats.other_seconds
    for number, seconds in timed:
        accepted = number == last
        mark = "✓" if accepted else "✕"
        if accepted:
            seconds, validation = seconds + validation, 0.0
        spoken = f"call {number} {'accepted' if accepted else 'rejected'}"
        parts.append(("accepted" if accepted else "rejected", f"Call {number} {mark}", mark,
                      spoken, seconds))
    if validation:  # no timed accepted call to fold it into
        parts.append(("validation", "Validate", "", "validation", validation))

    total = sum(part[-1] for part in parts)
    if total <= 0:
        return []
    return [
        Segment(kind, f"{label} {_seconds(seconds)}", f"{spoken} {_spoken(seconds)}",
                seconds, seconds / total, f"{short} {_seconds(seconds)}".strip())
        for kind, label, short, spoken, seconds in parts
        if seconds / total >= MIN_SEGMENT_SHARE
    ]


LEGEND = {"fetch": "Page load", "rejected": "Rejected call", "accepted": "Accepted call",
          "validation": "Validation"}


def timing_bar_html(segments: list[Segment], *, compact: bool = False) -> str:
    """A proportional bar of the run's stages. Only our own numbers and words go in it.

    ``compact`` is for half-width cards: only wide segments get their short label, and
    there is no legend (the caption under the bar gives the numbers).
    """
    if not segments:
        return ""
    spans = []
    for segment in segments:
        label = html.escape(segment.label)
        if compact:
            text = segment.short if segment.share >= FULL_LABEL_SHARE else ""
        elif segment.share >= FULL_LABEL_SHARE:
            text = segment.label
        else:
            text = segment.short if segment.share >= MIN_LABEL_SHARE else ""
        spans.append(
            f'<span class="se-seg se-{segment.kind}" style="flex: {segment.share:.4f} 1 0" '
            f'title="{label}">{html.escape(text)}</span>'
        )
    description = html.escape(", ".join(segment.spoken for segment in segments).capitalize() + ".")
    bar = f'<div class="se-bar" role="img" aria-label="{description}">{"".join(spans)}</div>'
    if compact:
        return bar
    kinds = list(dict.fromkeys(segment.kind for segment in segments))
    keys = "".join(f'<span><i class="se-{kind}"></i>{LEGEND[kind]}</span>' for kind in kinds)
    return bar + f'<div class="se-legend" aria-hidden="true">{keys}</div>'
