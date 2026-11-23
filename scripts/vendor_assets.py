#!/usr/bin/env python3
"""Download and SHA-256 verify locally vendored Apache ECharts 6.1.0 assets.

Zero Node.js required. Downloads the official UMD bundle + Apache-2.0 LICENSE
into web/vendor/echarts/ and writes VERSION and SHA256SUMS.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.error
import urllib.request
from pathlib import Path

ECHARTS_VERSION = "6.1.0"
EXPECTED_JS_SHA256 = "b66b25aeb4df84e33199dc21694014d336d222cbd9deb0e5a7c14bd6aa0d0fd0"
EXPECTED_JS_BYTES = 1_121_883

JS_URLS = [
    f"https://cdn.jsdelivr.net/npm/echarts@{ECHARTS_VERSION}/dist/echarts.min.js",
    f"https://unpkg.com/echarts@{ECHARTS_VERSION}/dist/echarts.min.js",
]

LICENSE_URLS = [
    f"https://cdn.jsdelivr.net/npm/echarts@{ECHARTS_VERSION}/LICENSE",
    f"https://unpkg.com/echarts@{ECHARTS_VERSION}/LICENSE",
]

ROOT = Path(__file__).resolve().parents[1]
VENDOR_DIR = ROOT / "web" / "vendor" / "echarts"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) us-market-tracker/1.0"


def _download(urls: list[str], timeout: int = 60) -> tuple[bytes, str]:
    errors: list[str] = []
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    errors.append(f"{url}: HTTP {resp.status}")
                    continue
                data = resp.read()
                if not data:
                    errors.append(f"{url}: empty body")
                    continue
                return data, url
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append(f"{url}: {exc}")
    raise RuntimeError("All download mirrors failed:\n  " + "\n  ".join(errors))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_existing(vendor_dir: Path = VENDOR_DIR) -> bool:
    js_path = vendor_dir / "echarts.min.js"
    lic_path = vendor_dir / "LICENSE"
    if not (js_path.is_file() and lic_path.is_file()):
        return False
    js_bytes = js_path.read_bytes()
    return (
        len(js_bytes) == EXPECTED_JS_BYTES
        and _sha256(js_bytes) == EXPECTED_JS_SHA256
    )


def vendor_echarts(vendor_dir: Path = VENDOR_DIR, force: bool = False) -> None:
    vendor_dir.mkdir(parents=True, exist_ok=True)
    js_path = vendor_dir / "echarts.min.js"
    lic_path = vendor_dir / "LICENSE"
    ver_path = vendor_dir / "VERSION"
    sums_path = vendor_dir / "SHA256SUMS"

    if not force and verify_existing(vendor_dir):
        js_bytes = js_path.read_bytes()
        lic_bytes = lic_path.read_bytes()
        print(f"ECharts {ECHARTS_VERSION} already vendored and SHA-256 verified.")
    else:
        print(f"Downloading Apache ECharts {ECHARTS_VERSION}...")
        js_bytes, js_src = _download(JS_URLS)
        actual_sha = _sha256(js_bytes)
        if len(js_bytes) != EXPECTED_JS_BYTES or actual_sha != EXPECTED_JS_SHA256:
            raise RuntimeError(
                f"SHA-256 / size mismatch for echarts.min.js from {js_src}:\n"
                f"  expected: {EXPECTED_JS_SHA256} ({EXPECTED_JS_BYTES} bytes)\n"
                f"  actual:   {actual_sha} ({len(js_bytes)} bytes)"
            )
        print(f"  echarts.min.js verified from {js_src} ({len(js_bytes)} bytes)")

        lic_bytes, lic_src = _download(LICENSE_URLS)
        if b"Apache License" not in lic_bytes:
            raise RuntimeError(f"Unexpected LICENSE content from {lic_src}")
        print(f"  LICENSE downloaded from {lic_src} ({len(lic_bytes)} bytes)")

        js_path.write_bytes(js_bytes)
        lic_path.write_bytes(lic_bytes)

    ver_path.write_text(f"{ECHARTS_VERSION}\n", encoding="utf-8")
    sums_content = (
        f"{_sha256(js_bytes)}  echarts.min.js\n"
        f"{_sha256(lic_bytes)}  LICENSE\n"
    )
    sums_path.write_text(sums_content, encoding="utf-8")
    print(f"Wrote {vendor_dir}/{{echarts.min.js,LICENSE,VERSION,SHA256SUMS}}")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    force = "--force" in args
    check_only = "--check" in args
    if check_only:
        if verify_existing():
            print(f"OK: ECharts {ECHARTS_VERSION} matches SHA-256 {EXPECTED_JS_SHA256}")
            return 0
        print("FAIL: vendored ECharts missing or checksum mismatch", file=sys.stderr)
        return 1
    vendor_echarts(force=force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
