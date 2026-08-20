# -*- coding: utf-8 -*-
"""HTTP — 라우팅만 한다.

읽기(GET)는 **구워 둔 파일을 그대로 흘려보낸다** — 요청마다 GeoTIFF 를 열지 않는다.
쓰기(POST)는 `ops/` 뿐이다. 판정은 사람이 못 바꾼다.

    GET  /api/config              눈금·경보등급·작업종류 (앱은 이걸 보고 그린다)
    GET  /api/dates               비행 목록 + 각 날의 최고 경보
    GET  /api/status?date=        그 날 색인 + 사건
    GET  /api/overlay?date=&kind=grade|rgb&method=&shore=0|10   image/png + X-Bounds
    GET  /api/ops                 인력·장비·지시
    POST /api/ticket              지시 생성·변경
    POST /api/crew                인력 상태·위치 보고

⚠ 아직 인증이 없다. 기본 바인드가 127.0.0.1 인 이유가 그것이다 —
  `--host 0.0.0.0` 은 사내망·로그인을 붙인 뒤에 쓰십시오.
"""
from __future__ import annotations

import json
import mimetypes
import os
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import grade, methods
from ..alert import rules
from ..ops import store
from v7.paths import ALERT_DIR, APP_DIR, PORT, index_json, index_png, indexed_dates

JSON = "application/json; charset=utf-8"
TZ = timezone(timedelta(hours=9))

WORKS = ("수거·방제", "살수", "물순환", "차단막 이동", "현장 확인(채수)")
STATUSES = ("대기", "진행", "완료")
CREW_STATUS = ("대기", "이동", "작업", "복귀")


def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def _read(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def status_of(date):
    idx = _read(index_json(date))
    if idx is None:
        return None
    idx["events"] = (_read(os.path.join(ALERT_DIR, date + ".json")) or {}).get("events", [])
    return idx


def dates_list():
    out = []
    for d in indexed_dates():
        idx = _read(index_json(d)) or {}
        ev = (_read(os.path.join(ALERT_DIR, d + ".json")) or {}).get("events", [])
        t = rules.top(ev)
        p = (idx.get("methods") or {}).get(idx.get("primary")) or {}
        out.append({"date": d, "flight": idx.get("flight"),
                    "water_ha": idx.get("water_ha"), "act_ha": p.get("act_ha"),
                    "severe_ha": p.get("severe_ha"), "delta": idx.get("delta"),
                    "top": {"level": t["level"], "title": t["title"]} if t else None,
                    "events": len(ev)})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "algae-ops"

    def log_message(self, *a):
        pass

    # ── 보내기 ──────────────────────────────────────────────────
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

    def _file(self, path, ctype=None, extra=None):
        if not os.path.isfile(path):
            return self._json(404, {"error": "not found"})
        with open(path, "rb") as f:
            body = f.read()
        ctype = ctype or (mimetypes.guess_type(path)[0] or "application/octet-stream")
        return self._send(200, body, ctype, extra)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _static(self, name):
        name = name or "index.html"
        p = os.path.normpath(os.path.join(APP_DIR, name))
        if not p.startswith(APP_DIR):
            return self._json(403, {"error": "denied"})
        return self._file(p)

    # ── GET ─────────────────────────────────────────────────────
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        d = q.get("date", [""])[0]
        try:
            if not u.path.startswith("/api/"):
                return self._static(u.path.lstrip("/"))

            if u.path == "/api/config":
                return self._json(200, {
                    "primary": methods.PRIMARY,
                    "methods": [dict(m, scale=(grade.spec(m["id"])
                                               if m["id"] in grade.SCALES else None))
                                for m in methods.METHODS],
                    "grade_names": list(grade.NAMES),
                    "shore_m": grade.SHORE_M,
                    "act": grade.ACT, "severe": grade.SEVERE,
                    "levels": list(rules.LEVELS),
                    "works": list(WORKS),
                    "ticket_status": list(STATUSES),
                    "crew_status": list(CREW_STATUS),
                    "now": now(),
                })
            if u.path == "/api/dates":
                return self._json(200, {"dates": dates_list()})
            if u.path == "/api/status":
                s = status_of(d or (indexed_dates() or [""])[0])
                return self._json(200, s) if s else self._json(404, {"error": "no such date"})
            if u.path == "/api/overlay":
                idx = _read(index_json(d))
                if not idx:
                    return self._json(404, {"error": "no such date"})
                hdr = {"X-Bounds": json.dumps(idx["bounds"])}
                if q.get("kind", ["grade"])[0] == "rgb":
                    if not idx.get("rgb_png"):
                        return self._json(404, {"error": "no rgb"})
                    # 원본 RGB 는 다른 굽기에서 왔을 수 있다 — 자기 경계를 보낸다
                    rb = idx.get("rgb_bounds") or idx["bounds"]
                    return self._file(index_png(d, "rgb"), "image/png",
                                      {"X-Bounds": json.dumps(rb)})
                mid = q.get("method", [idx["primary"]])[0]
                blk = idx.get("methods", {}).get(mid)
                if not blk:
                    return self._json(404, {"error": "no such method"})
                shore = q.get("shore", ["0"])[0]
                nm = (blk.get("png") or {}).get(shore)
                if not nm:
                    return self._json(404, {"error": "no such shore"})
                return self._file(os.path.join(os.path.dirname(index_png(d, "x")), nm),
                                  "image/png", hdr)
            if u.path == "/api/crop":
                # 클릭한 자리만 원본 해상도로 다시 굽는다 (v7/service/index/crop.py).
                # 화면 그림은 1.58 m/화소인데 원본은 0.297 m 라, 물 위에 무엇이 떠
                # 있는지는 여기서만 보인다. 4~6초 걸리므로 화면이 기다림을 표시한다.
                from ..index import crop as cropper
                try:
                    lat = float(q.get("lat", [""])[0]); lon = float(q.get("lon", [""])[0])
                except ValueError:
                    return self._json(400, {"error": "lat·lon 이 필요합니다"})
                m = float(q.get("m", [str(cropper.DEFAULT_M)])[0])
                out = cropper.png(d, lat, lon, m)
                if not out:
                    return self._json(404, {"error": "그 자리에는 원본이 없습니다"})
                png, b, res = out
                return self._send(200, png, "image/png",
                                  {"X-Bounds": json.dumps(b), "X-Res-M": str(res)})
            if u.path == "/api/ops":
                return self._json(200, {"crew": store.load("crew"),
                                        "assets": store.load("assets"),
                                        "tickets": store.load("tickets")})
            return self._json(404, {"error": "not found"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self._json(500, {"error": str(e)})

    # ── POST ────────────────────────────────────────────────────
    def do_POST(self):
        u = urlparse(self.path)
        try:
            b = self._body()
            if u.path == "/api/ticket":
                return self._json(200, self._ticket(b))
            if u.path == "/api/crew":
                if not b.get("id"):
                    return self._json(400, {"error": "id 가 필요합니다"})
                row = {"id": b["id"], "reported_at": now()}
                for k in ("status", "lat", "lon", "memo"):
                    if k in b:
                        row[k] = b[k]
                return self._json(200, store.put("crew", row))
            return self._json(404, {"error": "not found"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self._json(500, {"error": str(e)})

    def _ticket(self, b):
        """지시 생성·변경.

        대상 좌표는 **핫스팟에서 그대로 가져온다** — 사람이 지도를 보고 옮겨 적지 않는다.
        옮겨 적는 순간 판정과 지시가 다른 곳을 가리키고, 나중에 대응 효과를 못 되짚는다.
        """
        if b.get("id"):
            row = {"id": b["id"], "updated_at": now()}
            for k in ("status", "assignee", "work", "due", "memo"):
                if k in b:
                    row[k] = b[k]
            if b.get("status") == "완료":
                row["done_at"] = now()
            return store.put("tickets", row)

        date = b.get("date") or (indexed_dates() or [""])[0]
        idx = _read(index_json(date)) or {}
        mid = b.get("method") or idx.get("primary")
        blk = (idx.get("methods") or {}).get(mid, {})
        src = None
        if b.get("hotspot"):
            src = next((h for h in blk.get("hotspots", []) if h["id"] == b["hotspot"]), None)
        if src is None and b.get("lat") is None:
            return {"error": "대상이 없습니다 (hotspot 또는 lat/lon)"}
        row = {
            "id": store.next_id("tickets", "T"),
            "created_at": now(),
            "date": date,
            "method": mid,
            "source": ("%s 핫스팟 %s" % (blk.get("short", mid), src["id"])) if src
                      else "지도 지정",
            "lat": src["lat"] if src else b["lat"],
            "lon": src["lon"] if src else b["lon"],
            "ha": src.get("ha") if src else None,
            "grade": src.get("grade") if src else None,
            "radius_m": src.get("radius_m") if src else None,
            "value_p90": (src.get("value") or {}).get("p90") if src else None,
            "work": b.get("work") or WORKS[0],
            "assignee": b.get("assignee"),
            "due": b.get("due"),
            "memo": b.get("memo", ""),
            "status": "대기",
        }
        return store.put("tickets", row)


def serve(port=PORT, host="127.0.0.1", open_browser=True, log=print):
    ds = indexed_dates()
    if ds:
        for x in dates_list()[:5]:
            t = x["top"]
            log("  %s  수면 %.1f ha · 짙음이상 %.1f ha · 심각 %.1f ha%s"
                % (x["date"], x["water_ha"] or 0, x["act_ha"] or 0, x["severe_ha"] or 0,
                   ("  [%s] %s" % (t["level"], t["title"])) if t else ""))
    else:
        log("  색인이 없습니다 —  python v7/index.py")

    url = "http://%s:%d/" % ("127.0.0.1" if host == "0.0.0.0" else host, port)
    log("\n  %s   (Ctrl+C 로 종료)\n" % url)
    srv = ThreadingHTTPServer((host, port), Handler)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("\n  종료")
