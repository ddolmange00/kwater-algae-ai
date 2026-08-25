# -*- coding: utf-8 -*-
"""HTTP — 라우팅만 한다. 그림은 `render.py`, 목록은 `layers.py`.

계약은 map-tool `map/run.py` 와 같다 — PNG 를 주고 경계는 `X-Bounds` 헤더에
`[w, s, e, n]` (EPSG:4326).

    GET /api/dates                                   {"dates": [...]}
    GET /api/layers?date=                            그 날 있는 레이어
    GET /api/layer?date=&id=&maxdim=&mode=           image/png + X-Bounds
"""
from __future__ import annotations

import json
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import raster
from ..paths import VIEW_PORT as PORT, WEB_DIR

# 공용 키트 — 네 앱이 같은 토큰·컴포넌트를 쓴다 (v8/webkit/README.md)
KIT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "webkit")
from . import layers, render

STATIC = {"app.js": "application/javascript; charset=utf-8",
          "nuri.js": "application/javascript; charset=utf-8",   # 녹조누리 껍데기 어댑터
          "style.css": "text/css; charset=utf-8",
          "index.html": "text/html; charset=utf-8"}
JSON = "application/json; charset=utf-8"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # ── 보내기 ───────────────────────────────────────────────────────
    def _send(self, code, body, ctype=JSON, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        return self._send(code, json.dumps(obj, ensure_ascii=False), JSON)

    def _static(self, name):
        # 공용 키트는 v8/webkit 에서 온다 (앱마다 복제하면 갈라진다)
        if name.startswith("_kit/"):
            k = os.path.normpath(os.path.join(KIT_DIR, name[5:]))
            if not k.startswith(os.path.normpath(KIT_DIR) + os.sep):
                return self._send(403, "denied", "text/plain; charset=utf-8")
            if not os.path.exists(k):
                return self._send(404, "not found", "text/plain; charset=utf-8")
            with open(k, "rb") as f:
                return self._send(200, f.read(), "text/css; charset=utf-8")
        p = os.path.join(WEB_DIR, name)
        if not os.path.exists(p):
            return self._send(404, "not found", "text/plain; charset=utf-8")
        with open(p, "rb") as f:
            return self._send(200, f.read(), STATIC[name])

    # ── 라우팅 ───────────────────────────────────────────────────────
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        name = u.path.lstrip("/")
        try:
            if u.path == "/" or name == "index.html":
                return self._static("index.html")
            if name in STATIC or name.startswith("_kit/"):
                return self._static(name)

            if u.path == "/api/dates":
                return self._json(200, {"dates": layers.dates()})

            if u.path == "/api/layers":
                d = q.get("date", [""])[0]
                if d not in layers.dates():
                    return self._json(404, {"error": "no such date"})
                return self._json(200, {"date": d, "layers": layers.for_date(d)})

            if u.path == "/api/layer":
                d = q.get("date", [""])[0]
                lid = q.get("id", [""])[0]
                md = render.clamp_maxdim(q.get("maxdim", [render.MAXDIM_DEFAULT])[0])
                mode = q.get("mode", [raster.DEFAULT_MODE])[0]
                if mode not in raster.MODES:
                    mode = raster.DEFAULT_MODE
                shore = max(0.0, min(float(q.get("shore", ["0"])[0]), 100.0))
                out = render.cached(d, lid, md, mode, shore)
                if out is None:
                    return self._json(404, {"error": "no such layer"})
                png, b, stats = out
                # ⚠ HTTP 헤더는 latin-1 만 담는다. 한글이 섞이면 send_header 가 터지는데
                #   그때는 상태줄이 이미 나간 뒤라 응답이 뒤범벅된다(map-tool 실측).
                #   → ensure_ascii=True 로 \uXXXX 이스케이프해서 보낸다.
                head = {"X-Bounds": json.dumps(b)}
                if stats:
                    head["X-Stats"] = json.dumps(stats, ensure_ascii=True)
                return self._send(200, png, "image/png", head)

            return self._json(404, {"error": "not found"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self._json(500, {"error": str(e)})


def serve(port=PORT, open_browser=True, log=print):
    ds = layers.dates()
    if ds:
        log(f"  촬영일 {len(ds)}건")
        for d in ds:
            log(f"    {d}: " + ", ".join(x["label"] for x in layers.for_date(d)))
    else:
        log("  촬영일이 없습니다 — v8/out/ 이나 sfm/ 을 확인하세요.")
        log("  (굽기: python v8/build.py <YYYYMMDD>)")

    url = f"http://127.0.0.1:{port}/"
    log(f"\n  {url}  (Ctrl+C 로 종료)\n")
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("\n  종료")
