"""Atomic offline static site generator (SQLite + content/ + web/ -> dist/)."""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from tracker.builder.payload import (
    INDICATOR_META,
    assemble_all_payloads,
    dumps_json,
    make_js_twin,
)
from tracker.builder.schema_check import assert_valid
from tracker.config import CONTENT_DIR, DIST_DIR, SCHEMA_DIR, WEB_DIR

HEADERS_TEMPLATE = """\
/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'

/assets/vendor/*
  Cache-Control: public, max-age=31536000, immutable

/assets/css/*
  Cache-Control: public, max-age=3600

/assets/js/*
  Cache-Control: public, max-age=3600

/index.html
  Cache-Control: public, max-age=300, must-revalidate

/data/*
  Cache-Control: public, max-age=300, must-revalidate
"""

ROBOTS_TXT = "User-agent: *\nDisallow:\n"


class BuildError(RuntimeError):
    """Raised when static build preconditions, validation, or asset copying fail."""


def _check_validation_gate(conn: sqlite3.Connection, *, force: bool) -> None:
    if force:
        return
    row = conn.execute(
        "SELECT run_id, at, ok FROM validation_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise BuildError(
            "No validation run recorded in validation_runs; run `python3 -m tracker validate` "
            "first or pass force=True."
        )
    if int(row[2]) == 0:
        raise BuildError(
            f"Latest validation run #{row[0]} ({row[1]}) failed (ok=0); "
            "refusing to build dist/ (pass force=True to override)."
        )


def _write_utf8(path: Path, text: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = text.encode("utf-8")
    path.write_bytes(raw)
    return len(raw)


def _copy_tree(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    for item in sorted(src.rglob("*")):
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def _stage_web_assets(web_dir: Path, staging_dir: Path, build_id: str) -> None:
    index_src = web_dir / "index.html"
    if not index_src.is_file():
        raise BuildError(f"Missing required frontend entry file: {index_src}")

    html = index_src.read_text(encoding="utf-8")
    html = html.replace("__BUILD_ID__", build_id)
    _write_utf8(staging_dir / "index.html", html)

    for subdir in ("css", "js", "vendor"):
        src_sub = web_dir / subdir
        if src_sub.is_dir():
            _copy_tree(src_sub, staging_dir / "assets" / subdir)

    # Copy optional root icons if present
    for icon_name in ("favicon.ico", "favicon.svg"):
        icon_src = web_dir / icon_name
        if icon_src.is_file():
            shutil.copy2(icon_src, staging_dir / icon_name)


def _verify_staged_manifest_refs(staging_dir: Path, manifest: dict[str, Any]) -> None:
    refs: list[str] = [
        manifest["benchmark"]["file"],
        manifest["benchmark"]["js_file"],
    ]
    for ind in manifest["indicators"]:
        refs.append(ind["file"])
        refs.append(ind["js_file"])
    missing = [rel for rel in refs if not (staging_dir / rel).is_file()]
    if missing:
        raise BuildError(f"Staged dist/ missing manifest-referenced files: {missing}")


def _dir_stats(root: Path) -> tuple[int, int]:
    files = 0
    total_bytes = 0
    for item in root.rglob("*"):
        if item.is_file():
            files += 1
            total_bytes += item.stat().st_size
    return files, total_bytes


def _atomic_swap(staging_dir: Path, out_dir: Path) -> None:
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    if not out_dir.exists():
        os.replace(staging_dir, out_dir)
        return

    backup_dir = out_dir.parent / f".{out_dir.name}.old.{os.getpid()}"
    if backup_dir.exists():
        shutil.rmtree(backup_dir)

    os.replace(out_dir, backup_dir)
    try:
        os.replace(staging_dir, out_dir)
    except Exception:
        # Roll back previous healthy dist/ if swap fails
        if not out_dir.exists() and backup_dir.exists():
            os.replace(backup_dir, out_dir)
        raise
    else:
        shutil.rmtree(backup_dir, ignore_errors=True)


def build_site(
    conn: sqlite3.Connection,
    *,
    out_dir: Path = DIST_DIR,
    web_dir: Path = WEB_DIR,
    content_dir: Path = CONTENT_DIR,
    force: bool = False,
    schema_dir: Path = SCHEMA_DIR,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build complete pure-static bundle into *out_dir* atomically.

    Returns ``{"files": n, "bytes": n, "dist": str, "build_id": str}``.
    Never mutates an existing ``out_dir`` if any validation or build step fails.
    """
    out_path = Path(out_dir).resolve()
    web_path = Path(web_dir).resolve()
    content_path = Path(content_dir).resolve()
    schema_path = Path(schema_dir).resolve()

    # 1. Enforce validation gate unless force=True
    _check_validation_gate(conn, force=force)

    # 2. Assemble all payloads from SQLite + content/
    payloads = assemble_all_payloads(conn, content_dir=content_path, generated_at=generated_at)
    manifest = payloads["manifest"]
    benchmark = payloads["benchmark"]
    indicators = payloads["indicators"]

    # 3. Validate every single payload against schemas/*.json BEFORE touching filesystem
    assert_valid(benchmark, "benchmark.schema.json", schema_dir=schema_path, label="benchmark.json")
    for meta in INDICATOR_META:
        ind_id = meta["id"]
        assert_valid(
            indicators[ind_id],
            "indicator.schema.json",
            schema_dir=schema_path,
            label=f"indicators/{ind_id}.json",
        )
    assert_valid(manifest, "manifest.schema.json", schema_dir=schema_path, label="manifest.json")

    # 4. Stage everything into sibling temporary directory (dist.build_tmp)
    staging_dir = out_path.parent / f"{out_path.name}.build_tmp"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 5. Write data JSON + .js twins
        data_dir = staging_dir / "data"
        manifest_json = dumps_json(manifest)
        _write_utf8(data_dir / "manifest.json", manifest_json)
        _write_utf8(data_dir / "manifest.js", make_js_twin("manifest", manifest_json))

        benchmark_json = dumps_json(benchmark)
        _write_utf8(data_dir / "benchmark.json", benchmark_json)
        _write_utf8(data_dir / "benchmark.js", make_js_twin("benchmark", benchmark_json))

        for meta in INDICATOR_META:
            ind_id = meta["id"]
            ind_json = dumps_json(indicators[ind_id])
            _write_utf8(data_dir / "indicators" / f"{ind_id}.json", ind_json)
            _write_utf8(data_dir / "indicators" / f"{ind_id}.js", make_js_twin(ind_id, ind_json))

        # 6. Copy web/ assets & stamp __BUILD_ID__
        _stage_web_assets(web_path, staging_dir, manifest["build_id"])

        # 7. Write Cloudflare/security _headers and robots.txt
        _write_utf8(staging_dir / "_headers", HEADERS_TEMPLATE)
        _write_utf8(staging_dir / "robots.txt", ROBOTS_TXT)

        # 8. Verify staged manifest references
        _verify_staged_manifest_refs(staging_dir, manifest)
        file_count, total_bytes = _dir_stats(staging_dir)

        # 9. Atomically swap staging_dir -> out_path
        _atomic_swap(staging_dir, out_path)
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    return {
        "files": file_count,
        "bytes": total_bytes,
        "dist": str(out_path),
        "build_id": manifest["build_id"],
    }
