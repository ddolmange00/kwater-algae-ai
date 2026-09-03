# -*- coding: utf-8 -*-
"""라우팅만 한다. 그림은 `render.py`, 목록은 `layers.py`.

계약은 map-tool `map/run.py` 와 같다 — PNG 를 주고 경계는 `X-Bounds` 헤더에
`[w, s, e, n]` (EPSG:4326).

    GET /api/dates                                   {"dates": [...]}
    GET /api/layers?date=                            그 날 있는 레이어
    GET /api/layer?date=&id=&maxdim=&mode=           image/png + X-Bounds

녹조누리 서버가 `/api/viewer/<…>` 를 이 모듈의 `dispatch()` 에 넘긴다 (web/api/server.py).
2026-08-26 까지는 독립 서버(:8011 · 진단뷰어.bat · greenalgae/view.py)였다 — 앱 넷을 한 서버·
한 화면으로 합치면서 HTTP 껍데기를 걷고 라우팅 함수만 남겼다.
"""
from __future__ import annotations

import json

from .. import raster
from . import layers, render


def dispatch(req, method, p, query, body=None):
    """`/api/…` 하나를 처리한다. 처리했으면 True, 모르는 경로면 False."""
    if method != "GET":
        return False
    q = query or {}

    if p == "/api/dates":
        req._json(200, {"dates": layers.dates()})
        return True

    if p == "/api/layers":
        d = q.get("date", [""])[0]
        if d not in layers.dates():
            req._json(404, {"error": "no such date"})
            return True
        req._json(200, {"date": d, "layers": layers.for_date(d)})
        return True

    if p == "/api/layer":
        d = q.get("date", [""])[0]
        lid = q.get("id", [""])[0]
        md = render.clamp_maxdim(q.get("maxdim", [render.MAXDIM_DEFAULT])[0])
        mode = q.get("mode", [raster.DEFAULT_MODE])[0]
        if mode not in raster.MODES:
            mode = raster.DEFAULT_MODE
        shore = max(0.0, min(float(q.get("shore", ["0"])[0]), 100.0))
        out = render.cached(d, lid, md, mode, shore)
        if out is None:
            req._json(404, {"error": "no such layer"})
            return True
        png, b, stats = out
        # ⚠ HTTP 헤더는 latin-1 만 담는다. 한글이 섞이면 send_header 가 터지는데
        #   그때는 상태줄이 이미 나간 뒤라 응답이 뒤범벅된다(map-tool 실측).
        #   → ensure_ascii=True 로 \uXXXX 이스케이프해서 보낸다.
        head = {"X-Bounds": json.dumps(b)}
        if stats:
            head["X-Stats"] = json.dumps(stats, ensure_ascii=True)
        req._send(200, png, "image/png", head)
        return True

    return False


def init(log=print):
    ds = layers.dates()
    if ds:
        log("  [진단 뷰어] 촬영일 %d일 (%s)" % (len(ds), ", ".join(ds[:5])))
    else:
        log("  [진단 뷰어] 촬영일 없음 — greenalgae/out/ 또는 sfm/ 에 산출 필요")
