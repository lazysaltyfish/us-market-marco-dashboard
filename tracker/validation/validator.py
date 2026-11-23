"""Validation engine implementing all 8 gates (G1-G8, §5.1-§5.3)."""

from __future__ import annotations

import csv
import json
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Sequence

from tracker import config, db
from tracker.fetchers import raw_store
from tracker.fetchers.stitcher import COMPOSITE_SPECS, MAX_OVERLAP_DIFF, MIN_OVERLAP_DAYS
from tracker.indicators.alignment import asof, step_quarterly
from tracker.validation.landmarks import evaluate_landmarks

# G2 earliest-date requirements (§5.1)
SPAN_REQUIREMENTS: dict[str, str] = {
    "YAHOO.W5000": "1989-01-31",
    "FRED.GDP": "1990-01-01",
    "SHILLER.CAPE": "1990-01-01",
    "FRED.T10Y2Y": "1990-01-31",
    "FRED.T10Y3M": "1990-01-31",
    "HY_OAS": "1997-01-31",
    "CBOE.VIX": "1990-01-31",
    "VIX3M": "2007-12-31",
    "FRED.WALCL": "2003-01-31",
    "FRED.WTREGEN": "2003-01-31",
    "FRED.RRPONTSYD": "2003-03-31",
    "FINRA.DEBIT": "1997-01-01",
    "YAHOO.GSPC": "1990-01-31",
}

# G3 gap limits in calendar days by frequency (§5.1)
FREQ_MAX_GAPS: dict[str, int] = {
    "D": 10,
    "W": 14,
    "M": 62,
    "Q": 95,
}
KNOWN_CLOSURE_GAPS: set[tuple[str, str]] = {
    ("2001-09-10", "2001-09-17"),
}
GAP_WARN_ONLY_SERIES: set[str] = {"YAHOO.W5000"}
# Documented historical cadence transitions: monotonicity & finiteness still checked for all dates,
# max-gap frequency check starts once regular cadence began.
GAP_CHECK_START: dict[str, str] = {
    "FRED.NCBEILQ027S": "1952-01-01",  # Fed Z.1 annual Q4-only 1945-1951, quarterly from 1952
    "FRED.RRPONTSYD": "2013-09-23",    # NY Fed standing daily ON RRP facility launched 2013-09-23
}

# G4 unit sanity bounds (§5.1): (lo, hi, modern_start, pre_modern_lo, pre_modern_hi)
UNIT_RANGES: dict[str, tuple[float, float, str | None, float | None, float | None]] = {
    "FRED.WALCL": (5e5, 1.2e7, None, None, None),
    "FRED.WTREGEN": (0.0, 2.5e6, None, None, None),
    "FRED.RRPONTSYD": (0.0, 3000.0, None, None, None),
    "FRED.GDP": (5e3, 6e4, "1989-01-01", 100.0, 6e4),
    "YAHOO.W5000": (1e3, 2e5, None, None, None),
    "FRED.T10Y2Y": (-3.0, 4.0, None, None, None),
    "HY_OAS": (1.5, 25.0, None, None, None),
    "CBOE.VIX": (5.0, 100.0, None, None, None),
    "VIX3M": (8.0, 80.0, None, None, None),
    "FINRA.DEBIT": (5e4, 5e6, None, None, None),
    "SHILLER.CAPE": (4.0, 50.0, None, None, None),
    "SHILLER.ECY": (-0.05, 0.20, "1922-01-01", -0.05, 0.25),
}

# Positive level series checked for >3x or <1/3 consecutive jump (excl. RRPONTSYD, WTREGEN)
LEVEL_JUMP_SERIES: tuple[str, ...] = (
    "FRED.GDP",
    "FRED.NCBEILQ027S",
    "YAHOO.W5000",
    "YAHOO.GSPC",
    "SHILLER.P",
    "SHILLER.CPI",
    "SHILLER.CAPE",
    "HY_OAS",
    "CBOE.VIX",
    "CBOE.VIX3M",
    "FRED.VIXCLS",
    "FRED.VXVCLS",
    "VIX3M",
    "FRED.WALCL",
    "FINRA.DEBIT",
)

# G7 freshness limits (warn_days, fail_days) by frequency (§5.1)
FRESHNESS_LIMITS: dict[str, tuple[int, int]] = {
    "D": (7, 30),
    "W": (14, 45),
    "M": (75, 150),
    "Q": (200, 300),
}
# Historical-only / inherently lagged series excluded from G7 fail freshness checks
FRESHNESS_EXEMPT_SERIES: set[str] = {
    "ARCHIVE.BAMLH0A0HYM2",
    "SHILLER.RET10",
}

# G8 composite stitch pairs (§5.1)
STITCH_PAIRS = COMPOSITE_SPECS
STITCH_MAX_DIFF = MAX_OVERLAP_DIFF
STITCH_MIN_OVERLAP = MIN_OVERLAP_DAYS


@dataclass
class ValidationReport:
    """Validation result returned by run_validation() (§2.6)."""

    ok: bool
    at: str
    gates: list[dict]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "at": self.at,
            "gates": self.gates,
            "warnings": self.warnings,
        }


def _load_seed_checksums(seed_dir: Path) -> dict[str, str]:
    sums_path = seed_dir / "SHA256SUMS"
    if not sums_path.is_file():
        return {}
    out: dict[str, str] = {}
    for raw_line in sums_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            digest, fname = parts
            out[fname.lstrip("*").strip()] = digest.lower()
    return out


def _read_seed_csv_map(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header or len(header) < 2:
            return out
        for row in reader:
            if len(row) >= 2 and row[0] and row[1]:
                out[row[0]] = float(row[1])
    return out


def _sample_indices(n: int, count: int = 50) -> list[int]:
    """Return up to `count` deterministic evenly-spaced indices covering 0..n-1."""
    if n <= 0:
        return []
    if n <= count:
        return list(range(n))
    step = (n - 1) / (count - 1)
    return sorted({int(round(i * step)) for i in range(count)})


def check_series_monotonic_and_gaps(
    series_id: str,
    rows: Sequence[tuple[str, float]],
    freq: str,
) -> tuple[list[str], list[str]]:
    """Pure validator helper for G3: returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    max_gap = FREQ_MAX_GAPS.get(freq, 10)
    warn_only_gaps = series_id in GAP_WARN_ONLY_SERIES
    gap_start = GAP_CHECK_START.get(series_id)

    prev_d: str | None = None
    prev_dt: date | None = None
    for d, v in rows:
        if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            errors.append(f"{series_id}: non-finite value {v!r} on {d}")
        try:
            cur_dt = date.fromisoformat(d)
        except ValueError:
            errors.append(f"{series_id}: invalid ISO date {d!r}")
            continue

        if prev_d is not None and prev_dt is not None:
            if d == prev_d:
                errors.append(f"{series_id}: duplicate date {d}")
            elif d < prev_d:
                errors.append(f"{series_id}: non-monotonic dates {prev_d} -> {d}")
            else:
                if gap_start is None or prev_d >= gap_start:
                    gap = (cur_dt - prev_dt).days
                    if gap > max_gap and (prev_d, d) not in KNOWN_CLOSURE_GAPS:
                        msg = f"{series_id} ({freq}): gap {gap}d ({prev_d} -> {d}) > {max_gap}d"
                        if warn_only_gaps:
                            warnings.append(msg)
                        else:
                            errors.append(msg)
        prev_d = d
        prev_dt = cur_dt

    return errors, warnings


def _gate_g1_provenance(conn: sqlite3.Connection, root_dir: Path, seed_dir: Path) -> dict:
    errors: list[str] = []
    checksums = _load_seed_checksums(seed_dir)
    verified_seed_maps: dict[str, dict[str, float] | None] = {}

    def get_verified_seed(series_id: str) -> dict[str, float] | None:
        if series_id in verified_seed_maps:
            return verified_seed_maps[series_id]
        fname = f"{series_id}.csv"
        fpath = seed_dir / fname
        expected_sha = checksums.get(fname)
        if not fpath.is_file() or not expected_sha:
            verified_seed_maps[series_id] = None
            return None
        if raw_store.sha256_file(fpath).lower() != expected_sha:
            verified_seed_maps[series_id] = None
            return None
        verified_seed_maps[series_id] = _read_seed_csv_map(fpath)
        return verified_seed_maps[series_id]

    # 1. Check live / archive rows
    groups = conn.execute(
        """
        SELECT o.series_id, o.origin, o.file_id, rf.rel_path, COUNT(*) AS cnt
        FROM observations o
        LEFT JOIN raw_files rf ON rf.file_id = o.file_id
        WHERE o.origin IN ('live', 'archive')
        GROUP BY o.series_id, o.origin, o.file_id, rf.rel_path
        """
    ).fetchall()

    for row in groups:
        series_id = str(row["series_id"])
        file_id = row["file_id"]
        rel_path = row["rel_path"]
        if file_id is not None and rel_path and (root_dir / str(rel_path)).is_file():
            continue
        # Fallback: every observation in this group must exist in SHA-verified seed CSV
        seed_map = get_verified_seed(series_id)
        if seed_map is None:
            errors.append(
                f"G1: {series_id} ({row['origin']}, file_id={file_id}) missing raw file {rel_path!r} "
                "and no SHA-verified seed CSV"
            )
            continue
        if file_id is None:
            obs_rows = conn.execute(
                "SELECT obs_date, value FROM observations WHERE series_id = ? AND origin = ? AND file_id IS NULL",
                (series_id, row["origin"]),
            ).fetchall()
        else:
            obs_rows = conn.execute(
                "SELECT obs_date, value FROM observations WHERE series_id = ? AND origin = ? AND file_id = ?",
                (series_id, row["origin"], file_id),
            ).fetchall()
        unmatched = 0
        for obs in obs_rows:
            sv = seed_map.get(str(obs["obs_date"]))
            if sv is None or abs(float(obs["value"]) - sv) > 1e-9:
                unmatched += 1
        if unmatched:
            errors.append(
                f"G1: {series_id} ({row['origin']}) has {unmatched} rows without raw file or matching seed line"
            )

    # 2. Check seed-origin series have valid SHA-verified seed CSVs
    seed_series_rows = conn.execute(
        "SELECT DISTINCT series_id FROM observations WHERE origin = 'seed'"
    ).fetchall()
    for row in seed_series_rows:
        series_id = str(row["series_id"])
        if get_verified_seed(series_id) is None:
            errors.append(
                f"G1: {series_id} has origin='seed' rows but seed CSV missing or SHA256SUMS mismatch"
            )

    # 3. Check composites have both components
    for comp_id, comp_a, comp_b in STITCH_PAIRS:
        for sid in (comp_id, comp_a, comp_b):
            span = db.series_span(conn, sid)
            if span is None or span[2] == 0:
                errors.append(f"G1: composite {comp_id} missing component/data for {sid}")

    return {
        "gate": "G1",
        "ok": len(errors) == 0,
        "severity": "fail",
        "details": errors,
    }


def _gate_g2_span(conn: sqlite3.Connection) -> dict:
    errors: list[str] = []
    for series_id, max_first in SPAN_REQUIREMENTS.items():
        span = db.series_span(conn, series_id)
        if span is None or span[2] == 0:
            errors.append(f"G2: {series_id} has 0 observations")
        elif span[0] > max_first:
            errors.append(f"G2: {series_id} starts {span[0]} > required {max_first}")
    return {
        "gate": "G2",
        "ok": len(errors) == 0,
        "severity": "fail",
        "details": errors,
    }


def _gate_g3_monotonic_gaps(conn: sqlite3.Connection) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    meta_rows = conn.execute("SELECT series_id, freq FROM series_meta ORDER BY series_id").fetchall()
    for row in meta_rows:
        series_id = str(row["series_id"])
        freq = str(row["freq"])
        obs = db.read_series(conn, series_id)
        if not obs:
            continue
        ser_errs, ser_warns = check_series_monotonic_and_gaps(series_id, obs, freq)
        errors.extend(ser_errs)
        warnings.extend(ser_warns)

    if errors:
        return {
            "gate": "G3",
            "ok": False,
            "severity": "fail",
            "details": errors + [f"[WARN] {w}" for w in warnings],
            "_warnings": warnings,
        }
    if warnings:
        return {
            "gate": "G3",
            "ok": True,
            "severity": "warn",
            "details": warnings,
            "_warnings": warnings,
        }
    return {
        "gate": "G3",
        "ok": True,
        "severity": "fail",
        "details": [],
        "_warnings": [],
    }


def _gate_g4_unit_sanity(conn: sqlite3.Connection) -> dict:
    errors: list[str] = []

    # 1. Range bounds
    for series_id, (lo, hi, modern_start, pre_lo, pre_hi) in UNIT_RANGES.items():
        rows = db.read_series(conn, series_id)
        if not rows:
            continue
        bad_range = []
        for d, v in rows:
            fv = float(v)
            if not math.isfinite(fv):
                bad_range.append((d, fv))
                continue
            if modern_start is not None and d < modern_start:
                eff_lo = pre_lo if pre_lo is not None else lo
                eff_hi = pre_hi if pre_hi is not None else hi
                if fv < eff_lo or fv > eff_hi:
                    bad_range.append((d, fv))
            else:
                if fv < lo or fv > hi:
                    bad_range.append((d, fv))
        if bad_range:
            sample = ", ".join(f"{d}={v}" for d, v in bad_range[:3])
            errors.append(
                f"G4: {series_id} has {len(bad_range)} value(s) outside [{lo}, {hi}] (e.g. {sample})"
            )

    # 2. >3x / <1/3 consecutive jump check on positive level series
    for series_id in LEVEL_JUMP_SERIES:
        rows = db.read_series(conn, series_id)
        if len(rows) < 2:
            continue
        prev_d, prev_v = rows[0]
        for d, v in rows[1:]:
            fv = float(v)
            pv = float(prev_v)
            if pv <= 0.0 or fv <= 0.0:
                errors.append(f"G4: {series_id} non-positive level {fv} on {d}")
            else:
                ratio = fv / pv
                if ratio > 3.0 or ratio < (1.0 / 3.0):
                    errors.append(
                        f"G4: {series_id} jump {ratio:.2f}x ({prev_d}={pv} -> {d}={fv})"
                    )
            prev_d, prev_v = d, fv

    return {
        "gate": "G4",
        "ok": len(errors) == 0,
        "severity": "fail",
        "details": errors,
    }


def _gate_g5_landmarks(conn: sqlite3.Connection, *, live_landmarks: bool) -> dict:
    if not live_landmarks:
        return {
            "gate": "G5",
            "ok": True,
            "severity": "warn",
            "details": ["skipped (--no-live-landmarks)"],
            "_warnings": ["G5 landmarks skipped (--no-live-landmarks)"],
        }
    failures = evaluate_landmarks(conn)
    return {
        "gate": "G5",
        "ok": len(failures) == 0,
        "severity": "fail",
        "details": failures,
        "_warnings": [],
    }


def _gate_g6_identities(conn: sqlite3.Connection) -> dict:
    errors: list[str] = []
    tol = 1e-6

    # #0 Buffett: ratio == W5000 / step_quarterly(GDP) * 100
    ind0_ratio = db.read_indicator_metric(conn, "0-buffett", "ratio")
    w5000_map = dict(db.read_series(conn, "YAHOO.W5000"))
    gdp_fn = step_quarterly(db.read_series(conn, "FRED.GDP"))
    if not ind0_ratio:
        errors.append("G6: 0-buffett.ratio is empty")
    else:
        for idx in _sample_indices(len(ind0_ratio), 50):
            d, stored = ind0_ratio[idx]
            w = w5000_map.get(d)
            g = gdp_fn(d)
            if w is None or g is None:
                errors.append(f"G6: 0-buffett missing raw obs on {d}")
                break
            expected = w / g * 100.0
            if abs(stored - expected) >= tol:
                errors.append(f"G6: 0-buffett@{d} stored={stored} vs expected={expected}")
                break

    # #1 Shiller ECY: real10 == 100/CAPE - ECY% (where real10 from CPI 120-month inflation)
    ind1_ecy = db.read_indicator_metric(conn, "1-shiller-ecy", "ecy")
    cape_map = dict(db.read_series(conn, "SHILLER.CAPE"))
    ecy_raw_map = dict(db.read_series(conn, "SHILLER.ECY"))
    gs10_map = dict(db.read_series(conn, "SHILLER.GS10"))
    cpi_map = dict(db.read_series(conn, "SHILLER.CPI"))
    if not ind1_ecy:
        errors.append("G6: 1-shiller-ecy.ecy is empty")
    else:
        for idx in _sample_indices(len(ind1_ecy), 50):
            m, stored_ecy = ind1_ecy[idx]
            cape_v = cape_map.get(m)
            ecy_raw_v = ecy_raw_map.get(m)
            gs10_v = gs10_map.get(m)
            cpi_cur = cpi_map.get(m)
            m_10y = f"{int(m[:4]) - 10:04d}{m[4:]}"
            cpi_prev = cpi_map.get(m_10y)
            if None in (cape_v, ecy_raw_v, gs10_v, cpi_cur, cpi_prev):
                errors.append(f"G6: 1-shiller-ecy missing raw obs on {m}")
                break
            real10 = gs10_v - ((cpi_cur / cpi_prev) ** 0.1 - 1.0) * 100.0
            rhs = 100.0 / cape_v - ecy_raw_v * 100.0
            if abs(real10 - rhs) >= tol or abs(stored_ecy - ecy_raw_v * 100.0) >= tol:
                errors.append(
                    f"G6: 1-shiller-ecy@{m} identity err: real10={real10}, 100/CAPE-ECY%={rhs}, stored={stored_ecy}"
                )
                break

    # #2 Yield curve: s10y2y == FRED.T10Y2Y, s10y3m == FRED.T10Y3M
    for metric, raw_sid in (("s10y2y", "FRED.T10Y2Y"), ("s10y3m", "FRED.T10Y3M")):
        ind2_s = db.read_indicator_metric(conn, "2-yield-curve", metric)
        raw_map = dict(db.read_series(conn, raw_sid))
        if not ind2_s:
            errors.append(f"G6: 2-yield-curve.{metric} is empty")
        else:
            for idx in _sample_indices(len(ind2_s), 50):
                d, stored = ind2_s[idx]
                rv = raw_map.get(d)
                if rv is None or abs(stored - rv) >= tol:
                    errors.append(f"G6: 2-yield-curve.{metric}@{d} stored={stored} vs {raw_sid}={rv}")
                    break

    # #3 HY OAS: oas == HY_OAS
    ind3_oas = db.read_indicator_metric(conn, "3-hy-oas", "oas")
    hy_map = dict(db.read_series(conn, "HY_OAS"))
    if not ind3_oas:
        errors.append("G6: 3-hy-oas.oas is empty")
    else:
        for idx in _sample_indices(len(ind3_oas), 50):
            d, stored = ind3_oas[idx]
            rv = hy_map.get(d)
            if rv is None or abs(stored - rv) >= tol:
                errors.append(f"G6: 3-hy-oas.oas@{d} stored={stored} vs HY_OAS={rv}")
                break

    # #4 VIX term: ratio == CBOE.VIX / VIX3M
    ind4_ratio = db.read_indicator_metric(conn, "4-vix-term", "ratio")
    vix_map = dict(db.read_series(conn, "CBOE.VIX"))
    if not vix_map:
        vix_map = dict(db.read_series(conn, "FRED.VIXCLS"))
    vix3m_map = dict(db.read_series(conn, "VIX3M"))
    if not ind4_ratio:
        errors.append("G6: 4-vix-term.ratio is empty")
    else:
        for idx in _sample_indices(len(ind4_ratio), 50):
            d, stored = ind4_ratio[idx]
            v = vix_map.get(d)
            v3 = vix3m_map.get(d)
            if v is None or v3 is None or v3 == 0.0:
                errors.append(f"G6: 4-vix-term missing raw obs on {d}")
                break
            expected = v / v3
            if abs(stored - expected) >= tol:
                errors.append(f"G6: 4-vix-term@{d} stored={stored} vs expected={expected}")
                break

    # #5 Net liquidity: netliq_b == WALCL/1000 - WTREGEN/1000 - asof(RRPONTSYD)
    ind5_nl = db.read_indicator_metric(conn, "5-net-liquidity", "netliq_b")
    walcl_map = dict(db.read_series(conn, "FRED.WALCL"))
    tga_map = dict(db.read_series(conn, "FRED.WTREGEN"))
    rrp_fn = asof(db.read_series(conn, "FRED.RRPONTSYD"))
    if not ind5_nl:
        errors.append("G6: 5-net-liquidity.netliq_b is empty")
    else:
        for idx in _sample_indices(len(ind5_nl), 50):
            w, stored = ind5_nl[idx]
            wa = walcl_map.get(w)
            tg = tga_map.get(w)
            if wa is None or tg is None:
                errors.append(f"G6: 5-net-liquidity missing raw obs on {w}")
                break
            rrp_v = rrp_fn(w)
            expected = wa / 1000.0 - tg / 1000.0 - (rrp_v if rrp_v is not None else 0.0)
            if abs(stored - expected) >= tol:
                errors.append(f"G6: 5-net-liquidity@{w} stored={stored} vs expected={expected}")
                break

    # #6 Margin debt: margin_gdp == (DEBIT/1000) / step_quarterly(GDP) * 100
    ind6_mg = db.read_indicator_metric(conn, "6-margin-debt", "margin_gdp")
    debit_map = dict(db.read_series(conn, "FINRA.DEBIT"))
    if not ind6_mg:
        errors.append("G6: 6-margin-debt.margin_gdp is empty")
    else:
        for idx in _sample_indices(len(ind6_mg), 50):
            m, stored = ind6_mg[idx]
            deb = debit_map.get(m)
            g = gdp_fn(m)
            if deb is None or g is None:
                errors.append(f"G6: 6-margin-debt missing raw obs on {m}")
                break
            expected = (deb / 1000.0) / g * 100.0
            if abs(stored - expected) >= tol:
                errors.append(f"G6: 6-margin-debt@{m} stored={stored} vs expected={expected}")
                break

    return {
        "gate": "G6",
        "ok": len(errors) == 0,
        "severity": "fail",
        "details": errors,
    }


def _gate_g7_freshness(conn: sqlite3.Connection, today_utc: date) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    meta_rows = conn.execute("SELECT series_id, freq FROM series_meta ORDER BY series_id").fetchall()
    for row in meta_rows:
        series_id = str(row["series_id"])
        freq = str(row["freq"])
        if series_id in FRESHNESS_EXEMPT_SERIES:
            continue
        latest = db.latest_obs(conn, series_id)
        if latest is None:
            errors.append(f"G7: {series_id} has no observations")
            continue
        obs_date = latest[0]
        age_days = (today_utc - date.fromisoformat(obs_date)).days
        warn_d, fail_d = FRESHNESS_LIMITS.get(freq, (7, 30))
        if age_days > fail_d:
            errors.append(f"G7: {series_id} ({freq}) latest {obs_date} is {age_days}d old (> {fail_d}d fail)")
        elif age_days > warn_d:
            warnings.append(f"G7: {series_id} ({freq}) latest {obs_date} is {age_days}d old (> {warn_d}d warn)")

    # Cross-check CBOE.VIX vs FRED.VIXCLS lag as warning only (§2.3)
    cboe_vix = db.latest_obs(conn, "CBOE.VIX")
    fred_vix = db.latest_obs(conn, "FRED.VIXCLS")
    if cboe_vix and fred_vix and cboe_vix[0] < fred_vix[0]:
        warnings.append(
            f"G7: CBOE.VIX latest {cboe_vix[0]} lags FRED.VIXCLS {fred_vix[0]}"
        )

    if errors:
        return {
            "gate": "G7",
            "ok": False,
            "severity": "fail",
            "details": errors + [f"[WARN] {w}" for w in warnings],
            "_warnings": warnings,
        }
    if warnings:
        return {
            "gate": "G7",
            "ok": True,
            "severity": "warn",
            "details": warnings,
            "_warnings": warnings,
        }
    return {
        "gate": "G7",
        "ok": True,
        "severity": "fail",
        "details": [],
        "_warnings": [],
    }


def _gate_g8_stitch_overlap(conn: sqlite3.Connection) -> dict:
    errors: list[str] = []
    for comp_id, sid_a, sid_b in STITCH_PAIRS:
        map_a = dict(db.read_series(conn, sid_a))
        map_b = dict(db.read_series(conn, sid_b))
        common = sorted(set(map_a) & set(map_b))
        if len(common) < STITCH_MIN_OVERLAP:
            errors.append(
                f"G8: {comp_id} overlap ({sid_a} vs {sid_b}) = {len(common)} < {STITCH_MIN_OVERLAP}"
            )
            continue
        max_diff = max(abs(map_a[d] - map_b[d]) for d in common)
        if max_diff > STITCH_MAX_DIFF:
            errors.append(
                f"G8: {comp_id} overlap max |diff| = {max_diff:.6f} > {STITCH_MAX_DIFF}"
            )
    return {
        "gate": "G8",
        "ok": len(errors) == 0,
        "severity": "fail",
        "details": errors,
    }


def run_validation(
    conn: sqlite3.Connection,
    *,
    live_landmarks: bool = True,
    today: date | None = None,
    root_dir: Path | None = None,
    seed_dir: Path | None = None,
) -> ValidationReport:
    """Run gates G1-G8, record the result in validation_runs, and return ValidationReport (§2.6)."""
    now_iso = db.utc_now()
    today_utc = today or datetime.now(timezone.utc).date()
    r_dir = root_dir if root_dir is not None else config.ROOT
    s_dir = seed_dir if seed_dir is not None else config.SEED_DIR

    raw_gates = [
        _gate_g1_provenance(conn, r_dir, s_dir),
        _gate_g2_span(conn),
        _gate_g3_monotonic_gaps(conn),
        _gate_g4_unit_sanity(conn),
        _gate_g5_landmarks(conn, live_landmarks=live_landmarks),
        _gate_g6_identities(conn),
        _gate_g7_freshness(conn, today_utc),
        _gate_g8_stitch_overlap(conn),
    ]

    warnings: list[str] = []
    gates: list[dict] = []
    for g in raw_gates:
        w = g.pop("_warnings", [])
        warnings.extend(w)
        gates.append(g)

    overall_ok = all(g["ok"] or g["severity"] == "warn" for g in gates)
    report = ValidationReport(ok=overall_ok, at=now_iso, gates=gates, warnings=warnings)

    conn.execute(
        "INSERT INTO validation_runs (at, ok, report_json) VALUES (?, ?, ?)",
        (now_iso, 1 if overall_ok else 0, json.dumps(report.to_dict(), ensure_ascii=False, allow_nan=False)),
    )
    conn.commit()
    return report
