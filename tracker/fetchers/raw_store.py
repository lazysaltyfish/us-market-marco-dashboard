"""Raw snapshot storage with SHA-256 checksums and latest pointers."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tracker.config import RAW_DIR, ROOT


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def save(
    source_id: str,
    key: str,
    body: bytes,
    ext: str,
    *,
    url: str = "",
    http_status: int | None = 200,
    etag: str | None = None,
    last_modified: str | None = None,
    fetched_at: str | None = None,
    raw_dir: Path | None = None,
    root_dir: Path | None = None,
) -> tuple[str, str, int]:
    """Save raw snapshot under data/raw/<source_id>/<key>/<timestamp>.<ext> plus latest.<ext> & latest.meta.json.

    Returns (rel_path, sha256, nbytes).
    """
    base_raw = Path(raw_dir) if raw_dir is not None else RAW_DIR
    base_root = Path(root_dir) if root_dir is not None else ROOT
    clean_ext = ext.lstrip(".")
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    iso_ts = fetched_at or now.strftime("%Y-%m-%dT%H:%M:%SZ")

    target_dir = base_raw / source_id / key
    target_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = target_dir / f"{stamp}.{clean_ext}"
    # Avoid overwriting if two saves occur in the same second
    if snapshot_path.exists():
        suffix = 1
        while (target_dir / f"{stamp}_{suffix}.{clean_ext}").exists():
            suffix += 1
        snapshot_path = target_dir / f"{stamp}_{suffix}.{clean_ext}"

    latest_path = target_dir / f"latest.{clean_ext}"
    meta_path = target_dir / "latest.meta.json"

    digest = sha256_bytes(body)
    nbytes = len(body)

    snapshot_path.write_bytes(body)
    latest_path.write_bytes(body)

    try:
        rel_path = snapshot_path.resolve().relative_to(base_root.resolve()).as_posix()
    except ValueError:
        rel_path = snapshot_path.as_posix()

    meta: dict[str, Any] = {
        "url": url,
        "sha256": digest,
        "bytes": nbytes,
        "fetched_at": iso_ts,
        "etag": etag,
        "last_modified": last_modified,
        "http_status": http_status,
        "rel_path": rel_path,
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return rel_path, digest, nbytes


def load_latest(
    source_id: str,
    key: str,
    ext: str,
    *,
    raw_dir: Path | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Load latest.<ext> and latest.meta.json for a given (source_id, key)."""
    base_raw = Path(raw_dir) if raw_dir is not None else RAW_DIR
    clean_ext = ext.lstrip(".")
    target_dir = base_raw / source_id / key
    latest_path = target_dir / f"latest.{clean_ext}"
    meta_path = target_dir / "latest.meta.json"

    if not latest_path.exists():
        raise FileNotFoundError(f"Raw snapshot not found: {latest_path}")

    body = latest_path.read_bytes()
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    else:
        meta = {
            "url": "",
            "sha256": sha256_bytes(body),
            "bytes": len(body),
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "etag": None,
            "last_modified": None,
            "http_status": None,
            "rel_path": latest_path.as_posix(),
        }
    return body, meta
