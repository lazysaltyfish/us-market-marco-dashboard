"""Shared IndicatorResult dataclass and compute helpers."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Sequence

from tracker import db
from tracker.indicators.math_stats import percentile_rank, topk_extremes, zscore

if TYPE_CHECKING:
    from tracker.indicators.benchmark import BenchmarkHelper

STATE_META: dict[str, tuple[str, str]] = {
    "BOTTOM_BUY": ("●", "抄底击球"),
    "TACTICAL_ARMED": ("◎", "右侧盯盘"),
    "TOP_ESCAPE": ("▲", "逃顶警戒"),
    "WATCH_ELEVATED": ("◆", "偏热潜伏"),
    "NEUTRAL": ("○", "中性常态"),
}


@dataclass
class IndicatorResult:
    """In-memory compute output for one indicator before/after persisting to SQLite."""

    indicator_id: str
    as_of: str
    series: dict[str, dict]
    stats: dict[str, dict]
    thresholds: list[dict]
    regime: dict
    signals: dict
    extremes: list[dict]
    formula: dict
    sources: list[dict]
    metrics: dict[str, list[tuple[str, float]]] = field(default_factory=dict)

    def to_result_dict(self) -> dict:
        """Return the §3.3 compute section stored in indicator_results.result_json."""
        return {
            "as_of": self.as_of,
            "series": self.series,
            "stats": self.stats,
            "thresholds": self.thresholds,
            "regime": self.regime,
            "signals": self.signals,
            "extremes": self.extremes,
            "formula": self.formula,
            "sources": self.sources,
        }


def utc_now_iso() -> str:
    return db.utc_now()


def make_regime(
    code: str,
    state: str,
    label_zh: str,
    summary_zh: str,
    *,
    prefix_override: str | None = None,
    extra: dict | None = None,
) -> dict:
    """Build a canonical §2.5.4 regime object."""
    if state not in STATE_META:
        raise ValueError(f"Unknown regime state: {state!r}")
    icon, default_prefix = STATE_META[state]
    prefix = prefix_override or default_prefix
    obj: dict = {
        "code": code,
        "state": state,
        "label_zh": label_zh,
        "badge_zh": f"{icon} {prefix} · {label_zh}",
        "summary_zh": summary_zh,
    }
    if extra:
        obj.update(extra)
    return obj


def build_extremes(
    series: Sequence[tuple[str, float]],
    *,
    metric: str,
    stats_window_vals: Sequence[float],
    bench: BenchmarkHelper,
    extremes_start: str | None = None,
    k: int = 6,
    sep_days: int = 365,
) -> list[dict]:
    """Build §3.3 extremes entries (k peaks + k troughs) with S&P context."""
    filtered = [(d, v) for d, v in series if extremes_start is None or d >= extremes_start]
    out: list[dict] = []
    for kind in ("peak", "trough"):
        pts = topk_extremes(filtered, k=k, sep_days=sep_days, kind=kind)
        for rank, (d, v) in enumerate(pts, start=1):
            out.append(
                {
                    "metric": metric,
                    "kind": kind,
                    "rank": rank,
                    "date": d,
                    "value": float(v),
                    "z": zscore(stats_window_vals, v),
                    "pct": percentile_rank(stats_window_vals, v),
                    "spx_close": bench.spx_close_asof(d),
                    "spx_fwd": bench.spx_fwd_map(d, (3, 6, 12, 24)),
                    "event_id": None,
                    "event_label_zh": None,
                }
            )
    return out


def build_source_info(
    conn: sqlite3.Connection,
    series_id: str,
    *,
    name: str | None = None,
    url: str | None = None,
    note_zh: str = "",
    as_of: str | None = None,
) -> dict:
    """Query series_meta, observations span, and fetch timestamp for §3.3 sources[]."""
    meta = conn.execute(
        "SELECT source_id, title, units, freq, source_url FROM series_meta WHERE series_id = ?",
        (series_id,),
    ).fetchone()

    if as_of is not None:
        span = conn.execute(
            "SELECT MIN(obs_date) AS first_d, MAX(obs_date) AS last_d, MAX(updated_at) AS upd "
            "FROM observations WHERE series_id = ? AND obs_date <= ?",
            (series_id, as_of),
        ).fetchone()
    else:
        span = conn.execute(
            "SELECT MIN(obs_date) AS first_d, MAX(obs_date) AS last_d, MAX(updated_at) AS upd "
            "FROM observations WHERE series_id = ?",
            (series_id,),
        ).fetchone()

    source_id = meta["source_id"] if meta else ""
    fetched_at: str | None = None
    if source_id:
        st = conn.execute(
            "SELECT last_success_at FROM source_status WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        if st and st["last_success_at"]:
            fetched_at = str(st["last_success_at"])
    if not fetched_at and span and span["upd"]:
        fetched_at = str(span["upd"])
    if not fetched_at:
        fetched_at = utc_now_iso()

    entry: dict = {
        "series_id": series_id,
        "name": name or (str(meta["title"]) if meta else series_id),
        "url": url or (str(meta["source_url"]) if meta else ""),
        "units": str(meta["units"]) if meta else "",
        "freq": str(meta["freq"]) if meta else "",
        "first": str(span["first_d"]) if span and span["first_d"] else None,
        "last": str(span["last_d"]) if span and span["last_d"] else None,
        "fetched_at": fetched_at,
    }
    if note_zh:
        entry["note_zh"] = note_zh
    return entry


def persist_indicator(conn: sqlite3.Connection, res: IndicatorResult) -> dict:
    """Persist full-precision series and compute JSON via db.write_indicator."""
    result_dict = res.to_result_dict()
    db.write_indicator(
        conn,
        res.indicator_id,
        res.metrics,
        result_dict,
        res.as_of,
    )
    return result_dict
