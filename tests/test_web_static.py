"""Static frontend verification tests.

Pure Python stdlib checks: zero Node.js, zero network access.
"""

from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"
DIST_DIR = ROOT / "dist"

EXPECTED_ECHARTS_VERSION = "6.1.0"
EXPECTED_ECHARTS_SHA256 = "b66b25aeb4df84e33199dc21694014d336d222cbd9deb0e5a7c14bd6aa0d0fd0"
EXPECTED_ECHARTS_BYTES = 1_121_883

EXPECTED_SCRIPT_ORDER = [
    "./assets/vendor/echarts/echarts.min.js",
    "./assets/js/formatters.js",
    "./assets/js/data-loader.js",
    "./assets/js/sparkline-svg.js",
    "./assets/js/chart-helpers.js",
    "./assets/js/shared-panels.js",
    "./assets/js/views/view-0-buffett.js",
    "./assets/js/views/view-1-shiller-ecy.js",
    "./assets/js/views/view-2-yield-curve.js",
    "./assets/js/views/view-3-hy-oas.js",
    "./assets/js/views/view-4-vix-term.js",
    "./assets/js/views/view-5-net-liquidity.js",
    "./assets/js/views/view-6-margin-debt.js",
    "./assets/js/app.js",
]

REQUIRED_IDS = {
    "app-header",
    "synthesis-banner",
    "toggle-spx",
    "toggle-events",
    "toggle-theme",
    "card-strip",
    "stage",
    "view-head",
    "view-widget",
    "view-controls",
    "view-chart",
    "panel-guide",
    "panel-extremes",
    "panel-reviews",
    "app-footer",
}

VIEW_SPECS = [
    ("0-buffett", "view-0-buffett.js"),
    ("1-shiller-ecy", "view-1-shiller-ecy.js"),
    ("2-yield-curve", "view-2-yield-curve.js"),
    ("3-hy-oas", "view-3-hy-oas.js"),
    ("4-vix-term", "view-4-vix-term.js"),
    ("5-net-liquidity", "view-5-net-liquidity.js"),
    ("6-margin-debt", "view-6-margin-debt.js"),
]


class IndexHTMLInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.scripts: list[dict[str, str | None]] = []
        self.links: list[dict[str, str | None]] = []
        self.metas: list[dict[str, str | None]] = []
        self.inline_event_attrs: list[tuple[str, str]] = []
        self.has_noscript = False
        self._in_script = False
        self.inline_script_bodies: list[str] = []
        self._cur_script_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if "id" in attr_map and attr_map["id"]:
            self.ids.add(attr_map["id"])
        for k, _v in attrs:
            if k.lower().startswith("on"):
                self.inline_event_attrs.append((tag, k))
        if tag == "noscript":
            self.has_noscript = True
        elif tag == "meta":
            self.metas.append(attr_map)
        elif tag == "link":
            self.links.append(attr_map)
        elif tag == "script":
            self.scripts.append(attr_map)
            self._in_script = True
            self._cur_script_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._cur_script_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_script:
            body = "".join(self._cur_script_chunks).strip()
            if body:
                self.inline_script_bodies.append(body)
            self._in_script = False
            self._cur_script_chunks = []


def _strip_query(url: str) -> str:
    return url.split("?", 1)[0]


def test_index_html_structure_csp_and_relative_assets() -> None:
    index_path = WEB_DIR / "index.html"
    assert index_path.is_file(), "web/index.html missing"
    html_text = index_path.read_text(encoding="utf-8")

    parser = IndexHTMLInspector()
    parser.feed(html_text)

    # Skeleton IDs
    missing_ids = REQUIRED_IDS - parser.ids
    assert not missing_ids, f"Missing required skeleton IDs: {sorted(missing_ids)}"
    assert parser.has_noscript, "Missing <noscript> fallback in web/index.html"

    # Build meta tag
    build_metas = [m for m in parser.metas if m.get("name") == "usmt-build"]
    assert build_metas and build_metas[0].get("content") == "__BUILD_ID__", (
        'Expected <meta name="usmt-build" content="__BUILD_ID__">'
    )

    # Strict CSP compliance: no inline scripts, no inline on* attributes, no type=module
    assert not parser.inline_script_bodies, f"Inline <script> body forbidden: {parser.inline_script_bodies}"
    assert not parser.inline_event_attrs, f"Inline event handler attrs forbidden: {parser.inline_event_attrs}"

    script_paths: list[str] = []
    for sc in parser.scripts:
        assert sc.get("type") != "module", "type='module' is forbidden (breaks file://)"
        assert "defer" in sc, f"Expected defer on script: {sc}"
        src = sc.get("src") or ""
        assert src.startswith("./assets/"), f"Script src must be relative './assets/...': {src}"
        clean = _strip_query(src)
        script_paths.append(clean)
        rel_web = clean[len("./assets/"):]
        assert (WEB_DIR / rel_web).is_file(), f"Missing web source file for {src}: {WEB_DIR / rel_web}"

    assert script_paths == EXPECTED_SCRIPT_ORDER, (
        f"Script load order mismatch:\n  actual:   {script_paths}\n  expected: {EXPECTED_SCRIPT_ORDER}"
    )

    for lk in parser.links:
        href = lk.get("href") or ""
        assert href.startswith("./assets/"), f"Link href must be relative './assets/...': {href}"
        rel_web = _strip_query(href)[len("./assets/"):]
        assert (WEB_DIR / rel_web).is_file(), f"Missing web stylesheet for {href}: {WEB_DIR / rel_web}"

    # If dist/index.html has been built, validate built paths too
    dist_index = DIST_DIR / "index.html"
    if dist_index.is_file():
        dist_text = dist_index.read_text(encoding="utf-8")
        assert "__BUILD_ID__" not in dist_text, "Unreplaced __BUILD_ID__ in dist/index.html"
        dp = IndexHTMLInspector()
        dp.feed(dist_text)
        for sc in dp.scripts:
            src = _strip_query(sc.get("src") or "")
            assert not src.startswith("/"), f"Non-relative src in dist/index.html: {src}"
            assert (DIST_DIR / src).is_file(), f"Missing built script: {DIST_DIR / src}"
        for lk in dp.links:
            href = _strip_query(lk.get("href") or "")
            assert not href.startswith("/"), f"Non-relative href in dist/index.html: {href}"
            assert (DIST_DIR / href).is_file(), f"Missing built link target: {DIST_DIR / href}"


def test_no_external_urls_in_web() -> None:
    url_re = re.compile(r"https?://[^\s\"')>]+", re.IGNORECASE)
    allowed_vendor_prefixes = (
        "http://www.apache.org/licenses/",
        "https://github.com/ecomfe/zrender/",
        "http://www.w3.org/",
    )

    for path in sorted(WEB_DIR.rglob("*")):
        if not path.is_file():
            continue
        if path.name in {"LICENSE", "VERSION", "SHA256SUMS"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        matches = url_re.findall(text)
        if not matches:
            continue
        if "vendor" in path.parts:
            bad = [u for u in matches if not u.startswith(allowed_vendor_prefixes)]
            assert not bad, f"Unexpected external URLs in vendored {path}: {bad}"
        else:
            raise AssertionError(f"External URL found in authored web file {path}: {matches}")


def test_vendored_echarts_checksums() -> None:
    vendor_dir = WEB_DIR / "vendor" / "echarts"
    sums_file = vendor_dir / "SHA256SUMS"
    ver_file = vendor_dir / "VERSION"
    js_file = vendor_dir / "echarts.min.js"

    assert sums_file.is_file(), "Missing web/vendor/echarts/SHA256SUMS"
    assert ver_file.is_file() and ver_file.read_text(encoding="utf-8").strip() == EXPECTED_ECHARTS_VERSION
    assert js_file.is_file(), "Missing web/vendor/echarts/echarts.min.js"

    js_bytes = js_file.read_bytes()
    assert len(js_bytes) == EXPECTED_ECHARTS_BYTES
    assert hashlib.sha256(js_bytes).hexdigest() == EXPECTED_ECHARTS_SHA256

    entries = [line.strip() for line in sums_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert entries, "SHA256SUMS is empty"
    checked: set[str] = set()
    for line in entries:
        digest, filename = re.split(r"\s+", line, maxsplit=1)
        target = vendor_dir / filename
        assert target.is_file(), f"File listed in SHA256SUMS missing: {target}"
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual == digest, f"Checksum mismatch for {filename}: {actual} != {digest}"
        checked.add(filename)

    assert "echarts.min.js" in checked and "LICENSE" in checked


def test_all_seven_views_register_usmt_views() -> None:
    views_dir = WEB_DIR / "js" / "views"
    for ind_id, filename in VIEW_SPECS:
        path = views_dir / filename
        assert path.is_file(), f"Missing view file: {path}"
        src = path.read_text(encoding="utf-8")
        assert f'USMT.views["{ind_id}"]' in src, f'{filename} must register USMT.views["{ind_id}"]'
        for method in ("mount", "update", "focusDate", "unmount"):
            assert re.search(rf"\b{method}\s*:", src), f"{filename} missing method '{method}'"


def test_shared_panels_uses_textcontent_only() -> None:
    src = (WEB_DIR / "js" / "shared-panels.js").read_text(encoding="utf-8")
    assert ".innerHTML" not in src, "shared-panels.js must use textContent, never innerHTML"


def _check_js_lexical_balance(src: str, filename: str) -> None:
    """Pure-Python balanced delimiter & string/comment scanner for authored JS files."""
    i = 0
    n = len(src)
    stack: list[tuple[str, int]] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")": "(", "]": "[", "}": "{"}
    line = 1
    in_regex_ok = True

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""

        if ch == "\n":
            line += 1
            i += 1
            continue

        # Single-line comment
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
            continue

        # Block comment
        if ch == "/" and nxt == "*":
            i += 2
            closed = False
            while i + 1 < n:
                if src[i] == "\n":
                    line += 1
                if src[i] == "*" and src[i + 1] == "/":
                    i += 2
                    closed = True
                    break
                i += 1
            assert closed, f"{filename}: unterminated block comment"
            continue

        # Strings
        if ch in ("'", '"', "`"):
            quote = ch
            start_line = line
            i += 1
            closed = False
            while i < n:
                c = src[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "\n":
                    assert quote == "`", f"{filename}:{start_line}: unterminated string"
                    line += 1
                if c == quote:
                    i += 1
                    closed = True
                    break
                i += 1
            assert closed, f"{filename}:{start_line}: unterminated string"
            in_regex_ok = False
            continue

        # Regex literal heuristic (after operator/open-paren/comma/return)
        if ch == "/" and in_regex_ok:
            start_line = line
            i += 1
            in_class = False
            closed = False
            while i < n and src[i] != "\n":
                c = src[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    i += 1
                    while i < n and src[i].isalpha():
                        i += 1
                    closed = True
                    break
                i += 1
            assert closed, f"{filename}:{start_line}: unterminated regex literal"
            in_regex_ok = False
            continue

        if ch in pairs:
            stack.append((ch, line))
            in_regex_ok = True
        elif ch in closing:
            assert stack, f"{filename}:{line}: unmatched '{ch}'"
            top, top_line = stack.pop()
            assert top == closing[ch], f"{filename}:{line}: mismatched '{top}' (line {top_line}) vs '{ch}'"
            in_regex_ok = ch == "}"
        elif ch in " \t\r":
            pass
        elif ch in "=,;:?!+-*%&|^~<>":
            in_regex_ok = True
        elif ch.isalnum() or ch in "_$":
            start = i
            while i < n and (src[i].isalnum() or src[i] in "_$"):
                i += 1
            word = src[start:i]
            in_regex_ok = word in {"return", "case", "typeof", "in", "instanceof", "throw", "new"}
            continue
        else:
            in_regex_ok = False
        i += 1

    assert not stack, f"{filename}: unclosed delimiters: {stack}"


def test_authored_js_lexical_sanity_and_no_es_modules() -> None:
    js_files = sorted((WEB_DIR / "js").rglob("*.js"))
    assert len(js_files) == 13, f"Expected 13 authored JS files, found {len(js_files)}"
    for path in js_files:
        src = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|export)\s+", src, re.MULTILINE), (
            f"ES module syntax forbidden in {path}"
        )
        _check_js_lexical_balance(src, str(path.relative_to(ROOT)))
