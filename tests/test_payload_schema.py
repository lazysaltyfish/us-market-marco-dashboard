"""Tests for schemas/*.json, schema_check.py, synthesis rules, and real-seed payload contracts."""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import pytest

from tracker import db
from tracker.builder.payload import (
    INDICATOR_META,
    _compute_recessions_from_db,
    _extract_validation_summary,
    assemble_all_payloads,
    build_synthesis,
    dumps_json,
)
from tracker.builder.schema_check import SchemaValidationError, assert_valid, validate_json
from tracker.indicators.benchmark import recession_bands

CONTENT_DIR = Path(__file__).resolve().parents[1] / "content"
SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"


def test_schema_check_unit_primitives_and_bool_guard():
    schema = {
        "type": "object",
        "required": ["count", "ratio", "code"],
        "properties": {
            "count": {"type": "integer", "minimum": 0},
            "ratio": {"type": "number"},
            "code": {"type": "string", "enum": ["A", "B"]},
        },
    }
    assert validate_json({"count": 3, "ratio": 1.25, "code": "A"}, schema) == []
    # Python bool is a subclass of int; schema validator must reject bool for integer/number
    assert validate_json({"count": True, "ratio": 1.0, "code": "A"}, schema) != []
    assert validate_json({"count": 1, "ratio": False, "code": "A"}, schema) != []
    # NaN / Inf must be rejected
    assert validate_json({"count": 1, "ratio": math.nan, "code": "A"}, schema) != []
    assert validate_json({"count": 1, "ratio": math.inf, "code": "A"}, schema) != []
    # Enum & missing required
    assert validate_json({"count": 1, "ratio": 1.0, "code": "Z"}, schema) != []
    assert validate_json({"count": 1, "ratio": 1.0}, schema) != []


def test_schema_check_rejects_mismatched_series_lengths():
    bad_benchmark = {
        "schema_version": 1,
        "id": "spx",
        "title_zh": "标普500指数",
        "source": {"series_id": "YAHOO.GSPC", "url": "https://example.test", "fetched_at": "2026-11-23T00:00:00Z"},
        "as_of": "2026-11-20",
        "d": {"dates": ["2026-11-19", "2026-11-20"], "close": [6900.0], "drawdown_pct": [-1.0, -0.5]},
        "w": {"dates": ["2026-11-20"], "close": [6910.0]},
        "m": {"dates": ["2026-11-01"], "close": [6910.0]},
        "ath": {"date": "2026-10-06", "close": 7818.93},
    }
    with pytest.raises(SchemaValidationError, match="len\\(close\\)"):
        assert_valid(bad_benchmark, "benchmark.schema.json", schema_dir=SCHEMA_DIR)


def test_synthesis_deterministic_rules():
    def _make_inds(states: list[str]) -> list[dict]:
        return [
            {"short_zh": f"指标{i}", "card": {"regime": {"state": st}}}
            for i, st in enumerate(states)
        ]

    # Rule (a) + (c): 4 TOP_ESCAPE + 1 TACTICAL_ARMED + 2 NEUTRAL
    syn = build_synthesis(
        _make_inds(
            ["TOP_ESCAPE", "TOP_ESCAPE", "TOP_ESCAPE", "NEUTRAL", "TACTICAL_ARMED", "NEUTRAL", "TOP_ESCAPE"]
        )
    )
    assert syn["counts"] == {
        "TOP_ESCAPE": 4,
        "TACTICAL_ARMED": 1,
        "WATCH_ELEVATED": 0,
        "BOTTOM_BUY": 0,
        "NEUTRAL": 2,
    }
    assert syn["summary_zh"] == "当前信号全景：4 项逃顶警戒 · 1 项右侧盯盘 · 2 项中性"
    assert "高估值/周期/杠杆逃顶信号共振（指标0、指标1、指标2、指标6）" in syn["resonance_zh"]
    assert "同时短期恐慌未出清：右侧信号确认前不宜重仓抄底" in syn["resonance_zh"]

    # Rule (b) + (d): 3 BOTTOM_BUY + 1 TACTICAL_ARMED + 3 NEUTRAL
    syn_bot = build_synthesis(
        _make_inds(["BOTTOM_BUY", "BOTTOM_BUY", "BOTTOM_BUY", "TACTICAL_ARMED", "NEUTRAL", "NEUTRAL", "NEUTRAL"])
    )
    assert "多维抄底信号共振（指标0、指标1、指标2）" in syn_bot["resonance_zh"]
    assert "恐慌与估值底部共振，关注右侧确认" in syn_bot["resonance_zh"]

    # Rule (e): mixed / neutral
    syn_mix = build_synthesis(
        _make_inds(["TOP_ESCAPE", "WATCH_ELEVATED", "NEUTRAL", "NEUTRAL", "NEUTRAL", "NEUTRAL", "BOTTOM_BUY"])
    )
    assert syn_mix["resonance_zh"] == "信号分化，暂无系统性共振。"


@pytest.fixture(scope="module")
def computed_payloads(tmp_db):
    from tracker.indicators import compute_all
    from tracker.validation.validator import run_validation

    compute_all(tmp_db)
    report = run_validation(tmp_db)
    assert report.ok, f"Validation failed on seed DB: {report.gates}"
    return assemble_all_payloads(tmp_db, content_dir=CONTENT_DIR, generated_at="2026-11-23T02:00:00Z")


def test_all_real_seed_payloads_validate_against_schemas(computed_payloads):
    manifest = computed_payloads["manifest"]
    benchmark = computed_payloads["benchmark"]
    indicators = computed_payloads["indicators"]

    assert_valid(benchmark, "benchmark.schema.json", schema_dir=SCHEMA_DIR)
    for meta in INDICATOR_META:
        ind_id = meta["id"]
        assert ind_id in indicators
        assert_valid(indicators[ind_id], "indicator.schema.json", schema_dir=SCHEMA_DIR, label=ind_id)
    assert_valid(manifest, "manifest.schema.json", schema_dir=SCHEMA_DIR)


def test_real_seed_payload_details_and_size_budget(computed_payloads):
    manifest = computed_payloads["manifest"]
    benchmark = computed_payloads["benchmark"]
    indicators = computed_payloads["indicators"]

    # No NaN or Infinity anywhere in serialized JSON
    total_raw_bytes = 0
    for key, obj in [
        ("manifest", manifest),
        ("benchmark", benchmark),
        *[(k, v) for k, v in indicators.items()],
    ]:
        text = dumps_json(obj)
        assert "NaN" not in text and "Infinity" not in text, f"Non-finite token in {key}"
        total_raw_bytes += len(text.encode("utf-8"))

    # §3.3 total dist/data raw JSON budget < 2.5 MB
    assert total_raw_bytes < 2_500_000, f"Payload JSON size {total_raw_bytes} exceeds 2.5 MB budget"

    # Validation warnings must be deduplicated without double gate prefixes
    warnings = manifest["validation"]["warnings"]
    assert len(warnings) == len(set(warnings))
    for w in warnings:
        assert not w.startswith("G7: G7:"), f"Double gate prefix in warning: {w!r}"

    # Check manifest card invariants and events spx_close enrichment
    assert len(manifest["indicators"]) == 7
    for idx, entry in enumerate(manifest["indicators"]):
        assert entry["index"] == idx
        spark = entry["card"]["spark"]
        assert 2 <= len(spark["dates"]) <= 260
        assert len(spark["dates"]) == len(spark["values"])
        assert entry["card"]["display"]

    # Every event has real SPX close looked up from SQLite
    for ev in manifest["events"]:
        assert ev["spx_close"] is not None and ev["spx_close"] > 100

    # HY OAS 2008-12-15 extreme matches gfc_2008_bottom
    hy_extremes = indicators["3-hy-oas"]["extremes"]
    top_hy = [e for e in hy_extremes if e["kind"] == "peak" and e["date"] == "2008-12-15"]
    assert len(top_hy) == 1
    assert top_hy[0]["event_id"] == "gfc_2008_bottom"
    assert top_hy[0]["event_label_zh"] == "信用利差峰值"

    # Every review across all 7 indicators has rendered prose + populated auto numbers
    for meta in INDICATOR_META:
        ind = indicators[meta["id"]]
        assert len(ind["reviews"]) >= 4
        for rev in ind["reviews"]:
            assert "{{" not in rev["headline_zh"] and "}}" not in rev["headline_zh"]
            assert "{{" not in rev["body_zh"] and "}}" not in rev["body_zh"]
            assert rev["auto"]["value"] is not None
            assert rev["auto"]["spx_close"] is not None
            assert set(rev["auto"]["spx_fwd"].keys()) == {"3m", "6m", "12m", "24m"}


def test_recessions_from_db_matches_benchmark_and_works_without_row_factory(tmp_db):
    expected = recession_bands(db.read_series(tmp_db, "FRED.USREC", start="1985-01-01"))
    assert _compute_recessions_from_db(tmp_db) == expected

    # Verify plain sqlite3.connect (row_factory=None) also works cleanly
    db_file = tmp_db.execute("PRAGMA database_list").fetchone()[2]
    plain_conn = sqlite3.connect(db_file)
    try:
        assert plain_conn.row_factory is None
        assert _compute_recessions_from_db(plain_conn) == expected
    finally:
        plain_conn.close()


def test_synthetic_extract_validation_summary_warn_gates_and_dedup(empty_db):
    assert _extract_validation_summary(empty_db) == {"ok": False, "at": None, "warnings": []}

    report = {
        "ok": True,
        "warnings": ["G7: series stale", "G7: series stale"],
        "gates": [
            {"gate": "G1", "ok": True, "severity": "fail", "details": []},
            {
                "gate": "G7",
                "ok": True,
                "severity": "warn",
                "details": ["G7: series stale", "extra detail without prefix"],
            },
        ],
    }
    with empty_db:
        empty_db.execute(
            "INSERT INTO validation_runs (at, ok, report_json) VALUES (?, 1, ?)",
            ("2026-11-23T00:00:00Z", json.dumps(report)),
        )
    summary = _extract_validation_summary(empty_db)
    assert summary == {
        "ok": True,
        "at": "2026-11-23T00:00:00Z",
        "warnings": ["G7: series stale", "G7: extra detail without prefix"],
    }
