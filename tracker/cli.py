"""Command-line interface for us-market-tracker (`python3 -m tracker <cmd>`)."""

from __future__ import annotations

import argparse
import functools
import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Sequence

from tracker import __version__, db
from tracker.builder.static_builder import build_site
from tracker.config import DB_PATH, DIST_DIR, SEED_DIR, SERIES
from tracker.fetchers import fetch_all
from tracker.fetchers.seed_loader import SeedError, export_seeds, import_seeds
from tracker.fetchers.stitcher import COMPOSITE_SPECS, StitchError, rebuild_composites
from tracker.indicators import compute_all
from tracker.validation.validator import run_validation


def _open_db(args: argparse.Namespace):
    db_path = Path(args.db) if getattr(args, "db", None) else DB_PATH
    return db.connect(db_path)


def _cmd_fetch(args: argparse.Namespace) -> int:
    only: list[str] | None = None
    if args.only:
        only = [part.strip() for part in args.only.split(",") if part.strip()]

    conn = _open_db(args)
    try:
        try:
            results = fetch_all(conn, from_raw=args.from_raw, only=only)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        any_failed = False
        for src, info in results.items():
            status = info["status"]
            rows = info.get("rows", 0)
            err = info.get("error")
            if status == "failed":
                any_failed = True
                print(f"[fetch] {src:10s} FAILED   rows={rows:<6d} error={err}", file=sys.stderr)
            else:
                print(f"[fetch] {src:10s} {status.upper():12s} rows={rows}")

        # Rebuild composites if components are present (or always on full fetch)
        components_present = all(
            db.series_span(conn, older_id) is not None and db.series_span(conn, newer_id) is not None
            for _, older_id, newer_id in COMPOSITE_SPECS
        )
        if components_present or only is None:
            try:
                stitch_res = rebuild_composites(conn)
                for cid, meta in stitch_res.items():
                    print(
                        f"[stitch] {cid:9s} OK           rows={meta['rows']} "
                        f"span={meta['first']}..{meta['last']} "
                        f"overlap={meta['overlap_days']}d max_diff={meta['max_abs_diff']:.6f}"
                    )
            except StitchError as exc:
                any_failed = True
                print(f"[stitch] FAILED: {exc}", file=sys.stderr)

        return 3 if any_failed else 0
    finally:
        conn.close()


def _cmd_seed(args: argparse.Namespace) -> int:
    conn = _open_db(args)
    seed_dir = Path(args.dir) if getattr(args, "dir", None) else SEED_DIR
    try:
        if args.seed_action == "export":
            res = export_seeds(conn, seed_dir=seed_dir)
            print(
                f"[seed export] OK: {res['series_count']} series exported to {res['seed_dir']} "
                f"at {res['exported_at']}"
            )
            return 0
        if args.seed_action == "import":
            res = import_seeds(conn, seed_dir=seed_dir, stitch=True)
            print(
                f"[seed import] OK: {res['series_count']} series "
                f"(inserted={res['inserted']}, updated={res['updated']}, unchanged={res['unchanged']}, "
                f"stitched={','.join(res['stitched']) or 'none'})"
            )
            return 0
        print(f"ERROR: Unknown seed action: {args.seed_action}", file=sys.stderr)
        return 1
    except SeedError as exc:
        print(f"[seed {args.seed_action}] FAILED: {exc}", file=sys.stderr)
        return 1
    except StitchError as exc:
        print(f"[seed {args.seed_action}] STITCH FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _cmd_compute(args: argparse.Namespace) -> int:
    conn = _open_db(args)
    try:
        results = compute_all(conn, as_of=args.as_of)
        for ind_id, res in results.items():
            as_of = res.get("as_of", "?") if isinstance(res, dict) else "?"
            regime = (res.get("regime") or {}).get("code", "?") if isinstance(res, dict) else "?"
            print(f"[compute] {ind_id:18s} as_of={as_of} regime={regime}")
        return 0
    except Exception as exc:
        print(f"[compute] FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _print_validation_report(report: Any) -> None:
    print(f"{'GATE':18s} {'SEV':6s} {'STATUS':6s} DETAILS")
    print("-" * 78)
    for g in report.gates:
        status = "PASS" if g["ok"] else "FAIL"
        details = "; ".join(g.get("details") or []) or "ok"
        print(f"{g['gate']:18s} {g['severity']:6s} {status:6s} {details}")


def _cmd_validate(args: argparse.Namespace) -> int:
    conn = _open_db(args)
    try:
        report = run_validation(conn, live_landmarks=not args.no_live_landmarks)
        _print_validation_report(report)
        if args.json:
            out_path = Path(args.json)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"[validate] Wrote JSON report to {out_path}")
        return 0 if report.ok else 2
    except Exception as exc:
        print(f"[validate] ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()


def _cmd_build(args: argparse.Namespace) -> int:
    conn = _open_db(args)
    try:
        res = build_site(
            conn,
            out_dir=Path(args.out),
            force=bool(args.force),
        )
        print(
            f"[build] OK: {res.get('files', '?')} files, "
            f"{res.get('bytes', '?')} bytes -> {res.get('dist', args.out)}"
        )
        return 0
    except Exception as exc:
        print(f"[build] FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _cmd_update(args: argparse.Namespace) -> int:
    fetch_ns = argparse.Namespace(db=args.db, from_raw=args.from_raw, only=None)
    fetch_rc = _cmd_fetch(fetch_ns)
    if fetch_rc == 1:
        return 1

    compute_ns = argparse.Namespace(db=args.db, as_of=None)
    compute_rc = _cmd_compute(compute_ns)
    if compute_rc != 0:
        return compute_rc

    validate_ns = argparse.Namespace(
        db=args.db,
        no_live_landmarks=args.no_live_landmarks,
        json=None,
    )
    validate_rc = _cmd_validate(validate_ns)
    if validate_rc != 0:
        print("[update] Stopped before build due to validation failure (existing dist/ kept).", file=sys.stderr)
        return 2

    build_ns = argparse.Namespace(
        db=args.db,
        offline=True,
        out=args.out,
        base_url="/",
        force=args.force,
    )
    build_rc = _cmd_build(build_ns)
    if build_rc != 0:
        return build_rc

    return fetch_rc  # 0 if all sources succeeded, 3 if partial fetch


class _StaticRequestHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".css": "text/css",
        ".html": "text/html",
        ".svg": "image/svg+xml",
    }


def _cmd_serve(args: argparse.Namespace) -> int:
    serve_dir = Path(args.dir).resolve()
    if not serve_dir.exists():
        print(f"[serve] Directory does not exist: {serve_dir}", file=sys.stderr)
        return 1

    handler = functools.partial(_StaticRequestHandler, directory=str(serve_dir))
    server = ThreadingHTTPServer((args.bind, args.port), handler)
    print(f"[serve] Serving {serve_dir} at http://{args.bind}:{args.port}/ (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[serve] Shutting down.")
    finally:
        server.server_close()
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    conn = _open_db(args)
    try:
        print(f"us-market-tracker v{__version__}  (DB: {args.db or DB_PATH})")
        print()
        print(f"{'SERIES_ID':22s} {'FREQ':4s} {'FIRST':10s} {'LAST':10s} {'ROWS':>6s} {'LATEST':>12s}  ORIGINS")
        print("-" * 92)
        for sid, meta in SERIES.items():
            span = db.series_span(conn, sid)
            latest = db.latest_obs(conn, sid)
            origin_rows = conn.execute(
                "SELECT origin, COUNT(*) AS n FROM observations WHERE series_id = ? GROUP BY origin ORDER BY origin",
                (sid,),
            ).fetchall()
            origins_str = ", ".join(f"{r['origin']}={r['n']}" for r in origin_rows) or "empty"
            if span is None or latest is None:
                print(f"{sid:22s} {meta['freq']:4s} {'-':10s} {'-':10s} {0:6d} {'-':>12s}  {origins_str}")
            else:
                first_d, last_d, count = span
                print(
                    f"{sid:22s} {meta['freq']:4s} {first_d:10s} {last_d:10s} "
                    f"{count:6d} {latest[1]:12.4f}  {origins_str}"
                )

        print()
        print(f"{'SOURCE':10s} {'LAST_SUCCESS':20s} {'LAST_ERROR'}")
        print("-" * 92)
        src_rows = conn.execute(
            "SELECT source_id, last_success_at, last_error FROM source_status ORDER BY source_id"
        ).fetchall()
        if not src_rows:
            print("(no source_status records)")
        else:
            for r in src_rows:
                print(
                    f"{r['source_id']:10s} {(r['last_success_at'] or '-'):20s} {r['last_error'] or '-'}"
                )
        return 0
    finally:
        conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m tracker",
        description="US Stock Market Macro Top/Bottom Tracker backend CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--db", default=None, help=f"Path to SQLite database (default: {DB_PATH})")

    sub = parser.add_subparsers(dest="command", required=True)

    # fetch
    p_fetch = sub.add_parser("fetch", help="Fetch raw series data and rebuild composite series.")
    p_fetch.add_argument("--from-raw", action="store_true", help="Re-parse data/raw/**/latest.* without network.")
    p_fetch.add_argument("--only", default=None, help="Comma-separated subset of sources (e.g. fred,cboe).")
    p_fetch.set_defaults(func=_cmd_fetch)

    # seed
    p_seed = sub.add_parser("seed", help="Export or import checksummed seed snapshots.")
    p_seed.add_argument("seed_action", choices=("export", "import"))
    p_seed.add_argument("--dir", default=None, help=f"Seed directory (default: {SEED_DIR})")
    p_seed.set_defaults(func=_cmd_seed)

    # compute
    p_compute = sub.add_parser("compute", help="Compute benchmark and indicators 0-6 into SQLite.")
    p_compute.add_argument("--as-of", default=None, help="Optional YYYY-MM-DD point-in-time cutoff.")
    p_compute.set_defaults(func=_cmd_compute)

    # validate
    p_val = sub.add_parser("validate", help="Run G1-G8 validation gates and historical landmarks.")
    p_val.add_argument("--no-live-landmarks", action="store_true", help="Skip live-sensitive landmark assertions.")
    p_val.add_argument("--json", default=None, help="Write JSON validation report to PATH.")
    p_val.set_defaults(func=_cmd_validate)

    # build
    p_build = sub.add_parser("build", help="Build pure-static site into dist/.")
    p_build.add_argument("--offline", action="store_true", help="Offline mode (default; build never uses network).")
    p_build.add_argument("--out", default=str(DIST_DIR), help=f"Output directory (default: {DIST_DIR})")
    p_build.add_argument("--base-url", default="/", help="Base URL prefix (default: /).")
    p_build.add_argument("--force", action="store_true", help="Build even if latest validation run failed.")
    p_build.set_defaults(func=_cmd_build)

    # update
    p_upd = sub.add_parser("update", help="Full pipeline: fetch -> compute -> validate -> build.")
    p_upd.add_argument("--from-raw", action="store_true", help="Use local raw snapshots instead of live network.")
    p_upd.add_argument("--out", default=str(DIST_DIR), help=f"Output directory (default: {DIST_DIR})")
    p_upd.add_argument("--no-live-landmarks", action="store_true", help="Skip live-sensitive landmark assertions.")
    p_upd.add_argument("--force", action="store_true", help="Force build despite warnings.")
    p_upd.set_defaults(func=_cmd_update)

    # serve
    p_srv = sub.add_parser("serve", help="Serve dist/ locally over HTTP with proper MIME types.")
    p_srv.add_argument("--port", type=int, default=8080, help="Port to bind (default: 8080).")
    p_srv.add_argument("--bind", default="127.0.0.1", help="Host address to bind (default: 127.0.0.1).")
    p_srv.add_argument("--dir", default=str(DIST_DIR), help=f"Directory to serve (default: {DIST_DIR})")
    p_srv.set_defaults(func=_cmd_serve)

    # status
    p_st = sub.add_parser("status", help="Show per-series spans, latest readings, origins, and source status.")
    p_st.set_defaults(func=_cmd_status)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
