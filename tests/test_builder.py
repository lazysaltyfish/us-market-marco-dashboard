"""End-to-end tests for tracker.builder.static_builder (build_site, .js twins, atomic swap, gates)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from tracker import db
from tracker.builder.commentary_loader import CommentaryError
from tracker.builder.payload import INDICATOR_META
from tracker.builder.static_builder import BuildError, build_site
from tracker.fetchers.seed_loader import import_seeds
from tracker.fetchers.stitcher import rebuild_composites

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTENT_DIR = REPO_ROOT / "content"
SCHEMA_DIR = REPO_ROOT / "schemas"
WEB_DIR = REPO_ROOT / "web"


def _make_minimal_web_dir(base: Path) -> Path:
    """Create a minimal web/ tree if real web/ is absent, or copy real web/ if present."""
    if (WEB_DIR / "index.html").is_file():
        return WEB_DIR
    wdir = base / "web_stub"
    (wdir / "css").mkdir(parents=True, exist_ok=True)
    (wdir / "js").mkdir(parents=True, exist_ok=True)
    (wdir / "vendor" / "echarts").mkdir(parents=True, exist_ok=True)
    (wdir / "index.html").write_text(
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="usmt-build" content="__BUILD_ID__">'
        '<link rel="stylesheet" href="./assets/css/tokens.css?v=__BUILD_ID__">'
        '<script defer src="./assets/vendor/echarts/echarts.min.js?v=__BUILD_ID__"></script>'
        '<script defer src="./assets/js/app.js?v=__BUILD_ID__"></script>'
        "</head><body></body></html>\n",
        encoding="utf-8",
    )
    (wdir / "css" / "tokens.css").write_text(":root{}\n", encoding="utf-8")
    (wdir / "js" / "app.js").write_text("window.USMT=window.USMT||{};\n", encoding="utf-8")
    (wdir / "vendor" / "echarts" / "echarts.min.js").write_text("/* echarts */\n", encoding="utf-8")
    return wdir


@pytest.fixture(scope="module")
def ready_db(tmp_db):
    from tracker.indicators import compute_all
    from tracker.validation.validator import run_validation

    compute_all(tmp_db)
    report = run_validation(tmp_db)
    assert report.ok, f"Seed DB validation failed: {report.gates}"
    return tmp_db


def test_build_site_full_bundle_js_twins_headers_and_assets(ready_db, tmp_path: Path):
    out_dir = tmp_path / "dist"
    web_dir = _make_minimal_web_dir(tmp_path)

    res = build_site(
        ready_db,
        out_dir=out_dir,
        web_dir=web_dir,
        content_dir=CONTENT_DIR,
        schema_dir=SCHEMA_DIR,
        generated_at="2026-11-23T02:15:00Z",
    )
    assert res["dist"] == str(out_dir.resolve())
    assert res["files"] >= 20
    assert res["bytes"] > 10_000
    assert res["build_id"].startswith("20261123T021500Z-")

    # 1. Verify _headers and robots.txt
    headers_text = (out_dir / "_headers").read_text(encoding="utf-8")
    assert "script-src 'self'" in headers_text
    assert "/assets/vendor/*" in headers_text
    assert "/data/*" in headers_text
    robots_text = (out_dir / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots_text

    # 2. Verify index.html has __BUILD_ID__ replaced and all local asset links are relative & exist
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "__BUILD_ID__" not in html
    assert res["build_id"] in html
    for attr_val in re.findall(r'(?:src|href)="([^"]+)"', html):
        if attr_val.startswith("#"):
            continue
        assert attr_val.startswith("./"), f"Non-relative asset reference in dist/index.html: {attr_val!r}"
        rel_path = attr_val.split("?", 1)[0][2:]
        assert (out_dir / rel_path).is_file(), f"Missing built asset referenced by index.html: {rel_path}"

    # 3. Verify every .json + .js twin exact format per §3.1
    pairs: list[tuple[str, Path, Path]] = [
        ("manifest", out_dir / "data" / "manifest.json", out_dir / "data" / "manifest.js"),
        ("benchmark", out_dir / "data" / "benchmark.json", out_dir / "data" / "benchmark.js"),
    ]
    for meta in INDICATOR_META:
        ind_id = meta["id"]
        pairs.append(
            (
                ind_id,
                out_dir / "data" / "indicators" / f"{ind_id}.json",
                out_dir / "data" / "indicators" / f"{ind_id}.js",
            )
        )

    for key, json_path, js_path in pairs:
        assert json_path.is_file(), f"Missing {json_path}"
        assert js_path.is_file(), f"Missing {js_path}"
        jtxt = json_path.read_text(encoding="utf-8")
        jstxt = js_path.read_text(encoding="utf-8")

        # UTF-8 unescaped Chinese, minified (no pretty indentation newlines)
        assert "\n" not in jtxt
        assert "\\u" not in jtxt  # ensure_ascii=False

        # Exact twin formula: window.__USMT_LOAD__(<key>, <same JSON, minified>);\n
        expected_js = f"window.__USMT_LOAD__({json.dumps(key, ensure_ascii=False)}, {jtxt});\n"
        assert jstxt == expected_js, f".js twin mismatch for {key}"

    # No leftover staging dir
    assert not (tmp_path / "dist.build_tmp").exists()


def test_build_site_reproducible_offline_bytes(ready_db, tmp_path: Path):
    web_dir = _make_minimal_web_dir(tmp_path)
    out1 = tmp_path / "dist1"
    out2 = tmp_path / "dist2"

    r1 = build_site(ready_db, out_dir=out1, web_dir=web_dir, content_dir=CONTENT_DIR, generated_at="2026-11-23T02:00:00Z")
    r2 = build_site(ready_db, out_dir=out2, web_dir=web_dir, content_dir=CONTENT_DIR, generated_at="2026-11-23T02:00:00Z")
    assert r1["build_id"] == r2["build_id"]
    assert (out1 / "data" / "benchmark.json").read_bytes() == (out2 / "data" / "benchmark.json").read_bytes()
    for meta in INDICATOR_META:
        ind_id = meta["id"]
        assert (out1 / "data" / "indicators" / f"{ind_id}.json").read_bytes() == (
            out2 / "data" / "indicators" / f"{ind_id}.json"
        ).read_bytes()


def test_build_site_atomic_swap_preserves_existing_dist_on_failure(ready_db, tmp_path: Path):
    out_dir = tmp_path / "dist"
    out_dir.mkdir()
    sentinel = out_dir / "sentinel.txt"
    sentinel.write_text("KEEP_ME_UNTOUCHED", encoding="utf-8")
    (out_dir / "index.html").write_text("OLD_HEALTHY_INDEX", encoding="utf-8")

    # Failure Case 1: broken commentary placeholder raises before touching dist/
    bad_content = tmp_path / "bad_content"
    shutil.copytree(CONTENT_DIR, bad_content)
    p = bad_content / "commentary" / "0-buffett.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace("{{value}}", "{{unknown_placeholder}}"), encoding="utf-8")

    web_dir = _make_minimal_web_dir(tmp_path)
    with pytest.raises(CommentaryError):
        build_site(ready_db, out_dir=out_dir, web_dir=web_dir, content_dir=bad_content)

    assert sentinel.read_text(encoding="utf-8") == "KEEP_ME_UNTOUCHED"
    assert (out_dir / "index.html").read_text(encoding="utf-8") == "OLD_HEALTHY_INDEX"
    assert not (tmp_path / "dist.build_tmp").exists()

    # Failure Case 2: missing web/index.html raises during staging; existing dist/ remains intact
    empty_web = tmp_path / "empty_web"
    empty_web.mkdir()
    with pytest.raises(BuildError, match="index.html"):
        build_site(ready_db, out_dir=out_dir, web_dir=empty_web, content_dir=CONTENT_DIR)

    assert sentinel.read_text(encoding="utf-8") == "KEEP_ME_UNTOUCHED"
    assert (out_dir / "index.html").read_text(encoding="utf-8") == "OLD_HEALTHY_INDEX"
    assert not (tmp_path / "dist.build_tmp").exists()


def test_build_site_refuses_failed_validation_unless_force(seed_dir: Path, tmp_path: Path):
    from tracker.indicators import compute_all

    # Isolated DB copy so we never mutate session-scoped tmp_db
    conn = db.connect(tmp_path / "isolated.sqlite3")
    try:
        import_seeds(conn, seed_dir=seed_dir, stitch=False)
        rebuild_composites(conn)
        compute_all(conn)

        web_dir = _make_minimal_web_dir(tmp_path)
        out_dir = tmp_path / "dist"

        # No validation run at all -> refused
        with pytest.raises(BuildError, match="No validation run"):
            build_site(conn, out_dir=out_dir, web_dir=web_dir, content_dir=CONTENT_DIR, force=False)

        # Latest validation_runs.ok == 0 -> refused
        conn.execute(
            "INSERT INTO validation_runs (at, ok, report_json) VALUES (?, ?, ?)",
            ("2026-11-23T02:00:00Z", 0, json.dumps({"ok": False, "gates": []})),
        )
        conn.commit()
        with pytest.raises(BuildError, match="failed"):
            build_site(conn, out_dir=out_dir, web_dir=web_dir, content_dir=CONTENT_DIR, force=False)
        assert not out_dir.exists()

        # force=True bypasses the gate cleanly
        res = build_site(conn, out_dir=out_dir, web_dir=web_dir, content_dir=CONTENT_DIR, force=True)
        assert (out_dir / "data" / "manifest.json").is_file()
        assert res["files"] > 0
    finally:
        conn.close()
