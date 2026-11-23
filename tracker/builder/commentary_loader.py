"""Load, validate, and render YAML commentary & global macro events from content/."""

from __future__ import annotations

import bisect
import datetime as dt
import math
import re
from pathlib import Path
from typing import Any

import yaml

from tracker.indicators.alignment import add_months

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PLACEHOLDER_RE = re.compile(r"\{\{([^{}]+)\}\}")
BARE_DECIMAL_RE = re.compile(r"\d+\.\d+%?")

VALID_EVENT_KINDS = frozenset({"top", "bottom", "shock"})
VALID_SIGNAL_TYPES = frozenset({"bottom_fish", "top_escape", "watch_warning", "lesson"})
STATIC_PLACEHOLDERS = frozenset(
    {
        "value",
        "pct",
        "spx_close",
        "spx_fwd_3m",
        "spx_fwd_6m",
        "spx_fwd_12m",
        "spx_fwd_24m",
        "date",
    }
)

# Metrics formatted with explicit leading '+' when positive in prose
SIGNED_METRICS = frozenset({"s10y2y", "s10y3m", "yoy"})
# Large dollar-billion level metrics formatted with thousands separator in prose
THOUSANDS_METRICS = frozenset({"netliq_b", "walcl_b", "tga_b", "rrp_b", "debit_b", "gdp_b"})


class CommentaryError(ValueError):
    """Raised when events.yaml or commentary/*.yaml is invalid or contains bad placeholders."""


def normalize_iso_date(raw: Any, *, context: str = "date") -> str:
    """Convert YAML date/str into validated YYYY-MM-DD ISO string."""
    if isinstance(raw, dt.datetime):
        return raw.date().isoformat()
    if isinstance(raw, dt.date):
        return raw.isoformat()
    if isinstance(raw, str):
        text = raw.strip()
        if ISO_DATE_RE.match(text):
            try:
                dt.date.fromisoformat(text)
                return text
            except ValueError as exc:
                raise CommentaryError(f"Invalid calendar date in {context}: {raw!r}") from exc
    raise CommentaryError(f"Expected ISO YYYY-MM-DD date in {context}, got {raw!r}")


def strip_placeholders(text: str) -> str:
    """Remove all {{...}} tokens from text (used by authenticity tests)."""
    return PLACEHOLDER_RE.sub("", text)


def extract_placeholders(text: str, *, context: str = "") -> list[str]:
    """Return all placeholder tokens inside *text*, failing on malformed braces."""
    tokens = [m.group(1).strip() for m in PLACEHOLDER_RE.finditer(text)]
    remainder = PLACEHOLDER_RE.sub("", text)
    if "{{" in remainder or "}}" in remainder:
        raise CommentaryError(f"Unmatched placeholder braces in {context}: {text!r}")
    for tok in tokens:
        if tok in STATIC_PLACEHOLDERS:
            continue
        if tok.startswith("metric:") and len(tok) > len("metric:") and re.match(r"^[a-zA-Z0-9_]+$", tok[7:]):
            continue
        raise CommentaryError(f"Unknown placeholder '{{{{{tok}}}}}' in {context}")
    return tokens


def load_events(content_dir: Path) -> list[dict[str, Any]]:
    """Load and validate content/events.yaml."""
    events_path = Path(content_dir) / "events.yaml"
    if not events_path.is_file():
        raise CommentaryError(f"Missing events file: {events_path}")
    with events_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, list) or not raw:
        raise CommentaryError(f"{events_path} must be a non-empty YAML list")

    events: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            raise CommentaryError(f"events.yaml[{idx}] must be a mapping")
        eid = str(item.get("id", "")).strip()
        if not eid:
            raise CommentaryError(f"events.yaml[{idx}] missing id")
        if eid in seen_ids:
            raise CommentaryError(f"Duplicate event id in events.yaml: {eid!r}")
        seen_ids.add(eid)

        date_str = normalize_iso_date(item.get("date"), context=f"events.yaml[{eid}].date")
        label_zh = str(item.get("label_zh", "")).strip()
        if not label_zh:
            raise CommentaryError(f"events.yaml[{eid}] missing label_zh")
        kind = str(item.get("kind", "")).strip()
        if kind not in VALID_EVENT_KINDS:
            raise CommentaryError(f"events.yaml[{eid}] invalid kind {kind!r}")
        events.append({"id": eid, "date": date_str, "label_zh": label_zh, "kind": kind})
    return events


def load_commentary(
    content_dir: Path,
    indicator_id: str,
    valid_event_ids: set[str],
) -> dict[str, Any]:
    """Load and validate content/commentary/<indicator_id>.yaml."""
    path = Path(content_dir) / "commentary" / f"{indicator_id}.yaml"
    if not path.is_file():
        raise CommentaryError(f"Missing commentary file: {path}")
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise CommentaryError(f"{path} must be a YAML mapping")

    declared_id = str(raw.get("indicator_id", "")).strip()
    if declared_id != indicator_id:
        raise CommentaryError(f"{path}: indicator_id {declared_id!r} != expected {indicator_id!r}")

    event_ids = raw.get("event_ids")
    if not isinstance(event_ids, list):
        raise CommentaryError(f"{path}: event_ids must be a list")
    cleaned_event_ids: list[str] = []
    for eid in event_ids:
        eid_s = str(eid).strip()
        if eid_s not in valid_event_ids:
            raise CommentaryError(f"{path}: unknown event_id {eid_s!r} in event_ids")
        cleaned_event_ids.append(eid_s)

    guide = raw.get("guide")
    if not isinstance(guide, dict):
        raise CommentaryError(f"{path}: missing guide mapping")
    what_zh = str(guide.get("what_zh", "")).strip()
    why_zh = str(guide.get("why_zh", "")).strip()
    how_zh = guide.get("how_zh")
    blind_spots_zh = guide.get("blind_spots_zh")
    if not what_zh or not why_zh:
        raise CommentaryError(f"{path}: guide.what_zh and guide.why_zh must be non-empty")
    if not isinstance(how_zh, list) or not how_zh or not all(isinstance(x, str) and x.strip() for x in how_zh):
        raise CommentaryError(f"{path}: guide.how_zh must be a non-empty list of strings")
    if (
        not isinstance(blind_spots_zh, list)
        or not blind_spots_zh
        or not all(isinstance(x, str) and x.strip() for x in blind_spots_zh)
    ):
        raise CommentaryError(f"{path}: guide.blind_spots_zh must be a non-empty list of strings")

    current_note_zh = raw.get("current_note_zh")
    if current_note_zh is None:
        current_note_zh = ""
    if not isinstance(current_note_zh, str):
        raise CommentaryError(f"{path}: current_note_zh must be a string")

    reviews_raw = raw.get("reviews")
    if not isinstance(reviews_raw, list) or len(reviews_raw) < 4:
        raise CommentaryError(f"{path}: reviews must be a list with at least 4 entries")

    cleaned_reviews: list[dict[str, Any]] = []
    for idx, rev in enumerate(reviews_raw):
        ctx = f"{indicator_id}.reviews[{idx}]"
        if not isinstance(rev, dict):
            raise CommentaryError(f"{ctx} must be a mapping")
        rev_eid = rev.get("event_id")
        if rev_eid is not None:
            rev_eid = str(rev_eid).strip() or None
        if rev_eid is not None and rev_eid not in valid_event_ids:
            raise CommentaryError(f"{ctx}: unknown event_id {rev_eid!r}")

        rev_date = normalize_iso_date(rev.get("date"), context=f"{ctx}.date")
        sig_type = str(rev.get("signal_type", "")).strip()
        if sig_type not in VALID_SIGNAL_TYPES:
            raise CommentaryError(f"{ctx}: invalid signal_type {sig_type!r}")

        headline_zh = str(rev.get("headline_zh", "")).strip()
        body_zh = str(rev.get("body_zh", "")).strip()
        if not headline_zh or not body_zh:
            raise CommentaryError(f"{ctx}: headline_zh and body_zh must be non-empty")

        tags = rev.get("tags") or []
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise CommentaryError(f"{ctx}: tags must be a list of strings")

        user_notes_zh = rev.get("user_notes_zh") or []
        if not isinstance(user_notes_zh, list) or not all(isinstance(n, str) for n in user_notes_zh):
            raise CommentaryError(f"{ctx}: user_notes_zh must be a list of strings")

        # Validate placeholder syntax early
        extract_placeholders(headline_zh, context=f"{ctx}.headline_zh")
        extract_placeholders(body_zh, context=f"{ctx}.body_zh")
        for nidx, note in enumerate(user_notes_zh):
            extract_placeholders(note, context=f"{ctx}.user_notes_zh[{nidx}]")

        cleaned_reviews.append(
            {
                "event_id": rev_eid,
                "date": rev_date,
                "signal_type": sig_type,
                "headline_zh": headline_zh,
                "body_zh": body_zh,
                "tags": [t.strip() for t in tags if t.strip()],
                "user_notes_zh": [n.strip() for n in user_notes_zh if n.strip()],
            }
        )

    return {
        "indicator_id": indicator_id,
        "event_ids": cleaned_event_ids,
        "guide": {
            "what_zh": what_zh,
            "why_zh": why_zh,
            "how_zh": [x.strip() for x in how_zh],
            "blind_spots_zh": [x.strip() for x in blind_spots_zh],
        },
        "current_note_zh": current_note_zh.strip(),
        "reviews": cleaned_reviews,
    }


def match_nearest_event(
    obs_date: str,
    events: list[dict[str, Any]],
    *,
    max_days: int = 120,
) -> tuple[str | None, str | None]:
    """Return (event_id, event_label_zh) of the nearest event within ±max_days, else (None, None)."""
    target = dt.date.fromisoformat(obs_date)
    best: tuple[int, str, str, str] | None = None
    for ev in events:
        ev_date = dt.date.fromisoformat(ev["date"])
        dist = abs((target - ev_date).days)
        if dist <= max_days:
            candidate = (dist, ev["date"], ev["id"], ev["label_zh"])
            if best is None or candidate < best:
                best = candidate
    if best is None:
        return None, None
    return best[2], best[3]


def _asof_lookup(series: list[tuple[str, float]], target_date: str) -> tuple[str, float] | None:
    """Return (date, value) for the last observation with obs_date <= target_date."""
    if not series:
        return None
    dates = [d for d, _ in series]
    idx = bisect.bisect_right(dates, target_date) - 1
    if idx < 0:
        return None
    return series[idx]


def _first_on_or_after(series: list[tuple[str, float]], target_date: str) -> tuple[str, float] | None:
    """Return (date, value) for the first observation with obs_date >= target_date."""
    if not series:
        return None
    dates = [d for d, _ in series]
    idx = bisect.bisect_left(dates, target_date)
    if idx >= len(series):
        return None
    return series[idx]


def compute_spx_fwd(spx_series: list[tuple[str, float]], base_date: str, months: int) -> float | None:
    """Exact §2.5.3 S&P 500 forward return (% rounded 1 dp)."""
    if not spx_series:
        return None
    start_obs = _asof_lookup(spx_series, base_date)
    if start_obs is None or start_obs[1] == 0:
        return None
    target = add_months(base_date, months)
    if target > spx_series[-1][0]:
        return None
    end_obs = _first_on_or_after(spx_series, target)
    if end_obs is None:
        return None
    ret = (end_obs[1] / start_obs[1] - 1.0) * 100.0
    if not math.isfinite(ret):
        return None
    val = round(ret, 1)
    return 0.0 if val == 0 else val


def _format_metric_value(metric: str, value: float, decimals: int) -> str:
    r = round(value, decimals)
    if r == 0:
        r = 0.0
    if metric in SIGNED_METRICS:
        return f"{r:+.{decimals}f}"
    if metric in THOUSANDS_METRICS:
        return f"{r:,.{decimals}f}"
    return f"{r:.{decimals}f}"


def _format_fwd(value: float | None) -> str:
    if value is None:
        return "—"
    r = round(value, 1)
    if r == 0:
        r = 0.0
    return f"{r:+.1f}"


def render_reviews(
    reviews_raw: list[dict[str, Any]],
    *,
    indicator_id: str,
    primary_metric: str,
    decimals_map: dict[str, int],
    metric_series_map: dict[str, list[tuple[str, float]]],
    stats_window_values: list[float],
    spx_series: list[tuple[str, float]],
) -> list[dict[str, Any]]:
    """Populate auto data block from SQLite series and render all {{...}} placeholders."""
    primary_series = metric_series_map.get(primary_metric, [])
    primary_dec = decimals_map.get(primary_metric, 2)
    rendered_list: list[dict[str, Any]] = []

    for idx, rev in enumerate(reviews_raw):
        rev_date = rev["date"]
        ctx_label = f"{indicator_id}.reviews[{idx}] ({rev_date})"

        primary_obs = _asof_lookup(primary_series, rev_date)
        if primary_obs is None:
            resolved_date = rev_date
            primary_val: float | None = None
            rounded_val: float | None = None
            pct_val: float | None = None
        else:
            resolved_date, primary_val = primary_obs
            r = round(primary_val, primary_dec)
            rounded_val = 0.0 if r == 0 else r
            if stats_window_values:
                pct_raw = 100.0 * sum(1 for x in stats_window_values if x <= primary_val) / len(stats_window_values)
                pct_val = round(pct_raw, 1)
            else:
                pct_val = None

        spx_obs = _asof_lookup(spx_series, rev_date)
        spx_close = round(spx_obs[1], 2) if spx_obs is not None else None
        spx_fwd = {
            "3m": compute_spx_fwd(spx_series, rev_date, 3),
            "6m": compute_spx_fwd(spx_series, rev_date, 6),
            "12m": compute_spx_fwd(spx_series, rev_date, 12),
            "24m": compute_spx_fwd(spx_series, rev_date, 24),
        }

        def _resolve_token(token: str) -> str:
            if token == "date":
                return resolved_date
            if token == "value":
                if primary_val is None:
                    raise CommentaryError(f"{ctx_label}: no primary value for {{{{value}}}} at <= {rev_date}")
                return _format_metric_value(primary_metric, primary_val, primary_dec)
            if token == "pct":
                if pct_val is None:
                    raise CommentaryError(f"{ctx_label}: no percentile for {{{{pct}}}} at <= {rev_date}")
                return f"{pct_val:.1f}"
            if token == "spx_close":
                if spx_close is None:
                    raise CommentaryError(f"{ctx_label}: no SPX close for {{{{spx_close}}}} at <= {rev_date}")
                return f"{spx_close:,.2f}"
            if token == "spx_fwd_3m":
                return _format_fwd(spx_fwd["3m"])
            if token == "spx_fwd_6m":
                return _format_fwd(spx_fwd["6m"])
            if token == "spx_fwd_12m":
                return _format_fwd(spx_fwd["12m"])
            if token == "spx_fwd_24m":
                return _format_fwd(spx_fwd["24m"])
            if token.startswith("metric:"):
                mname = token[len("metric:") :]
                mseries = metric_series_map.get(mname)
                if mseries is None:
                    raise CommentaryError(f"{ctx_label}: unknown metric {mname!r} in placeholder '{{{{{token}}}}}'")
                mobs = _asof_lookup(mseries, rev_date)
                if mobs is None:
                    raise CommentaryError(
                        f"{ctx_label}: metric {mname!r} has no observation <= {rev_date} for '{{{{{token}}}}}'"
                    )
                mdec = decimals_map.get(mname, 2)
                return _format_metric_value(mname, mobs[1], mdec)
            raise CommentaryError(f"{ctx_label}: unknown placeholder '{{{{{token}}}}}'")

        def _render_text(text: str, field_name: str) -> str:
            extract_placeholders(text, context=f"{ctx_label}.{field_name}")
            rendered = PLACEHOLDER_RE.sub(lambda m: _resolve_token(m.group(1).strip()), text)
            if "{{" in rendered or "}}" in rendered:
                raise CommentaryError(f"{ctx_label}.{field_name}: unrendered placeholder remains: {rendered!r}")
            return rendered

        rendered_list.append(
            {
                "event_id": rev["event_id"],
                "date": rev_date,
                "signal_type": rev["signal_type"],
                "headline_zh": _render_text(rev["headline_zh"], "headline_zh"),
                "body_zh": _render_text(rev["body_zh"], "body_zh"),
                "tags": list(rev["tags"]),
                "auto": {
                    "value": rounded_val,
                    "metric": primary_metric,
                    "pct": pct_val,
                    "spx_close": spx_close,
                    "spx_fwd": spx_fwd,
                },
                "user_notes_zh": [
                    _render_text(note, f"user_notes_zh[{nidx}]")
                    for nidx, note in enumerate(rev["user_notes_zh"])
                ],
            }
        )

    return rendered_list
