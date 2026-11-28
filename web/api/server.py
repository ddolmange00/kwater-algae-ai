# -*- coding: utf-8 -*-
"""HTTP — 라우팅만. 판정도 눈금도 여기서 만들지 않는다.

    GET  /                      화면 (web/app) — 현장 · 산출 · 모델 · 설정 · 정보 전부 한 페이지
    GET  /api/config            눈금 · 등급 · 레벨 · 촬영일 목록
    GET  /api/series            모든 촬영일 요약 (비행 이력 · 추이)
    GET  /api/status?date=      그 촬영일 전체
    GET  /api/overlay?date=&method=&shore=   판정 PNG   (kind=rgb 면 원본 정사영상)
    GET  /api/frames?date=      드론 원본 **사진** 목록 + 발자국 (합성 안 한 한 장 — api/frames.py)
    GET  /api/frames/at?date=&lat=&lon=      그 지점을 찍은 프레임 (정면순) + 사진 속 화소
    GET  /api/frame?date=&name=&kind=rgb|ai  사진 JPEG · 그 프레임의 AI 확률 PNG
    GET  /api/rgbtile?date=&z=&x=&y=         보기용 RGB 타일 (map_rgb_view.tif · api/rgbtiles.py)
    GET  /api/ops               인력 · 장비 · 지시
    GET  /api/compare           모델별 판정 결과 견주기
    GET  /api/siteplan          감시구역 자리 효율 (·csv 로 내보내기)
    GET  /api/pipeline          촬영일별 산출 단계 (원본→자세→산출→AI→색인→경보)
    GET  /api/settings          경로 · 임계값 · 감시구역 (읽기)
    GET  /api/models            runs/<이름>/best.json
    GET  /api/jobs              돌고 있는 작업 전부 (전처리 · AI 사전 라벨 · 학습 · 산출)
    GET  /api/regions           지역 목록 · 통계 · 활성 (config/regions.json)
    GET  /api/setup             설치 상태 — 환경(파이썬·pip·GPU·디스크·인터넷) · 묶음별 설치 여부
    GET  /api/audit?n=          작업 기록 (누가 언제 무엇을) — 모든 POST 가 X-Nuri-User 와 함께 남는다
    GET  /api/member-photo?name=  data/<판정>/members/<이름>.(png|jpg|jpeg|webp) 프로필 사진
    GET  /api/weather           기상청 실황 · 72시간 · 비행 적기 창 · 녹조 신호 (api/weather.py · ?refresh=1)
    GET  /api/weather/flights   색인된 비행일마다 그날 기상(ASOS) + 판정 꼬리표
    POST /api/weather           서비스키 · ASOS 지점 저장 {key, asos_stn}  →  config/weather.json
    POST /api/weather/test      연결 시험 — 실황 한 번
    POST /api/asset             장비 추가 · 변경 · 삭제 {id?, delete?}
    GET  /api/sites             감시구역 (config/sites.json · 그룹 1~3)
    POST /api/sites             감시구역 추가 · 변경 · 삭제 — 경보에는 다음 색인부터 반영
    POST /api/ticket            출동 지시 생성 · 변경
    POST /api/crew              인력 상태 보고
    POST /api/run               산출 작업 시작 {kind: build|infer|index|auto, date | dates[]}
                                여럿이면 첫 번째만 돌고 나머지는 대기열 (web/api/jobs.py)
    POST /api/queue/clear       대기열 비우기 (도는 것은 그대로)
    POST /api/jobs/cancel       작업 중단 {id} — 산출은 대기 중인 것만
    POST /api/regions           지역 목록 저장 {regions_root, active, regions[]}
    POST /api/region/switch     활성 지역 바꾸고 서버 재시작 {id}  (진행 중 작업 있으면 거절)
    POST /api/restart           서버 재시작 (경로를 고친 뒤)
    POST /api/browse            OS 폴더 선택 창 → {path}
    POST /api/setup/install     {group | packages[], variant} → pip 작업 (한 번에 하나)
    POST /api/setup/verify      {packages[]} → 실제 import 시험

    /api/label/…    → greenalgae/learn/webapp.dispatch     라벨링 (전처리 · 캡처 · 라벨 저장 · AI 사전 라벨)
    /api/train/…    → greenalgae/learn/trainapp.dispatch   학습 (GPU · 분할 · 시작 · 중지 · 적용)
    /api/viewer/…   → greenalgae/viewer/server.dispatch    진단 뷰어 (레이어 PNG)

## 서버가 하나다 (2026-08-26)

앱 넷(녹조누리 · 라벨링 · 학습 · 진단 뷰어)이 각자 서버였다. 현장 PC 에서는 .bat 넷을
따로 더블클릭해야 했고, 학습을 걸어 두고 다른 창으로 오면 도는지 안 도는지 볼 곳이
없었다. 이제 세 앱의 라우팅은 각 모듈의 `dispatch()` 로 남고 이 서버가 접두어로
나눠 넘긴다. 경로 뒷부분·쿼리·본문은 독립 서버 시절과 같다 — 화면 JS 만
`api/label/…` 로 부른다.

## 사람이 쓸 수 있는 곳

    ops/          인력 · 장비 · 출동 지시   — 상황실이 직접 바꾼다
    라벨          dataset/<날짜>/*_label.npy — 라벨링 화면이 쓴다

판정 산출물은 사람이 고치지 못한다 (docs/SERVICE.md). 2026-09-04 에 스컴 후처리와
물 마스킹 화면을 걷어내면서 그 예외도 없어졌다 — 4-클래스 모델이 물·육지·그림자를
직접 가르므로 「물 마스크로 흰 스컴을 되찾는」 보정이 필요 없다.
"""
from __future__ import annotations

import datetime
import json
import math
import mimetypes
import os
import posixpath
import re
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from greenalgae import regions, webkit
from greenalgae.learn import trainapp, webapp
from greenalgae.service import methods
from greenalgae.service.alert import rules
from greenalgae.service.index import clusters
from greenalgae.service.ops import store
from greenalgae.viewer import server as viewer
from urllib.parse import unquote

from web.api import (audit, frames, jobs, payload, pipeline, rawcheck, registry, rgbtiles,
                     setup, preview, trend, weather)
from web.paths import APP_DIR, DATA, INDEX_DIR, KST, PORT, index_png, indexed_dates

# 색·글꼴은 greenalgae/webkit 한 벌을 쓴다 (greenalgae/webkit/tokens.css 머리말)
KIT_DIR = webkit.DIR

JSON = "application/json; charset=utf-8"


def _finite(o):
    """NaN · ±Infinity 를 null 로 바꾼 사본. 그 밖은 그대로 (server.py:_json)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o
WORKS = ("수거·방제", "살수", "물순환", "차단막 이동", "현장 확인(채수)")
STATUSES = ("대기", "진행", "완료")
CREW_STATUS = ("대기", "이동", "작업", "복귀")
MEMBER_DIR = os.path.join(DATA, "members")
MEMBER_EXTS = (".png", ".jpg", ".jpeg", ".webp")

# 곁 화면 — 접두어 → 그 모듈의 dispatch
MOUNTS = {"label": webapp.dispatch, "train": trainapp.dispatch, "viewer": viewer.dispatch}


def now():
    return datetime.datetime.now().replace(microsecond=0).isoformat() + KST


class Handler(BaseHTTPRequestHandler):
    server_version = "nuri/9.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass                                  # 콘솔은 산출 진행이 보여야 한다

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
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (ConnectionError, OSError):
                pass                          # 화면이 먼저 끊어도 서버는 산다

    def _json(self, code, obj):
        """무효 JSON 을 **낼 수 없게** 한다.

        `json.dumps` 는 기본으로 `NaN` · `Infinity` 를 그대로 쓴다. 둘 다 표준 JSON 이
        아니라 브라우저의 `response.json()` 이 던지고, 그러면 그 화면이 통째로 안
        그려진다 — 값 하나가 화면 전체를 죽인다.

        비유한값이 어디서 오는지는 그때그때 다르다(백분위수·나눗셈·깨진 굽기). 자리마다
        막는 대신 **나가는 문 하나**에서 잠근다. 정상 응답은 첫 번째 dumps 로 끝나므로
        비용이 없다.
        """
        try:
            body = json.dumps(obj, ensure_ascii=False, allow_nan=False)
        except ValueError:
            body = json.dumps(_finite(obj), ensure_ascii=False, allow_nan=False)
        return self._send(code, body, JSON)

    def _file(self, path, ctype=None, extra=None):
        if not os.path.exists(path) or os.path.isdir(path):
            return self._json(404, {"error": "not found"})
        with open(path, "rb") as f:
            body = f.read()
        return self._send(200, body,
                          ctype or (mimetypes.guess_type(path)[0] or "application/octet-stream"),
                          extra)

    def _static(self, name):
        # 경로 탈출 방지 — APP_DIR 밖으로는 한 발도 못 나간다
        rel = posixpath.normpath("/" + (name or "index.html")).lstrip("/")
        # 공용 키트(greenalgae/webkit) 만 예외다 — 색·글꼴을 앱마다 따로 두면 갈린다.
        if rel.startswith("_kit/"):
            return self._kit(rel[len("_kit/"):])
        p = os.path.normpath(os.path.join(APP_DIR, rel.replace("/", os.sep)))
        if not p.startswith(os.path.normpath(APP_DIR) + os.sep) and p != os.path.normpath(APP_DIR):
            return self._json(403, {"error": "denied"})
        if os.path.isdir(p):
            p = os.path.join(p, "index.html")
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        return self._file(p, ctype)

    def _kit(self, rel):
        """greenalgae/webkit 아래 파일. 확장자를 못 박아 임의 파일 열람을 막는다."""
        if not re.fullmatch(r"(font/)?[A-Za-z0-9_.-]+\.(css|woff2|txt)", rel or ""):
            return self._json(404, {"error": "not found"})
        p = os.path.normpath(os.path.join(KIT_DIR, rel.replace("/", os.sep)))
        if not p.startswith(os.path.normpath(KIT_DIR) + os.sep):
            return self._json(403, {"error": "denied"})
        # 글꼴은 2MB 라 매번 다시 받으면 화면이 늦다 — 파일 이름이 곧 판이므로 오래 재운다
        extra = ({"Cache-Control": "public, max-age=604800"}
                 if rel.endswith(".woff2") else None)
        return self._file(p, webkit.ctype(p), extra)

    def _member_photo(self, name):
        """사용자 이름과 파일명이 같은 사진만 내보낸다.

        폴더를 열어 비교하므로 이름을 경로로 이어 붙이지 않는다. 사진이 없는
        것은 정상적인 404이며 화면은 즉시 기본 사람 아이콘으로 돌아간다.
        """
        wanted = (name or "").strip().casefold()
        if not wanted or len(wanted) > 20 or not os.path.isdir(MEMBER_DIR):
            return self._json(404, {"error": "member photo not found"})
        try:
            names = os.listdir(MEMBER_DIR)
        except OSError:
            names = []
        for fn in names:
            stem, ext = os.path.splitext(fn)
            if ext.lower() in MEMBER_EXTS and stem.casefold() == wanted:
                return self._file(os.path.join(MEMBER_DIR, fn))
        return self._json(404, {"error": "member photo not found"})

    def _body_bytes(self):
        n = int(self.headers.get("Content-Length") or 0)
        buf = b""
        while len(buf) < n:
            chunk = self.rfile.read(min(1 << 20, n - len(buf)))
            if not chunk:
                break
            buf += chunk
        return buf

    def _body(self):
        raw = self._body_bytes()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}

    # ── 곁 화면으로 넘기기 ──────────────────────────────────────
    def _mount(self, method, path, q, body=None):
        """`/api/<앱>/<rest>` → 그 모듈의 dispatch(req, method, '/api/<rest>', q, body)."""
        m = re.match(r"/api/(label|train|viewer)(/.*)?$", path)
        if not m:
            return False
        fn = MOUNTS[m.group(1)]
        sub = "/api" + (m.group(2) or "/")
        if body is None and method == "POST":
            body = self._body_bytes()
        if fn(self, method, sub, q, body):
            return True
        self._json(404, {"error": "not found"})
        return True

    # ── GET ─────────────────────────────────────────────────────
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        d = q.get("date", [""])[0]
        try:
            if not u.path.startswith("/api/"):
                return self._static(u.path.lstrip("/"))
            if self._mount("GET", u.path, q):
                return

            if u.path == "/api/config":
                return self._json(200, dict(payload.config(),
                                            works=list(WORKS),
                                            ticket_status=list(STATUSES),
                                            crew_status=list(CREW_STATUS),
                                            now=now()))
            if u.path == "/api/member-photo":
                return self._member_photo(q.get("name", [""])[0])
            if u.path == "/api/series":
                return self._json(200, payload.series())
            if u.path == "/api/trend":
                # 보고 있는 날 기준으로 낸다 — 안 넘기면 언제나 최신 것만 나온다
                return self._json(200, trend.compute(d))

            if u.path == "/api/status":
                src, dates = payload.source_of()
                st = payload.status(d or (dates or [""])[0])
                return self._json(200, st) if st else self._json(404, {"error": "no such date"})

            if u.path == "/api/overlay":
                return self._overlay(d, q)

            # 드론 원본 사진 — 합성하지 않은 한 장 (web/api/frames.py 머리말)
            if u.path == "/api/frames":
                j = frames.listing(d) if d else None
                return self._json(200, j) if j else self._json(404, {"error": "no poses"})
            if u.path == "/api/frames/at":
                try:
                    lat, lon = float(q["lat"][0]), float(q["lon"][0])
                except (KeyError, ValueError):
                    return self._json(400, {"error": "lat · lon 필요"})
                j = frames.at(d, lat, lon) if d else None
                return self._json(200, j) if j else self._json(404, {"error": "no poses"})
            if u.path == "/api/rgbtile":
                try:
                    z, x, y = (int(q[k][0]) for k in ("z", "x", "y"))
                except (KeyError, ValueError):
                    return self._json(400, {"error": "z · x · y 필요"})
                data = rgbtiles.tile(d, z, x, y) if d else None
                if data is None:
                    return self._json(404, {"error": "no view raster"})
                return self._send(200, data, "image/png", {"Cache-Control": "max-age=3600"})
            if u.path == "/api/frame":
                nm = q.get("name", [""])[0]
                if not re.match(r"^IMG_\d+_\d\.tif$", nm):
                    return self._json(400, {"error": "name"})
                if q.get("kind", ["rgb"])[0] == "ai":
                    data = frames.ai_png(d, nm)
                    if not data:
                        return self._json(404, {"error": "no ai cache"})
                    return self._send(200, data, "image/png", {"Cache-Control": "max-age=3600"})
                data = frames.jpg(d, nm)
                if not data:
                    return self._json(404, {"error": "no frame"})
                return self._send(200, data, "image/jpeg", {"Cache-Control": "max-age=3600"})
            # 원본 사진이 없는 PC 를 위한 대체 — 합성 정사영상에서 그 지점만 잘라 낸다 (frames.composite_crop)
            if u.path == "/api/frame/composite":
                try:
                    lat, lon = float(q["lat"][0]), float(q["lon"][0])
                except (KeyError, ValueError):
                    return self._json(400, {"error": "lat · lon 필요"})
                if q.get("kind", ["rgb"])[0] == "ai":
                    data = frames.composite_ai_crop(d, lat, lon) if d else None
                    if not data:
                        return self._json(404, {"error": "no ai png"})
                    return self._send(200, data, "image/png", {"Cache-Control": "max-age=3600"})
                data = frames.composite_crop(d, lat, lon) if d else None
                if not data:
                    return self._json(404, {"error": "no composite"})
                return self._send(200, data, "image/jpeg", {"Cache-Control": "max-age=3600"})

            if u.path == "/api/preview":
                idx = payload.index_of(d)
                if not idx:
                    return self._json(404, {"error": "no index"})
                f = lambda k, dv=None: (float(q[k][0]) if q.get(k) and q[k][0] != "" else dv)
                data = preview.render(idx, (q.get("method") or [methods.PRIMARY])[0],
                                      f("lat"), f("lon"), f("r", 250) or 250,
                                      int(f("w", 480)), int(f("h", 300)))
                if not data:
                    return self._json(404, {"error": "no raster"})
                return self._send(200, data, "image/jpeg")

            if u.path == "/api/ops":
                return self._json(200, {"crew": store.load("crew"),
                                        "assets": store.load("assets"),
                                        "tickets": store.load("tickets")})
            if u.path == "/api/siteplan":
                # 감시구역을 그 자리에 뒀다면 무엇을 잡았을까 — 지난 촬영일로 되짚는다
                from greenalgae.service.index import siteplan
                r_m = float((q.get("r") or [siteplan.R_DEFAULT])[0])
                lat, lon = (q.get("lat") or [""])[0], (q.get("lon") or [""])[0]
                if lat and lon:
                    return self._json(200, siteplan.summarize(float(lat), float(lon), r_m))
                return self._json(200, {
                    "radius_m": r_m,
                    "sites": siteplan.sites_report(r_m=r_m),
                    "suggest": siteplan.suggest(r_m, n=int((q.get("n") or [5])[0])),
                    "dates": siteplan._dates()})
            if u.path == "/api/siteplan.csv":
                from greenalgae.service.index import siteplan
                r_m = float((q.get("r") or [siteplan.R_DEFAULT])[0])
                lat, lon = (q.get("lat") or [""])[0], (q.get("lon") or [""])[0]
                if lat and lon:
                    rows = [dict(c, name=(q.get("name") or [""])[0], lat=float(lat),
                                 lon=float(lon), radius_m=r_m)
                            for c in siteplan.coverage(float(lat), float(lon), r_m)]
                else:
                    rows = siteplan.sites_report(r_m=r_m)
                body = siteplan.to_csv(rows).encode("utf-8")
                return self._send(200, body, "text/csv; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="siteplan.csv"'})
            if u.path == "/api/compare":
                # 모델별 판정 결과 — 색인이 촬영일마다 남긴 요약을 모델 축으로 모은다
                from greenalgae.service.index import bymodel
                return self._json(200, bymodel.compare())
            if u.path == "/api/compare/png":
                from greenalgae.service.index import bymodel
                p2 = bymodel.png_path((q.get("model") or [""])[0], d)
                if not p2:
                    return self._json(404, {"error": "그 모델의 그림 없음"})
                with open(p2, "rb") as fh:
                    return self._send(200, fh.read(), "image/png")
            if u.path == "/api/raw/check":
                return self._json(200, rawcheck.check(d or ""))

            if u.path == "/api/pipeline":
                return self._json(200, pipeline.dates())
            if u.path == "/api/settings":
                return self._json(200, pipeline.settings())
            if u.path == "/api/models":
                return self._json(200, pipeline.models())
            if u.path == "/api/jobs":
                return self._json(200, registry.all_jobs())
            if u.path == "/api/regions":
                return self._json(200, regions.listing(methods.PRIMARY))
            if u.path == "/api/setup":
                return self._json(200, setup.status(force=bool(q.get("force")), quick=bool(q.get("quick"))))
            if u.path == "/api/sites":
                return self._json(200, {"sites": store.load("sites")})
            if u.path == "/api/audit":
                return self._json(200, {"rows": audit.tail(int((q.get("n") or ["300"])[0]))})
            if u.path == "/api/weather":
                return self._json(200, dict(weather.status(refresh=bool(q.get("refresh"))), stations=weather.stations()))
            if u.path == "/api/weather/flights":
                _, dates = payload.source_of()
                return self._json(200, weather.flights(list(dates)))
            return self._json(404, {"error": "not found"})
        except Exception as e:                       # 화면이 통째로 죽지 않게
            import traceback
            traceback.print_exc()
            return self._json(500, {"error": str(e)})

    def _overlay(self, date, q):
        """구워 둔 PNG 를 그대로 낸다. **여기서 만들지 않는다.** 없으면 404 — 없는 그림을
        지어내면 "여기는 녹조가 없다" 로 읽힌다 (`mapview.js:renderMapNote` 가 사유를 띄운다).
        """
        idx = payload.index_of(date)
        if not idx:
            return self._json(404, {"error": "no such date"})

        hdr = {"X-Bounds": json.dumps(idx["bounds"])}
        if q.get("kind", ["grade"])[0] == "rgb":
            if not idx.get("rgb_png"):
                return self._json(404, {"error": "no rgb"})
            rb = idx.get("rgb_bounds") or idx["bounds"]
            return self._file(index_png(date, "rgb"), "image/png",
                              {"X-Bounds": json.dumps(rb)})

        if q.get("kind", ["grade"])[0] == "scum":
            nm = (idx.get("scum") or {}).get("png")
            if not nm:
                return self._json(404, {"error": "no scum"})
            return self._file(os.path.join(INDEX_DIR, nm), "image/png", hdr)

        mid = q.get("method", [idx["primary"]])[0]
        blk = (idx.get("methods") or {}).get(mid)
        if not blk:
            return self._json(404, {"error": "no such method"})
        nm = (blk.get("png") or {}).get(q.get("shore", ["0"])[0])
        if not nm:
            return self._json(404, {"error": "no such shore"})
        return self._file(os.path.join(INDEX_DIR, nm), "image/png", hdr)

    # ── POST ────────────────────────────────────────────────────
    def _user(self):
        try:
            return unquote(self.headers.get("X-Nuri-User") or "")
        except Exception:
            return ""

    def _csrf_ok(self):
        """교차출처 POST 를 자른다.

        `127.0.0.1` 바인드는 CSRF 를 못 막는다 — 담당자가 브라우저로 악성 페이지를
        여는 순간 그 페이지의 form/fetch 가 이 서버로 POST 를 쏠 수 있다(text/plain
        단순요청은 preflight 없이 도달한다). 이 서버의 POST 는 이런 것들이다:

            /api/setup/install   서버에 임의 패키지 설치
            /api/restart         서버 재시작
            /api/run             산출 파이프라인 실행
            /api/browse          서버 PC 폴더 선택 창

        - `Origin` 은 브라우저가 교차출처 요청에 **강제로** 붙이는 헤더라 페이지가
          위조할 수 없다. 자기 Host 와 다르면 자른다.
        - 루프백 바인드에서는 Host 도 루프백만 받는다 — DNS 리바인딩(evil.com 을
          127.0.0.1 로 풀리게 하는 수법)까지 막는다.
        - curl·스크립트는 Origin 이 없어 그대로 통과한다. 막으려는 것은 **브라우저가
          남의 페이지에서 쏘는 요청**이지 사람이 직접 부르는 것이 아니다.
        """
        host = (self.headers.get("Host") or "").strip()
        origin = (self.headers.get("Origin") or "").strip()
        if origin.lower() == "null":
            return False                       # 샌드박스 iframe · data: 문서
        if origin and origin.split("//", 1)[-1] != host:
            return False
        if self.server.server_address[0] in ("127.0.0.1", "localhost"):
            if host.rsplit(":", 1)[0].lower() not in ("127.0.0.1", "localhost"):
                return False
        return True

    def do_POST(self):
        if not self._csrf_ok():
            return self._json(403, {"error": "교차출처 요청 거부 (CSRF 가드)"})
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if self._mount("POST", u.path, q):
                audit.write(self._user(), u.path, None)
                return
            b = self._body()
            audit.write(self._user(), u.path, b)
            if u.path == "/api/ticket":
                return self._json(200, self._ticket(b))
            if u.path == "/api/run":
                # date 하나 · dates 여럿 — 여럿이면 첫 번째만 돌고 나머지는 대기열로
                kind, d = b.get("kind"), b.get("date")
                ds = [str(x) for x in (b.get("dates") or []) if x]
                if kind not in jobs.KINDS and kind != "auto":
                    return self._json(400, {"error": "kind(%s·auto) 필요" % "·".join(jobs.KINDS)})
                if ds:
                    return self._json(200, jobs.start_many(kind, ds))
                if not d:
                    return self._json(400, {"error": "date 또는 dates 필요"})
                return self._json(200, jobs.start(kind, d, queue=bool(b.get("queue"))))
            if u.path == "/api/queue/clear":
                return self._json(200, dict(jobs.clear_queue(), **{"job": jobs.status()}))
            if u.path == "/api/jobs/cancel":
                return self._json(200, registry.cancel(str(b.get("id") or "")))
            if u.path == "/api/regions":
                return self._json(200, self._save_regions(b))
            if u.path == "/api/region/switch":
                return self._json(200, self._switch_region(str(b.get("id") or "")))
            if u.path == "/api/restart":
                if registry.all_jobs()["running"]:
                    return self._json(409, {"error": "진행 중 작업 있음 · 끝난 뒤 재시작"})
                restart_later()
                return self._json(200, {"ok": True, "restart": True})
            if u.path == "/api/browse":
                return self._json(200, webapp.browse_folder())
            if u.path == "/api/setup/install":
                return self._json(200, setup.install(b))
            if u.path == "/api/setup/verify":
                return self._json(200, setup.verify(list(b.get("packages") or [])))
            if u.path == "/api/crew":
                return self._json(200, self._roster("crew", "C", b,
                                                    ("name", "role", "people", "boat", "tel", "status", "memo", "lat", "lon")))
            if u.path == "/api/asset":
                return self._json(200, self._roster("assets", "A", b,
                                                    ("name", "kind", "state", "memo", "lat", "lon")))
            if u.path == "/api/raw/prepare":
                # 폴더만 만들고 탐색기를 연다 — 서버가 파일을 받지 않는다
                r = rawcheck.prepare(str(b.get("date") or ""))
                return self._json(400 if r.get("error") else 200, r)

            if u.path == "/api/cluster":
                # 구역 묶는 여유 배수 — 바꾸면 경보를 **전부 다시 계산한다**
                # (경보는 파일로 구워져 있어서, 안 다시 계산하면 화면과 어긋난다).
                try:
                    k = float(b.get("k"))
                except (TypeError, ValueError):
                    return self._json(400, {"error": "k 숫자"})
                if not (clusters.MIN_K <= k <= clusters.MAX_K):
                    return self._json(400, {"error": "k 는 %.1f ~ %.1f" % (clusters.MIN_K, clusters.MAX_K)})
                store.put("prefs", {"id": "cluster_k", "v": round(k, 2)})
                ds = sorted(indexed_dates())
                rules.run(ds, log=lambda *a: None)   # 반환값 없음 — 날짜 수는 여기서 센다
                return self._json(200, {"k": round(k, 2), "dates": len(ds)})

            if u.path == "/api/weather":
                r = weather.save_cfg(b)
                return self._json(400 if r.get("error") else 200, r)
            if u.path == "/api/weather/test":
                return self._json(200, weather.test())
            if u.path == "/api/sites":
                if not b.get("delete"):
                    try:
                        b["lat"], b["lon"] = float(b.get("lat")), float(b.get("lon"))
                        b["radius_m"] = int(float(b.get("radius_m") or 300))
                        b["group"] = int(b.get("group") or 2)
                    except (TypeError, ValueError):
                        return self._json(400, {"error": "위도 · 경도 · 반경 숫자 필요"})
                    if b["group"] not in (1, 2, 3):
                        return self._json(400, {"error": "그룹은 1 · 2 · 3"})
                r = self._roster("sites", "S", b, ("name", "group", "lat", "lon", "radius_m", "memo"))
                if isinstance(r, dict) and not r.get("error"):
                    r["reindex"] = True             # 경보·반경 통계는 다음 색인부터
                return self._json(200, r)
            return self._json(404, {"error": "not found"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self._json(500, {"error": str(e)})

    # ── 지역 ────────────────────────────────────────────────────
    def _save_regions(self, b):
        if not b:
            return {"error": "본문 없음 · JSON(UTF-8) 필요"}
        cfg = regions.load()
        new = {"regions_root": str(b.get("regions_root") or cfg.get("regions_root") or "regions"),
               "active": str(b.get("active") or cfg["active"]),
               "regions": b.get("regions") if isinstance(b.get("regions"), list) else cfg["regions"]}
        err = regions.validate(new)
        if err:
            return {"error": err}
        before = regions.active(cfg)
        regions.save(new)
        try:
            os.makedirs(regions._abs(new["regions_root"]), exist_ok=True)   # 저장 폴더는 있어야 보인다
        except OSError:
            pass
        after = regions.active(new)
        for r in new["regions"]:
            if r.get("mode", "auto") == "auto":
                regions.scaffold(r, new)          # 자동 배치 지역은 폴더를 만들어 둔다
        changed = any(before.get(k) != after.get(k) for k in ("id", "raw", "sfm", "out", "data", "dataset", "fixed"))
        renamed = before.get("name") != after.get("name")      # 이름은 사이드바·상단 칩이 서버 상수로 읽는다
        return {"ok": True, "restart_needed": changed or renamed,
                "why": ("활성 지역의 경로가 바뀜 · 재시작해야 반영" if changed
                        else "지역 이름이 바뀜 · 재시작해야 화면에 반영" if renamed else None)}

    def _switch_region(self, rid):
        if registry.all_jobs()["running"]:
            return {"error": "진행 중 작업 있음 (전처리·학습·산출) · 끝난 뒤 전환"}
        try:
            regions.set_active(rid)
        except ValueError as e:
            return {"error": str(e)}
        restart_later()
        return {"ok": True, "restart": True, "id": rid}

    def _roster(self, name, prefix, b, fields):
        """인력·장비 — 추가 · 변경 · 삭제. 표본은 없다; 담당자가 직접 넣는다."""
        if b.get("delete"):
            if not b.get("id"):
                return {"error": "id 필요"}
            store.remove(name, b["id"])
            return {"ok": True, "deleted": b["id"]}
        row = {"id": b.get("id") or store.next_id(name, prefix)}
        if not b.get("id"):
            row["created_at"] = now()
        row["updated_at"] = now()
        if "status" in b:
            row["reported_at"] = now()
        for k in fields:
            if k in b:
                row[k] = b[k]
        if not b.get("id") and not str(row.get("name") or "").strip():
            return {"error": "이름 필요"}
        return store.put(name, row)

    def _ticket(self, b):
        """지시 생성·변경·삭제. 대상 좌표는 **핫스팟에서 그대로 가져온다** —
        사람이 지도를 보고 옮겨 적으면 판정과 지시가 다른 곳을 가리킨다.

        삭제는 인력·장비·감시구역과 같은 규약이다 — `{id, delete: true}`.
        잘못 발행한 지시를 「완료」로 덮어 두면 **한 적 없는 작업이 한 것으로 남는다.**
        작업 기록(audit)에는 지운 사실이 남으므로 흔적이 사라지지는 않는다.
        """
        if b.get("delete"):
            if not b.get("id"):
                return {"error": "id 필요"}
            store.remove("tickets", b["id"])
            return {"ok": True, "deleted": b["id"]}
        if b.get("id"):
            row = {"id": b["id"], "updated_at": now()}
            for k in ("status", "assignee", "work", "due", "memo"):
                if k in b:
                    row[k] = b[k]
            if b.get("status") == "완료":
                row["done_at"] = now()
            return store.put("tickets", row)

        _, dates = payload.source_of()
        date = b.get("date") or (dates or [""])[0]
        idx = payload.index_of(date) or {}
        mid = b.get("method") or idx.get("primary")
        blk = (idx.get("methods") or {}).get(mid, {})
        # 대상은 **구역이거나 묶음**이다. 화면의 대응 대상 목록은 묶은 뒤 목록을 쓰므로
        # 붙어 있는 구역은 `C1` 같은 묶음 id 로 온다 — 원본 구역만 찾으면 「대상 없음」이
        # 되어 **묶인 곳에는 지시를 낼 수 없다.** 둘 다 받는다.
        src = None
        if b.get("hotspot"):
            hid = b["hotspot"]
            src = next((h for h in blk.get("hotspots", []) if h["id"] == hid), None)
            if src is None:
                from greenalgae.service.alert import rules as _rules
                for c in clusters.merge(blk.get("hotspots") or [], _rules.cluster_k()):
                    if c["id"] == hid:
                        src = c
                        break
        if src is None and b.get("lat") is None:
            return {"error": "대상 없음 (hotspot 또는 lat/lon 필요)"}
        row = {
            "id": store.next_id("tickets", "T"),
            "created_at": now(), "date": date, "method": mid,
            # 묶음이면 몇 곳이 묶였는지 남긴다 — 배가 한 자리만 가는 게 아니다
            "source": (("%s 구역 %s%s" % (blk.get("short", mid), src["id"],
                                        (" (%d곳: %s)" % (src["n_zone"], ", ".join(src["members"])))
                                        if (src.get("n_zone") or 1) > 1 else ""))
                       if src else "지도 지정"),
            "zones": src.get("members") if src else None,
            "lat": src["lat"] if src else b["lat"],
            "lon": src["lon"] if src else b["lon"],
            "ha": src.get("ha") if src else None,
            "grade": src.get("grade") if src else None,
            "radius_m": src.get("radius_m") if src else None,
            "work": b.get("work") or WORKS[0],
            "assignee": b.get("assignee"), "due": b.get("due"),
            "memo": b.get("memo", ""), "status": "대기",
        }
        return store.put("tickets", row)


RESTART_CODE = 3


def restart_later(delay=0.7):
    """응답을 보낸 뒤 종료 코드 3 으로 나간다 — web/serve.py 의 감독 루프가 다시 띄운다.
    경로가 import 시점 상수라 프로세스를 새로 여는 것이 유일하게 깨끗한 길이다."""
    def go():
        time.sleep(delay)
        os._exit(RESTART_CODE)
    threading.Thread(target=go, daemon=True).start()


def serve(port=PORT, host="127.0.0.1", open_browser=True, log=print):
    src, dates = payload.source_of()
    if src == "none":
        log("  색인 없음 — 빈 상태로 뜹니다. 산출 › 촬영일 화면에서 산출 → 색인을 실행하십시오.")
    else:
        log("  자료원 — 색인 · 촬영일 %d일 (%s)" % (len(dates), ", ".join(dates[:5])))

    url = "http://%s:%d/" % ("127.0.0.1" if host in ("0.0.0.0", "") else host, port)
    srv = None
    for i in range(12):                      # 재시작 직후엔 앞 프로세스의 포트가 아직 안 풀렸을 수 있다
        try:
            srv = ThreadingHTTPServer((host, port), Handler)
            break
        except OSError as e:
            if i == 11:
                raise
            log("  포트 %d 대기 중… (%s)" % (port, e))
            time.sleep(0.5)
    srv.daemon_threads = True
    log("  녹조누리 — %s  · 지역 %s" % (url, regions.active()["name"]))
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("\n  내립니다.  (돌고 있던 학습·산출도 같이 멈춥니다)")
    finally:
        srv.server_close()
