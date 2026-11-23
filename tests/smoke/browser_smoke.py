"""Headless Firefox (WebDriver BiDi) browser smoke tests for dist/.

Runs with zero external test dependencies (Python 3 stdlib + system firefox).
Execute explicitly via:
    .venv/bin/pytest -v -m browser tests/smoke/browser_smoke.py

Set USMT_SCREENSHOT_DIR=/tmp/some_dir to also capture visual-inspection PNGs.
"""

from __future__ import annotations

import base64
import functools
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DIST_DIR = REPO_ROOT / "dist"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _extract_csp_from_headers(headers_path: Path) -> str | None:
    if not headers_path.exists():
        return None
    for line in headers_path.read_text("utf-8").splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("content-security-policy:"):
            return stripped.split(":", 1)[1].strip()
    return None


class _CspStaticHandler(SimpleHTTPRequestHandler):
    """Static handler mirroring `tracker serve` MIME types + dist/_headers CSP."""

    csp_header: str | None = None
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".css": "text/css",
        ".html": "text/html",
        ".svg": "image/svg+xml",
    }

    def end_headers(self) -> None:
        if self.csp_header:
            self.send_header("Content-Security-Policy", self.csp_header)
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _LocalStaticServer:
    def __init__(self, directory: Path, *, csp: str | None = None) -> None:
        self.directory = directory
        self.port = _find_free_port()
        handler_cls = type(
            "_BoundCspHandler",
            (_CspStaticHandler,),
            {"csp_header": csp},
        )
        handler = functools.partial(handler_cls, directory=str(directory))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> "_LocalStaticServer":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class FirefoxBiDiSession:
    """Minimal pure-stdlib RFC6455 WebDriver BiDi client for headless Firefox."""

    def __init__(self) -> None:
        self._firefox = shutil.which("firefox") or shutil.which("firefox-esr")
        if not self._firefox:
            pytest.skip("firefox binary not available on PATH")
        self._tmp_profile = tempfile.TemporaryDirectory(prefix="usmt_ff_prof_")
        self._port = _find_free_port()
        self._proc: subprocess.Popen[str] | None = None
        self._sock: socket.socket | None = None
        self._rx = bytearray()
        self._next_id = 0
        self.context: str = ""
        self.console_errors: list[dict[str, Any]] = []
        self.js_exceptions: list[dict[str, Any]] = []
        self.requests: list[str] = []

    def __enter__(self) -> "FirefoxBiDiSession":
        # Prevent Firefox from fetching distro startpage / telemetry / captive portal in tests
        user_js = Path(self._tmp_profile.name) / "user.js"
        user_js.write_text(
            "\n".join(
                [
                    'user_pref("browser.startup.page", 0);',
                    'user_pref("browser.startup.homepage", "about:blank");',
                    'user_pref("startup.homepage_welcome_url", "");',
                    'user_pref("startup.homepage_override_url", "");',
                    'user_pref("browser.aboutwelcome.enabled", false);',
                    'user_pref("datareporting.policy.firstRunURL", "");',
                    'user_pref("network.captive-portal-service.enabled", false);',
                    'user_pref("network.connectivity-service.enabled", false);',
                    'user_pref("browser.newtabpage.activity-stream.feeds.topsites", false);',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        self._proc = subprocess.Popen(
            [
                self._firefox,
                "--headless",
                "--no-remote",
                "--profile",
                self._tmp_profile.name,
                "--remote-debugging-port",
                str(self._port),
                "about:blank",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                sock = socket.create_connection(("127.0.0.1", self._port), timeout=1.0)
                sock.settimeout(25.0)
                self._sock = sock
                break
            except OSError:
                if self._proc.poll() is not None:
                    stderr = self._proc.stderr.read() if self._proc.stderr else ""
                    raise RuntimeError(f"Firefox exited early ({self._proc.returncode}): {stderr}")
                time.sleep(0.1)
        if self._sock is None:
            raise RuntimeError(f"Timed out connecting to Firefox BiDi port {self._port}")

        self._ws_handshake()
        self.cmd("session.new", {"capabilities": {}})
        tree = self.cmd("browsingContext.getTree", {})
        self.context = tree["contexts"][0]["context"]
        self.cmd(
            "session.subscribe",
            {
                "events": [
                    "log.entryAdded",
                    "network.beforeRequestSent",
                ]
            },
        )
        return self

    def __exit__(self, *args: Any) -> None:
        try:
            if self._sock is not None:
                try:
                    self.cmd("session.end", {})
                except Exception:
                    pass
                try:
                    self._sock.close()
                except Exception:
                    pass
        finally:
            if self._proc is not None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=5)
            self._tmp_profile.cleanup()

    def _ws_handshake(self) -> None:
        assert self._sock is not None
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /session HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self._port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise EOFError("WebSocket handshake closed unexpectedly")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        status_line = head.splitlines()[0].decode("ascii", errors="replace")
        if "101" not in status_line:
            raise RuntimeError(f"WebSocket upgrade failed: {status_line}")
        self._rx.extend(rest)

    def _ws_send(self, obj: dict[str, Any]) -> None:
        assert self._sock is not None
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        while len(self._rx) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise EOFError("WebSocket closed")
            self._rx.extend(chunk)
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def _ws_recv(self) -> dict[str, Any]:
        fragments = bytearray()
        while True:
            b1, b2 = self._recv_exact(2)
            fin = (b1 & 0x80) != 0
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            data = self._recv_exact(ln)
            if mask is not None:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                raise EOFError("WebSocket close frame")
            if opcode == 0x9:  # ping
                continue
            if opcode == 0xA:  # pong
                continue
            fragments.extend(data)
            if fin:
                return json.loads(fragments.decode("utf-8"))

    def _record_event(self, msg: dict[str, Any]) -> None:
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "log.entryAdded":
            level = params.get("level")
            etype = params.get("type")
            text = params.get("text") or ""
            if etype == "javascript" or level == "error":
                entry = {"type": etype, "level": level, "text": text}
                if etype == "javascript":
                    self.js_exceptions.append(entry)
                else:
                    self.console_errors.append(entry)
        elif method == "network.beforeRequestSent":
            url = (params.get("request") or {}).get("url")
            if url:
                self.requests.append(str(url))

    def cmd(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        req_id = self._next_id
        self._ws_send({"id": req_id, "method": method, "params": params})
        while True:
            msg = self._ws_recv()
            if msg.get("type") == "event":
                self._record_event(msg)
                continue
            if msg.get("id") == req_id:
                if msg.get("type") == "error":
                    raise RuntimeError(f"BiDi {method} error: {msg}")
                return msg.get("result") or {}

    def clear_logs(self) -> None:
        self.console_errors.clear()
        self.js_exceptions.clear()
        self.requests.clear()

    def set_viewport(self, width: int, height: int) -> None:
        self.cmd(
            "browsingContext.setViewport",
            {"context": self.context, "viewport": {"width": width, "height": height}},
        )

    def navigate(self, url: str) -> None:
        self.cmd(
            "browsingContext.navigate",
            {"context": self.context, "url": url, "wait": "complete"},
        )

    def eval_json(self, js_expr: str) -> Any:
        """Evaluate JS expression returning JSON-serializable value."""
        res = self.cmd(
            "script.evaluate",
            {
                "expression": f"JSON.stringify((function(){{ return ({js_expr}); }})())",
                "target": {"context": self.context},
                "awaitPromise": True,
                "resultOwnership": "none",
            },
        )
        if res.get("type") == "exception":
            raise RuntimeError(f"JS exception: {res.get('exceptionDetails')}")
        val = (res.get("result") or {}).get("value")
        if val is None:
            return None
        return json.loads(val)

    def wait_for(self, js_predicate: str, timeout: float = 10.0, poll: float = 0.08) -> Any:
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = self.eval_json(js_predicate)
            if last:
                return last
            time.sleep(poll)
        raise TimeoutError(f"Timed out waiting for predicate: {js_predicate} (last={last!r})")

    def press_key(self, key: str) -> None:
        self.cmd(
            "input.performActions",
            {
                "context": self.context,
                "actions": [
                    {
                        "type": "key",
                        "id": "kbd",
                        "actions": [
                            {"type": "keyDown", "value": key},
                            {"type": "keyUp", "value": key},
                        ],
                    }
                ],
            },
        )

    def screenshot(self, out_path: Path, *, full_page: bool = False) -> None:
        params: dict[str, Any] = {"context": self.context}
        if full_page:
            params["origin"] = "document"
        res = self.cmd("browsingContext.captureScreenshot", params)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(res["data"]))


def _format_expected_primary(ind_id: str, primary_metric: str, val: float) -> str:
    """Mirror web/js/formatters.js metricValue() for primary metrics."""
    if ind_id == "0-buffett":
        return f"{val:.1f}%"
    if ind_id == "1-shiller-ecy":
        return f"{val:.2f}%"
    if ind_id == "2-yield-curve":
        sign = "+" if val > 0 else ""
        return f"{sign}{val:.2f}%"
    if ind_id == "3-hy-oas":
        return f"{val:.2f}%"
    if ind_id == "4-vix-term":
        return f"{val:.3f}"
    if ind_id == "5-net-liquidity":
        t = val / 1000.0
        prefix = "-$" if t < 0 else "$"
        return f"{prefix}{abs(t):.2f}T"
    if ind_id == "6-margin-debt":
        sign = "+" if val > 0 else ""
        return f"{sign}{val:.1f}%"
    raise AssertionError(f"Unknown indicator {ind_id}")


PRIMARY_METRICS = {
    "0-buffett": "ratio",
    "1-shiller-ecy": "ecy",
    "2-yield-curve": "s10y2y",
    "3-hy-oas": "oas",
    "4-vix-term": "ratio",
    "5-net-liquidity": "netliq_b",
    "6-margin-debt": "yoy",
}


def _wait_view_ready(ff: FirefoxBiDiSession, expected_id: str) -> dict[str, Any]:
    return ff.wait_for(
        f"""(() => {{
            const st = window.USMT && window.USMT.app && window.USMT.app.getState();
            if (!st || st.activeId !== {json.dumps(expected_id)} || !st.activePayload || st.activePayload.id !== {json.dumps(expected_id)}) return null;
            const canvas = document.querySelector('#view-chart canvas');
            const widget = document.getElementById('view-widget');
            const guide = document.getElementById('panel-guide');
            const ext = document.getElementById('panel-extremes');
            const rev = document.getElementById('panel-reviews');
            if (!canvas || !widget || !widget.children.length) return null;
            const rect = canvas.getBoundingClientRect();
            if (rect.width < 100 || rect.height < 100) return null;
            if (!guide || !ext || !rev) return null;
            return {{
                id: st.activeId,
                hash: location.hash,
                theme: document.documentElement.getAttribute('data-theme'),
                bigValue: (document.querySelector('#view-head .view-big-value') || {{}}).textContent || '',
                widgetTextLen: widget.textContent.trim().length,
                canvasW: Math.round(rect.width),
                canvasH: Math.round(rect.height),
                guideCards: guide.querySelectorAll('.guide-card').length,
                extremesRows: ext.querySelectorAll('tbody tr:not(.row-current)').length,
                extremesTotalRows: ext.querySelectorAll('tbody tr').length,
                reviewCards: rev.querySelectorAll('.review-card').length,
                errorVisible: !document.getElementById('error-banner').hidden,
                scrollWidth: document.documentElement.scrollWidth,
                innerWidth: window.innerWidth,
            }};
        }})()""",
        timeout=12.0,
    )


def _assert_no_browser_errors(ff: FirefoxBiDiSession, context_label: str) -> None:
    assert ff.console_errors == [], f"Console errors during {context_label}: {ff.console_errors}"
    assert ff.js_exceptions == [], f"Uncaught JS exceptions during {context_label}: {ff.js_exceptions}"


@pytest.mark.browser
def test_http_csp_all_views_interactions_and_responsive() -> None:
    """Verify HTTP serving with strict _headers CSP, all 7 views, shortcuts, toggles, jumps, and mobile."""
    assert (DIST_DIR / "index.html").exists(), "Run `tracker build` before browser smoke tests"
    manifest = json.loads((DIST_DIR / "data/manifest.json").read_text("utf-8"))
    csp = _extract_csp_from_headers(DIST_DIR / "_headers")
    assert csp and "script-src 'self'" in csp
    shot_dir = Path(os.environ["USMT_SCREENSHOT_DIR"]) if os.environ.get("USMT_SCREENSHOT_DIR") else None

    with _LocalStaticServer(DIST_DIR, csp=csp) as srv, FirefoxBiDiSession() as ff:
        ff.set_viewport(1440, 900)
        ff.clear_logs()
        ff.navigate(f"{srv.base_url}/")
        first = _wait_view_ready(ff, "0-buffett")
        assert first["errorVisible"] is False
        assert first["hash"] == "#0-buffett"

        # 1. Verify synthesis banner + all 7 cards match manifest.json + valid inline SVG sparklines
        cards_info = ff.eval_json(
            """(() => {
                const cards = Array.from(document.querySelectorAll('#card-strip button.card[role="tab"]'));
                return {
                    synthText: (document.getElementById('synthesis-banner') || {}).textContent.trim(),
                    cards: cards.map(c => {
                        const svg = c.querySelector('svg.card-spark');
                        const rect = svg ? svg.getBoundingClientRect() : {width: 0, height: 0};
                        return {
                            id: c.getAttribute('data-id'),
                            selected: c.getAttribute('aria-selected'),
                            display: (c.querySelector('.card-value') || {}).textContent.trim(),
                            hasSvg: Boolean(svg),
                            svgW: Math.round(rect.width),
                            svgH: Math.round(rect.height),
                            svgShapes: svg ? svg.querySelectorAll('polyline, path, line, circle').length : 0,
                        };
                    }),
                };
            })()"""
        )
        assert manifest["synthesis"]["resonance_zh"] in cards_info["synthText"]
        assert len(cards_info["cards"]) == 7
        for idx, ind in enumerate(manifest["indicators"]):
            c = cards_info["cards"][idx]
            assert c["id"] == ind["id"]
            assert c["display"] == ind["card"]["display"], f"Card {ind['id']} mismatch"
            assert c["hasSvg"] and c["svgW"] > 50 and c["svgH"] > 15 and c["svgShapes"] >= 2
        assert cards_info["cards"][0]["selected"] == "true"

        # 2. Verify ALL 7 views via hash navigation + check stats[primary].current & DOM contract
        for ind in manifest["indicators"]:
            ind_id = ind["id"]
            payload = json.loads((DIST_DIR / ind["file"]).read_text("utf-8"))
            pm = PRIMARY_METRICS[ind_id]
            expected_current = _format_expected_primary(ind_id, pm, payload["stats"][pm]["current"])

            ff.eval_json(f"location.hash = {json.dumps('#' + ind_id)}")
            st = _wait_view_ready(ff, ind_id)
            assert st["errorVisible"] is False
            assert st["hash"] == f"#{ind_id}"
            assert st["bigValue"] == expected_current, f"{ind_id}: {st['bigValue']} != {expected_current}"
            assert st["widgetTextLen"] > 20
            assert st["canvasW"] >= 300 and st["canvasH"] >= 300
            assert st["guideCards"] == 3
            assert st["extremesRows"] >= 6, f"{ind_id} extremesRows={st['extremesRows']}"
            assert st["reviewCards"] >= 4, f"{ind_id} reviewCards={st['reviewCards']}"
            assert st["scrollWidth"] <= st["innerWidth"] + 2, f"{ind_id} horizontal overflow {st['scrollWidth']} > {st['innerWidth']}"

            if shot_dir:
                time.sleep(0.25)
                ff.screenshot(shot_dir / f"desktop_{ind_id}.png")
                # Scroll chart into view and capture chart+controls+extra cleanly
                ff.eval_json("document.getElementById('view-controls').scrollIntoView({behavior:'instant', block:'start'})")
                time.sleep(0.2)
                ff.screenshot(shot_dir / f"chart_{ind_id}.png")
                ff.eval_json("window.scrollTo(0, 0)")
                if ind_id == "3-hy-oas":
                    ff.screenshot(shot_dir / f"desktop_{ind_id}_full.png", full_page=True)

        # 3. Slug alias (#vix-term -> #4-vix-term) & digit alias (#0 -> #0-buffett)
        ff.eval_json("location.hash = '#vix-term'")
        st_slug = _wait_view_ready(ff, "4-vix-term")
        assert st_slug["hash"] == "#4-vix-term"

        ff.eval_json("location.hash = '#0'")
        st_digit = _wait_view_ready(ff, "0-buffett")
        assert st_digit["hash"] == "#0-buffett"

        # 4. Card click switching
        ff.eval_json("document.querySelector('#card-strip button[data-id=\"3-hy-oas\"]').click()")
        st_click = _wait_view_ready(ff, "3-hy-oas")
        assert st_click["hash"] == "#3-hy-oas"

        # 5. Keyboard shortcuts: '1'..'7', ArrowRight, ArrowLeft
        ff.eval_json("document.body.focus()")
        ff.press_key("6")  # index 5 -> 5-net-liquidity
        _wait_view_ready(ff, "5-net-liquidity")
        ff.press_key("\ue014")  # ArrowRight -> 6-margin-debt
        _wait_view_ready(ff, "6-margin-debt")
        ff.press_key("\ue012")  # ArrowLeft -> 5-net-liquidity
        _wait_view_ready(ff, "5-net-liquidity")
        ff.press_key("2")  # index 1 -> 1-shiller-ecy
        _wait_view_ready(ff, "1-shiller-ecy")

        # 6. Toggles: S&P 500 overlay, Event pins, Theme (Light -> Dark -> Light)
        spx_before = ff.eval_json("document.getElementById('toggle-spx').getAttribute('aria-pressed')")
        ff.eval_json("document.getElementById('toggle-spx').click()")
        spx_after = ff.eval_json("document.getElementById('toggle-spx').getAttribute('aria-pressed')")
        assert spx_after != spx_before

        evt_before = ff.eval_json("document.getElementById('toggle-events').getAttribute('aria-pressed')")
        ff.eval_json("document.getElementById('toggle-events').click()")
        evt_after = ff.eval_json("document.getElementById('toggle-events').getAttribute('aria-pressed')")
        assert evt_after != evt_before
        ff.eval_json("document.getElementById('toggle-events').click()")  # restore

        # Switch to #4 VIX Term & test Dark Mode + screenshot
        ff.eval_json("location.hash = '#4-vix-term'")
        _wait_view_ready(ff, "4-vix-term")
        ff.eval_json("document.getElementById('toggle-theme').click()")
        dark_st = _wait_view_ready(ff, "4-vix-term")
        assert dark_st["theme"] == "dark"
        if shot_dir:
            time.sleep(0.25)
            ff.eval_json("document.getElementById('view-controls').scrollIntoView({behavior:'instant', block:'start'})")
            time.sleep(0.2)
            ff.screenshot(shot_dir / "chart_4-vix-term_dark.png")
            ff.eval_json("window.scrollTo(0, 0)")

        # Verify navigating across views preserves dark mode (#2 yield curve)
        ff.eval_json("location.hash = '#2-yield-curve'")
        dark_yc = _wait_view_ready(ff, "2-yield-curve")
        assert dark_yc["theme"] == "dark"
        if shot_dir:
            time.sleep(0.25)
            ff.eval_json("document.getElementById('view-controls').scrollIntoView({behavior:'instant', block:'start'})")
            time.sleep(0.2)
            ff.screenshot(shot_dir / "chart_2-yield-curve_dark.png")
            ff.eval_json("window.scrollTo(0, 0)")

        ff.eval_json("document.getElementById('toggle-theme').click()")
        light_st = _wait_view_ready(ff, "2-yield-curve")
        assert light_st["theme"] == "light"

        # 7. [定位图表 ↗] jump from extremes table (test on #3 HY OAS)
        ff.eval_json("location.hash = '#3-hy-oas'")
        _wait_view_ready(ff, "3-hy-oas")
        loc_count = ff.eval_json(
            """(() => {
                const btns = Array.from(document.querySelectorAll('#panel-extremes .locate-btn'))
                    .filter(b => b.textContent.includes('定位图表'));
                if (btns.length > 0) btns[0].click();
                return btns.length;
            })()"""
        )
        assert loc_count >= 6
        time.sleep(0.3)

        # 8. Review filter + sort buttons
        ff.eval_json(
            """(() => {
                const fBtn = document.querySelector('#panel-reviews .review-filters button[data-filter="bottom"]');
                if (fBtn) fBtn.click();
                const allBtn = document.querySelector('#panel-reviews .review-filters button[data-filter="all"]');
                if (allBtn) allBtn.click();
                return true;
            })()"""
        )

        # 9. Zero external network requests!
        bad_urls = [u for u in ff.requests if not (u.startswith(srv.base_url + "/") or u.startswith("data:"))]
        assert bad_urls == [], f"Unexpected external network requests: {bad_urls}"
        _assert_no_browser_errors(ff, "HTTP desktop flow")

        # 10. Responsive mobile check (390x844)
        ff.set_viewport(390, 844)
        ff.eval_json("location.hash = '#4-vix-term'")
        mob = _wait_view_ready(ff, "4-vix-term")
        assert mob["canvasW"] >= 280 and mob["canvasH"] >= 250
        assert mob["scrollWidth"] <= mob["innerWidth"] + 2, f"Mobile horizontal overflow: {mob['scrollWidth']} > {mob['innerWidth']}"
        if shot_dir:
            time.sleep(0.3)
            ff.eval_json("document.getElementById('view-controls').scrollIntoView({behavior:'instant', block:'start'})")
            time.sleep(0.25)
            ff.screenshot(shot_dir / "mobile_chart_4-vix-term.png")
            ff.eval_json("window.scrollTo(0, 0)")
            ff.eval_json("location.hash = '#0-buffett'")
            _wait_view_ready(ff, "0-buffett")
            time.sleep(0.3)
            ff.screenshot(shot_dir / "mobile_0-buffett.png")

        _assert_no_browser_errors(ff, "HTTP mobile flow")


@pytest.mark.browser
def test_file_protocol_and_subpath_serving() -> None:
    """Verify file:///.../dist/index.html (.js twin loader) AND HTTP /dist/ sub-path serving."""
    assert (DIST_DIR / "index.html").exists()
    manifest = json.loads((DIST_DIR / "data/manifest.json").read_text("utf-8"))
    file_url = (DIST_DIR / "index.html").resolve().as_uri()

    with FirefoxBiDiSession() as ff:
        ff.set_viewport(1440, 900)
        ff.clear_logs()
        # Load file:// directly with slug alias #vix-term
        ff.navigate(f"{file_url}#vix-term")
        st = _wait_view_ready(ff, "4-vix-term")
        assert st["errorVisible"] is False
        assert st["hash"] == "#4-vix-term"

        # Switch across ALL 7 views under file:// protocol
        for ind in manifest["indicators"]:
            ff.eval_json(f"document.querySelector('#card-strip button[data-id=\"{ind['id']}\"]').click()")
            vst = _wait_view_ready(ff, ind["id"])
            assert vst["errorVisible"] is False
            assert vst["canvasW"] >= 300 and vst["canvasH"] >= 300

        bad_file_reqs = [u for u in ff.requests if not (u.startswith("file://") or u.startswith("data:"))]
        assert bad_file_reqs == [], f"Unexpected non-file requests under file://: {bad_file_reqs}"
        _assert_no_browser_errors(ff, "file:// all 7 views")

        # Sub-path serving from repo root: http://127.0.0.1:<port>/dist/#yield-curve
        ff.clear_logs()
        with _LocalStaticServer(REPO_ROOT) as root_srv:
            ff.navigate(f"{root_srv.base_url}/dist/#yield-curve")
            sub = _wait_view_ready(ff, "2-yield-curve")
            assert sub["errorVisible"] is False
            assert sub["hash"] == "#2-yield-curve"
            bad_sub = [
                u
                for u in ff.requests
                if not (
                    u.startswith(root_srv.base_url + "/dist/")
                    or u == root_srv.base_url + "/favicon.ico"
                    or u.startswith("data:")
                )
            ]
            assert bad_sub == [], f"Unexpected requests under sub-path /dist/: {bad_sub}"
            _assert_no_browser_errors(ff, "HTTP sub-path /dist/")
