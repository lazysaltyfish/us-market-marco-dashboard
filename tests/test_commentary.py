"""Tests for content/events.yaml, content/commentary/*.yaml, and placeholder authenticity rules."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tracker.builder.commentary_loader import (
    BARE_DECIMAL_RE,
    CommentaryError,
    compute_spx_fwd,
    extract_placeholders,
    load_commentary,
    load_events,
    match_nearest_event,
    render_reviews,
    strip_placeholders,
)
from tracker.builder.payload import INDICATOR_META

CONTENT_DIR = Path(__file__).resolve().parents[1] / "content"

EXPECTED_EVENT_IDS = {
    "dotcom_top",
    "dotcom_bottom",
    "gfc_top",
    "lehman",
    "gfc_2008_bottom",
    "gfc_bottom",
    "us_downgrade_2011",
    "bottom_2011",
    "oil_hy_2016",
    "volmageddon_2018",
    "qt_panic_2018",
    "covid_top",
    "covid_bottom",
    "peak_2021",
    "bottom_2022",
    "svb_2023",
    "yen_carry_2024",
    "tariff_2025",
}


def test_events_yaml_complete_and_valid():
    events = load_events(CONTENT_DIR)
    ids = {e["id"] for e in events}
    assert EXPECTED_EVENT_IDS.issubset(ids), f"Missing expected events: {EXPECTED_EVENT_IDS - ids}"
    assert len(events) >= 18
    for ev in events:
        assert not BARE_DECIMAL_RE.search(ev["label_zh"]), f"Hardcoded decimal in event label: {ev}"


@pytest.mark.parametrize("meta", INDICATOR_META, ids=[m["id"] for m in INDICATOR_META])
def test_commentary_yaml_structure_and_no_bare_decimals(meta):
    events = load_events(CONTENT_DIR)
    valid_ids = {e["id"] for e in events}
    ind_id = meta["id"]

    data = load_commentary(CONTENT_DIR, ind_id, valid_ids)
    assert data["indicator_id"] == ind_id
    assert len(data["event_ids"]) >= 4
    assert len(data["reviews"]) >= 4

    guide = data["guide"]
    assert len(guide["what_zh"]) >= 20
    assert len(guide["why_zh"]) >= 20
    assert len(guide["how_zh"]) >= 2
    assert len(guide["blind_spots_zh"]) >= 2

    for idx, rev in enumerate(data["reviews"]):
        for field in ("headline_zh", "body_zh"):
            cleaned = strip_placeholders(rev[field])
            match = BARE_DECIMAL_RE.search(cleaned)
            assert match is None, (
                f"{ind_id} review[{idx}].{field} contains bare decimal {match.group(0)!r} "
                f"outside placeholders: {rev[field]!r}"
            )
        for nidx, note in enumerate(rev["user_notes_zh"]):
            cleaned = strip_placeholders(note)
            match = BARE_DECIMAL_RE.search(cleaned)
            assert match is None, (
                f"{ind_id} review[{idx}].user_notes_zh[{nidx}] contains bare decimal {match.group(0)!r} "
                f"outside placeholders: {note!r}"
            )


def test_unknown_placeholder_raises_commentary_error():
    with pytest.raises(CommentaryError, match="Unknown placeholder"):
        extract_placeholders("当日数值 {{bogus_token}}%", context="test")

    with pytest.raises(CommentaryError, match="Unmatched placeholder"):
        extract_placeholders("未闭合 {{value 占位符", context="test")


def test_unknown_metric_placeholder_raises_during_render():
    reviews = [
        {
            "event_id": None,
            "date": "2020-03-23",
            "signal_type": "bottom_fish",
            "headline_zh": "测试 {{metric:nonexistent}}",
            "body_zh": "正文 {{value}}",
            "tags": [],
            "user_notes_zh": [],
        }
    ]
    with pytest.raises(CommentaryError, match="unknown metric"):
        render_reviews(
            reviews,
            indicator_id="3-hy-oas",
            primary_metric="oas",
            decimals_map={"oas": 2},
            metric_series_map={"oas": [("2020-03-23", 10.87)]},
            stats_window_values=[3.5, 10.87],
            spx_series=[("2020-03-23", 2237.4)],
        )


def test_unknown_event_id_in_commentary_raises(tmp_path: Path):
    events = load_events(CONTENT_DIR)
    (tmp_path / "events.yaml").write_text(
        (CONTENT_DIR / "events.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    comm_dir = tmp_path / "commentary"
    comm_dir.mkdir()
    bad = yaml.safe_load((CONTENT_DIR / "commentary" / "3-hy-oas.yaml").read_text(encoding="utf-8"))
    bad["event_ids"].append("definitely_not_a_real_event")
    (comm_dir / "3-hy-oas.yaml").write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")

    with pytest.raises(CommentaryError, match="unknown event_id"):
        load_commentary(tmp_path, "3-hy-oas", {e["id"] for e in events})


def test_match_nearest_event_window():
    events = load_events(CONTENT_DIR)
    eid, label = match_nearest_event("2008-12-15", events, max_days=120)
    assert eid == "gfc_2008_bottom"
    assert label == "信用利差峰值"

    eid2, label2 = match_nearest_event("2008-12-22", events, max_days=120)
    assert eid2 == "gfc_2008_bottom"
    assert label2 == "信用利差峰值"

    eid_far, label_far = match_nearest_event("1995-01-15", events, max_days=120)
    assert eid_far is None
    assert label_far is None


def test_synthetic_compute_spx_fwd_month_end_clamping_and_bounds():
    assert compute_spx_fwd([], "2020-01-31", 1) is None

    spx = [
        ("2020-01-31", 100.0),
        ("2020-02-28", 105.0),
        ("2020-03-02", 110.0),
        ("2021-01-29", 120.0),
        ("2021-03-01", 132.0),
    ]
    # 2020-01-31 + 1m -> 2020-02-29 (leap year) -> first trading day >= 2020-02-29 is 2020-03-02 (110.0)
    assert compute_spx_fwd(spx, "2020-01-31", 1) == 10.0
    # 2021-01-31 + 1m -> 2021-02-28 (non-leap) -> start as-of 2021-01-29 (120.0), end 2021-03-01 (132.0)
    assert compute_spx_fwd(spx, "2021-01-31", 1) == 10.0
    # Target beyond series end -> None
    assert compute_spx_fwd(spx, "2021-01-31", 3) is None
    # Base date before series start -> None
    assert compute_spx_fwd(spx, "2019-12-31", 1) is None
