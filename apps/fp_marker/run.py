# -*- coding: utf-8 -*-
"""오탐 표시 도구 — 기존식 산출물을 원본 해상도로 보면서 '녹조가 아닌 곳'을 칠한다.

    python apps/fp_marker/run.py          →  http://127.0.0.1:8009

무엇을 하는 도구인가
--------------------
`build_baseline24.py` 가 만든 24일치 기준 산출물(RGB·물마스크·식②·Chl-a)을
**원본 해상도 그대로** 타일로 띄우고, 사람이 확대해 보면서
**물 영역 안인데 확실히 녹조가 아닌 곳**(배·부표·구조물·돌·섬·정반사)을 칠한다.

칠한 결과는 `data/03_derived/fp_marks/<촬영일>.png` 로 저장되고,
그것이 곧 **오탐 판정의 정답**이 된다. 판정은 사람이 하고 도구는 보여주기만 한다.

레이어
------
  rgb    자연색 (바탕)
  water  기관 물마스크 ndwi_b.tif
  m2     식② NDCI > 0.10 판정
  chla   기관 산출 Chl-a — 임계 슬라이더 또는 컬러맵
  honam  회남 14항 재현값 (참고)

브이월드 (fetch_vworld.py 로 미리 구움 — 없으면 그 항목만 조용히 빠진다)
  vbase   일반지도를 정사영상 격자에 맞춘 것        바탕으로 교체 가능
  vsat    위성영상을 정사영상 격자에 맞춘 것        바탕으로 교체 가능
  vwater  일반지도 호소 폴리곤 = **상시 수역**      경계선으로 겹쳐 본다

왜 브이월드를 겹치나 — 그날의 NDWI 물마스크는 녹조·부유물·정반사에서 물을 놓친다
(20220812 실측: 물 안쪽에 구멍이 뚫린다). 브이월드 수역은 그날 영상과 무관한 제3의 기준이라
"여기가 물인가 육지인가"를 흔들리지 않게 잡아 준다.
"""

import io
import argparse
import json
import os
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BASE = os.path.join(ROOT, "data", "03_derived", "baseline24")
MARKS = os.path.join(ROOT, "data", "03_derived", "fp_marks")
WEB = os.path.join(HERE, "web")
PORT = 8009

# 1~5 = 확실히 녹조 **아님**(오탐 판정용) · 6 = 확실히 녹조 **임**(미탐 판정용)
# 단일 판정만 쓰고 싶으면 5(기타)와 6만 쓰면 된다
KINDS = {1: "배·부표", 2: "구조물", 3: "돌·섬", 4: "정반사", 5: "기타(녹조 아님)",
         6: "★ 녹조 확실"}
NEG = (1, 2, 3, 4, 5)      # 녹조 아님
POS = (6,)                 # 녹조 맞음

# ── 채점할 학습 판정 목록 ────────────────────────────────────────────
# 원래 있던 3종은 여기에 두고, 새로 학습한 모델은 judges.json 이 더한다
# (src/analysis/add_new_model.py 가 굽고 등재한다 — 이 파일은 고치지 않는다).
JUDGES = os.path.join(BASE, "judges.json")
BUILTIN_JUDGES = ({"key": "model", "이름": "1차 UNet", "tau": 0.3},
                  {"key": "model_att", "이름": "1차 AttUNet", "tau": 0.1},
                  {"key": "model_new", "이름": "새 6채널", "tau": 0.5})
_jcache = {"mtime": None, "list": None}


def judges():
    """채점 대상 판정 = 내장 3종 + judges.json. 파일이 없으면 내장만."""
    mt = os.path.getmtime(JUDGES) if os.path.isfile(JUDGES) else 0
    if _jcache["mtime"] == mt:
        return _jcache["list"]
    extra = []
    if mt:
        try:
            with open(JUDGES, encoding="utf-8") as f:
                extra = json.load(f).get("judges", []) or []
        except Exception as e:
            print(f"  [judges.json] 읽기 실패 — 내장 판정만 씁니다: {e}", flush=True)
    seen, out = set(), []
    for j in list(BUILTIN_JUDGES) + list(extra):
        k = j.get("key")
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(j)
    _jcache.update(mtime=mt, list=out)
    return out


def judge_arr(date, key, shape):
    """판정 래스터 한 장을 요청한 격자로 돌려준다 — 없으면 None.

    이 파일들은 **축소본 격자**로 굽힌다(`add_model_layers.py` · `add_new_model.py`).
    정답(마크)은 원본 격자라 여기서 맞춰 준다. 확률·지수라도 **최근접**을 쓴다 —
    선형 보간은 없던 중간값을 만들어 임계 판정을 흐린다.
    """
    ck = f"j:{date}|{key}|{shape[0]}x{shape[1]}"
    if ck in _cache:
        return _cache[ck]
    d = os.path.join(BASE, date)
    a = None
    for name in (f"view_{key}.f16", f"{key}.f16"):
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        raw = np.fromfile(p, dtype=np.float16)
        # 격자는 meta.json 이 알고 있다. 축소본·원본 둘 다 후보로 둔다.
        try:
            with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
            cands = [(meta.get("축소본") or {}).get("rgb"), meta.get("격자")]
        except Exception:
            cands = []
        for hw in cands:
            if hw and raw.size == int(hw[0]) * int(hw[1]):
                a = raw.reshape(int(hw[0]), int(hw[1]))
                break
        if a is not None:
            break
    if a is None:
        _cache[ck] = None
        return None
    a = np.asarray(a, np.float32)
    if a.shape != tuple(shape):
        h, w = a.shape
        yi = np.clip((np.arange(shape[0]) * h / shape[0]).astype(int), 0, h - 1)
        xi = np.clip((np.arange(shape[1]) * w / shape[1]).astype(int), 0, w - 1)
        a = a[yi][:, xi]
    _cache[ck] = a
    return a

_cache = {"date": None, "rgb": None, "water": None, "m2": None,
          "chla": None, "honam": None, "ndci": None, "shape": None,
          "model": None, "model_att": None, "model_new": None}
_lock = threading.Lock()


def _index():
    p = os.path.join(BASE, "index.json")
    return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else []


def _load(date, view=False):
    """촬영일 하나를 메모리에 올린다.

    view=True 면 **미리 만들어 둔 축소본**(view_*)을 쓴다 — 원본 PNG(8190×7167)를
    매번 디코딩하면 첫 화면이 수십 초 걸린다. 전체를 훑을 때는 축소본으로 충분하다.
    """
    key = f"{date}|{'v' if view else 'o'}"
    with _lock:
        if _cache["date"] == key:
            return
        d = os.path.join(BASE, date)
        meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
        pre = "view_" if view else ""
        vs = (meta.get("축소본") or {}).get("rgb")
        H, W = (vs if (view and vs) else meta["격자"])
        rgb = np.asarray(Image.open(os.path.join(d, pre + "rgb.png")).convert("RGB"))
        H, W = rgb.shape[0], rgb.shape[1]

        def mask(name):
            p = os.path.join(d, pre + name)
            if not os.path.isfile(p):
                p = os.path.join(d, name)
            if not os.path.isfile(p):
                return None
            a = np.asarray(Image.open(p).convert("L")) > 127
            return a if a.shape == (H, W) else None

        def f16(name):
            # 축소본 뷰에서도 원본 파일이 격자에 맞으면 그것을 쓴다
            for cand in ((pre + name, name) if pre else (name,)):
                p = os.path.join(d, cand)
                if not os.path.isfile(p):
                    continue
                a = np.memmap(p, dtype=np.float16, mode="r")
                if a.size == H * W:
                    return a.reshape(H, W)
            return None

        # 촬영일이 바뀌면 지연 적재해 둔 바탕 이미지·판정 래스터는 버린다 (한 장이 176MB 다)
        for k in [k for k in _cache if k.startswith("img:") or k.startswith("j:")]:
            _cache.pop(k)

        _cache.update(date=key, shape=(H, W), full=meta["격자"], rgb=rgb,
                      dir=d, pre=pre,
                      water=mask("water.png"), m2=mask("m2.png"),
                      vwater=mask("vwater.png"),
                      chla=f16("chla.f16"), honam=f16("honam.f16"), ndci=f16("ndci.f16"),
                      # 학습 모델 확률 (add_model_layers.py 산출 — 축소본 격자에만 있다)
                      model=f16("model.f16"), model_att=f16("model_att.f16"),
                      model_new=f16("model_new.f16"))


def _bgimg(name):
    """바탕 이미지(브이월드) 한 장 — **부를 때만** 읽는다.

    원본 격자 한 장이 176MB 라 _load 에서 미리 다 읽으면 촬영일 전환이 느려진다.
    """
    if name in (None, "", "rgb"):
        return _cache["rgb"]
    with _lock:
        k = "img:" + name
        if k in _cache:
            return _cache[k]
        d, pre, (H, W) = _cache["dir"], _cache["pre"], _cache["shape"]
        img = None
        for stem in ([pre + name, name] if pre else [name]):
            for ext in (".png", ".jpg"):
                p = os.path.join(d, stem + ext)
                if not os.path.isfile(p):
                    continue
                a = np.asarray(Image.open(p).convert("RGB"))
                if a.shape[:2] == (H, W):
                    img = a
                    break
            if img is not None:
                break
        _cache[k] = img
        return img


def _outline(m, w=1):
    """마스크의 테두리만 남긴다 — 면을 덮으면 밑의 영상이 안 보인다."""
    e = np.zeros(m.shape, bool)
    e[:-1, :] |= m[:-1, :] ^ m[1:, :]
    e[:, :-1] |= m[:, :-1] ^ m[:, 1:]
    for _ in range(max(0, int(w) - 1)):
        g = e.copy()
        g[:-1, :] |= e[1:, :]; g[1:, :] |= e[:-1, :]
        g[:, :-1] |= e[:, 1:]; g[:, 1:] |= e[:, :-1]
        e = g
    return e


def _marks_path(date):
    os.makedirs(MARKS, exist_ok=True)
    return os.path.join(MARKS, f"{date}.png")


def _has_marks(date):
    """실제로 칠한 화소가 있나 — 축소본으로 세므로 큰 파일도 즉시 판정된다."""
    p = _marks_path(date)
    if not os.path.isfile(p):
        return False
    try:
        im = Image.open(p)
        im.draft("L", (512, 512))              # 디코딩 자체를 줄여 읽는다
        return bool(np.asarray(im.convert("L")).any())
    except Exception:
        return False


def _load_marks(date, shape):
    p = _marks_path(date)
    if os.path.isfile(p):
        a = np.asarray(Image.open(p).convert("L"))
        if a.shape == shape:
            return a.copy()
    return np.zeros(shape, np.uint8)


COLORS = {1: (255, 60, 60), 2: (255, 160, 0), 3: (180, 100, 255),
          4: (0, 200, 255), 5: (255, 255, 0), 6: (60, 255, 120)}

_qcache = {}


def _q_thresh(date, layer, pct):
    """그 촬영일 물 영역에서 상위 pct% 에 해당하는 값. 촬영일마다 스케일이 달라 필수."""
    k = (date, layer, round(pct, 2))
    if k in _qcache:
        return _qcache[k]
    a = _cache.get(layer)
    wt = _cache.get("water")
    if a is None:
        return np.inf
    v = np.asarray(a[wt] if wt is not None else a, np.float32).ravel()
    v = v[np.isfinite(v)]
    t = float(np.percentile(v, 100 - pct)) if v.size else np.inf
    _qcache[k] = t
    return t


def _range(date, layer):
    """컬러맵 범위 — 그 촬영일 물 영역의 2~98 분위수.

    촬영일마다 값 범위가 완전히 다르므로(기관 Chl-a 중앙 0~7) 고정 범위로는 아무것도 안 보인다.
    """
    k = (date, layer, "rng")
    if k in _qcache:
        return _qcache[k]
    a = _cache.get(layer)
    wt = _cache.get("water")
    if a is None:
        return (0.0, 1.0)
    v = np.asarray(a[wt] if wt is not None else a, np.float32).ravel()
    v = v[np.isfinite(v)]
    r = (float(np.percentile(v, 2)), float(np.percentile(v, 98))) if v.size else (0.0, 1.0)
    if r[1] - r[0] < 1e-6:
        r = (r[0], r[0] + 1.0)
    _qcache[k] = r
    return r


def render(date, x, y, w, h, out, layers, chla_q, chla_max, view=False, bg="rgb"):
    """원본 좌표 (x,y,w,h) 를 잘라 out×out 로 줄여 PNG 로 돌려준다.

    chla_q = 식① 을 표시할 **상위 몇 %** (0 이면 컬러맵).
             기관 Chl-a 는 촬영일마다 스케일이 완전히 달라(중앙 0~7) 고정 임계가 작동하지 않는다.
             그래서 분위수로 잡는다.
    """
    _load(date, view)
    H, W = _cache["shape"]
    fullH, fullW = _cache.get("full") or (H, W)
    sc = W / max(fullW, 1)                      # 축소본이면 원본좌표를 줄여서 받는다
    if sc != 1.0:
        x, y, w, h = int(x * sc), int(y * sc), max(1, int(w * sc)), max(1, int(h * sc))
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    src = _bgimg(bg)
    if src is None:                       # 브이월드가 아직 없는 촬영일이면 조용히 드론 RGB
        src = _cache["rgb"]
    sub = src[y0:y1, x0:x1].astype(np.float32) / 255.0

    def blend(mask, color, alpha):
        if mask is None or not mask.any():
            return
        c = np.array(color, np.float32) / 255.0
        sub[mask] = (1 - alpha) * sub[mask] + alpha * c

    wt = _cache["water"]
    vw = _cache.get("vwater")
    if "water" in layers and wt is not None:
        blend(~wt[y0:y1, x0:x1], (20, 20, 60), 0.35)          # 물 아닌 곳을 어둡게
    if "vdim" in layers and vw is not None:
        # 브이월드 기준 육지를 어둡게 — 그날 NDWI 가 놓친 물을 살려 둔다
        blend(~vw[y0:y1, x0:x1], (60, 10, 40), 0.40)

    # 기존식은 **임계를 씌우지 않고 연속값 그대로** 보여준다.
    # 임계를 걸면 그 임계가 결과를 만들어버려 '실제로 어디가 높은가'를 볼 수 없다.
    # 한 번에 하나만 — 두 지수를 겹치면 어느 쪽이 무엇을 하는지 구분이 안 된다.
    jkeys = [j["key"] for j in judges()]
    idx = next((k for k in ("ndci", "chla", "honam", *jkeys) if k in layers), None)
    full_arr = _cache.get(idx) if idx else None
    if idx and full_arr is None and idx in jkeys:
        full_arr = judge_arr(date, idx, (H, W))      # 축소본 f16 → 지금 격자로
    if idx and full_arr is not None:
        import matplotlib.pyplot as plt
        v = np.asarray(full_arr[y0:y1, x0:x1], np.float32)
        wm = wt[y0:y1, x0:x1] if wt is not None else np.ones(v.shape, bool)
        if idx in jkeys:
            # 확률(0~1)이면 그대로, 지수 연속값이면 물 영역 2~98 분위수로 편다
            fin = np.asarray(full_arr[wt] if wt is not None else full_arr, np.float32)
            fin = fin[np.isfinite(fin)]
            lo, hi = ((0.0, 1.0) if (fin.size and float(fin.max()) <= 1.5)
                      else (float(np.percentile(fin, 2)), float(np.percentile(fin, 98)))
                      if fin.size else (0.0, 1.0))
        else:
            lo, hi = _range(date, idx)
        t = np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)
        rgbmap = plt.get_cmap("jet")(t)[..., :3].astype(np.float32)
        sub[wm] = 0.30 * sub[wm] + 0.70 * rgbmap[wm]
    if "m2" in layers and _cache["m2"] is not None:
        # 운영 판정(NDCI>0.10) — 참고용 윤곽. 기본은 꺼져 있다
        blend(_cache["m2"][y0:y1, x0:x1], (255, 40, 40), 0.45)

    # 브이월드 상시 수역 경계선 — 축소해 보낼 때도 보이도록 굵기를 배율에 맞춘다
    lw = max(1, int(round((x1 - x0) / max(out, 1))))
    if "vwater" in layers and vw is not None:
        blend(_outline(vw[y0:y1, x0:x1], lw), (255, 0, 255), 0.95)
    if "wline" in layers and wt is not None:
        blend(_outline(wt[y0:y1, x0:x1], lw), (0, 255, 255), 0.90)

    # 마크는 **클라이언트가 자기 캔버스에 그린다** — 서버 왕복을 없애야 칠하기가 즉각 반응한다.

    im = Image.fromarray((np.clip(sub, 0, 1) * 255).astype(np.uint8))
    if im.width != out or im.height != out:
        im = im.resize((max(1, out), max(1, out)), Image.NEAREST if (x1-x0) < out else Image.BILINEAR)
    b = io.BytesIO()
    im.save(b, format="PNG")
    return b.getvalue()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        try:
            if p in ("/", "/index.html"):
                return self._send(200, open(os.path.join(WEB, "index.html"), "rb").read(),
                                  "text/html; charset=utf-8")
            if p.startswith("/web/"):
                f = os.path.join(WEB, os.path.basename(p))
                if not os.path.isfile(f):
                    return self._send(404, b"no")
                ct = "text/javascript" if f.endswith(".js") else "text/css"
                return self._send(200, open(f, "rb").read(), ct + "; charset=utf-8")
            if p == "/api/dates":
                idx = _index()
                done = {re.sub(r"\.png$", "", f) for f in os.listdir(MARKS)} if os.path.isdir(MARKS) else set()
                for m in idx:
                    # 파일이 있다 ≠ 칠했다 — 지우개만 써도 빈 파일이 남는다.
                    # 빈 파일을 '완료'로 표시하면 안 칠한 날을 칠한 줄 알고 넘어간다.
                    m["marked"] = (m["촬영일"] in done
                                   and _has_marks(m["촬영일"]))
                    m["vworld"] = os.path.isfile(
                        os.path.join(BASE, m["촬영일"], "vwater.png"))
                # judges = 내장 3종 + judges.json (새로 학습한 모델). 화면이 이걸로 항목을 만든다.
                return self._send(200, json.dumps(
                    {"dates": idx, "kinds": KINDS, "judges": judges()}, ensure_ascii=False))
            if p == "/api/tile":
                png = render(q["date"], int(q["x"]), int(q["y"]), int(q["w"]), int(q["h"]),
                             int(q.get("out", 900)),
                             set(filter(None, q.get("layers", "").split(","))),
                             float(q.get("q", 0)), float(q.get("cmax", 57)),
                             view=(q.get("view") == "1"), bg=q.get("bg", "rgb"))
                if png is None:
                    return self._send(404, b"out of range", "text/plain")
                return self._send(200, png, "image/png")
            if p == "/api/stats":
                return self._send(200, json.dumps(
                    stats(q["date"], float(q.get("q", 10) or 10)), ensure_ascii=False))
            if p == "/api/marks":
                # 저장된 마크를 클라 캔버스 크기로 줄여 보낸다 (색 없이 유형값 그대로)
                date = q["date"]
                _load(date)
                H, W = _cache["shape"]
                mk = _load_marks(date, (H, W))
                side = int(q.get("side", 4096))
                im = Image.fromarray(mk)
                sc = min(1.0, side / max(W, H))
                if sc < 1.0:
                    im = im.resize((max(1, int(W * sc)), max(1, int(H * sc))), Image.NEAREST)
                b = io.BytesIO(); im.save(b, format="PNG")
                return self._send(200, b.getvalue(), "image/png")
        except Exception as e:
            return self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        self._send(404, b"no")

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            if u.path == "/api/paint":
                date = body["date"]
                _load(date)
                H_, W_ = _cache["shape"]
                mk = _load_marks(date, (H_, W_))
                kind = int(body.get("kind", 5))
                r = int(body.get("r", 12))
                for (px, py) in body.get("pts", []):
                    x0, y0 = max(0, int(px) - r), max(0, int(py) - r)
                    x1, y1 = min(W_, int(px) + r + 1), min(H_, int(py) + r + 1)
                    if x1 <= x0 or y1 <= y0:
                        continue
                    yy, xx = np.ogrid[y0:y1, x0:x1]
                    circ = (xx - px) ** 2 + (yy - py) ** 2 <= r * r
                    if kind == 0:
                        mk[y0:y1, x0:x1][circ] = 0
                    else:
                        mk[y0:y1, x0:x1][circ] = kind
                Image.fromarray(mk).save(_marks_path(date), optimize=True)
                return self._send(200, json.dumps({"ok": True, "painted": int((mk > 0).sum())}))

            if u.path == "/api/fill":
                # 테두리를 브러시로 그린 뒤 안쪽을 클릭하면 그 안을 채운다.
                # 이미 칠해진 화소(어떤 유형이든)를 벽으로 삼는다.
                import cv2
                date = body["date"]
                _load(date)
                Hh, Ww = _cache["shape"]
                mk = _load_marks(date, (Hh, Ww))
                kind = int(body.get("kind", 5))
                sx, sy = int(body["x"]), int(body["y"])
                if not (0 <= sx < Ww and 0 <= sy < Hh):
                    return self._send(400, json.dumps({"error": "범위 밖"}, ensure_ascii=False))
                if mk[sy, sx] != 0:
                    return self._send(200, json.dumps(
                        {"ok": False, "reason": "이미 칠해진 곳입니다. 빈 곳 안쪽을 클릭하세요."},
                        ensure_ascii=False))
                free = (mk == 0).astype(np.uint8)          # 채울 수 있는 영역
                # floodFill 마스크는 2px 크게, 테두리는 막아 둔다(새어나가면 전체가 칠해진다)
                ff = np.zeros((Hh + 2, Ww + 2), np.uint8)
                ff[0, :] = ff[-1, :] = ff[:, 0] = ff[:, -1] = 1
                n, _, _, _ = cv2.floodFill(free, ff, (sx, sy), 2, 0, 0,
                                           4 | cv2.FLOODFILL_FIXED_RANGE)
                filled = (free == 2)
                lim = int(body.get("limit", 8_000_000))
                if filled.sum() > lim:
                    return self._send(200, json.dumps(
                        {"ok": False, "reason": f"테두리가 닫히지 않았습니다 "
                                                f"({int(filled.sum()):,}화소가 채워질 뻔했습니다). "
                                                f"끊긴 곳을 이어 주세요."}, ensure_ascii=False))
                mk[filled] = kind
                Image.fromarray(mk).save(_marks_path(date), optimize=True)
                return self._send(200, json.dumps({"ok": True, "filled": int(filled.sum())}))
        except Exception as e:
            return self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        self._send(404, b"no")


def stats(date, chla_q=10.0):
    """칠한 영역을 정답으로 놓고 각 판정의 오탐률·정답구역 포착률을 낸다.

    사람이 칠하는 것은 '여기는 녹조가 아니다' 라는 사실 하나뿐이고,
    그것을 식②·식① 각각으로 채점한다. 그래서 칠할 때 식 레이어를 볼 필요가 없다.
    """
    _load(date)
    H_, W_ = _cache["shape"]
    mk = _load_marks(date, (H_, W_))
    wt = _cache["water"]
    m2 = _cache["m2"]
    ch = _cache["chla"]
    t1 = _q_thresh(date, "chla", chla_q) if ch is not None else np.inf

    # 학습 판정 — 내장 3종 + judges.json 이 더한 새 모델 (judges() 참고).
    # 임계는 `tau`(절대) 또는 `상위%`(그 촬영일 물 영역 분위수) 중 하나다.
    # 확률을 내는 모델은 tau, 지수 연속값을 내는 판정은 상위% 가 안전하다
    # (촬영일마다 스케일이 달라 절대 임계가 안 맞는다 — 식① 을 상위% 로 재는 이유와 같다).
    mods, taus = {}, {}
    for j in judges():
        key = j.get("key")
        v = judge_arr(date, key, (H_, W_))
        if v is None:
            continue                      # 그 촬영일에 그 판정이 없으면 조용히 빠진다
        name = j.get("이름") or key
        if j.get("상위%") is not None:
            vv = np.asarray(v[wt] if wt is not None else v, np.float32).ravel()
            vv = vv[np.isfinite(vv)]
            tau = float(np.percentile(vv, 100 - float(j["상위%"]))) if vv.size else np.inf
            taus[name] = f"상위 {j['상위%']}% (값 {round(tau, 4)})"
        else:
            tau = float(j.get("tau", 0.5))
            taus[name] = tau
        mods[name] = (np.asarray(v, np.float32), tau)

    out = {"촬영일": date, "칠한화소": int((mk > 0).sum()),
           "오탐대상화소": 0, "미탐대상화소": 0, "정답대상화소": 0,
           "오탐": {}, "미탐": {}, "정답률": {}, "평가화소": {}, "유형별": {},
           "식① 상위%": chla_q,
           "식① 임계값": (round(float(t1), 3) if np.isfinite(t1) else None),
           "모델 τ": taus,
           # 채점에서 빠진 판정 — 화면에 '없음'으로 띄워야 조용히 사라지지 않는다
           "빠진 판정": [ (j.get("이름") or j.get("key"))
                       for j in judges()
                       if (j.get("이름") or j.get("key")) not in mods ]}
    if wt is None:
        return out

    def valid_for(sel, which):
        """그 판정이 실제 값을 낸 화소만 평가한다. NaN을 음성으로 세면 안 된다."""
        if which == "m2":
            return sel if m2 is not None else np.zeros_like(sel)
        if which == "chla":
            return sel & np.isfinite(ch) if ch is not None else np.zeros_like(sel)
        v, _ = mods[which]
        return sel & np.isfinite(v)

    def yes(sel, which):
        """그 영역에서 그 방법이 '녹조'라고 한 비율(%)."""
        use = valid_for(sel, which)
        n = int(use.sum())
        if not n:
            return None
        if which == "m2":
            return round(float(m2[use].mean() * 100), 2)
        if which == "chla":
            return round(float((np.asarray(ch[use], np.float32) >= t1).mean() * 100), 2)
        v, tau = mods[which]
        return round(float((v[use] >= tau).mean() * 100), 2)

    def row(sel):
        """식②·식①·모델 3종을 한 줄로 — 삼자 대조."""
        d = {"식②": yes(sel, "m2"), "식①": yes(sel, "chla")}
        for n in mods:
            d[n] = yes(sel, n)
        return d

    neg = np.isin(mk, NEG) & wt          # 확실히 녹조 아님
    pos = np.isin(mk, POS) & wt          # 확실히 녹조 맞음
    out["오탐대상화소"] = int(neg.sum())
    out["미탐대상화소"] = int(pos.sum())
    out["정답대상화소"] = int(pos.sum())

    if neg.any():   # 오탐 = 녹조 아닌데 녹조라 한 비율
        out["오탐"] = row(neg)
    if pos.any():
        out["정답률"] = row(pos)  # 정답구역 포착률 = 녹조인 곳을 녹조라 한 비율
        out["미탐"] = {k: (None if v is None else round(100 - v, 2))
                      for k, v in out["정답률"].items()}
    methods = [("식②", "m2"), ("식①", "chla")] + [(name, name) for name in mods]
    for name, which in methods:
        out["평가화소"][name] = {
            "오탐": int(valid_for(neg, which).sum()),
            "정답": int(valid_for(pos, which).sum()),
        }
    for k, name in KINDS.items():
        sel = (mk == k) & wt
        if sel.any():
            out["유형별"][name] = dict(화소=int(sel.sum()), **row(sel),
                                     성격=("녹조 아님" if k in NEG else "녹조 맞음"))
    out["물밖에 칠함"] = int(((mk > 0) & ~wt).sum())

    # ── 브이월드 기준 자동 오탐 후보 (사람이 칠하지 않아도 나온다) ──────────
    # 브이월드 수역은 **만수위 기준**이라 그 밖은 육지일 가능성이 매우 높다.
    # 반대로 육지를 다 잡지는 못한다(저수위 노출지는 여전히 수역 안) — 정밀도는 높고 재현율은 낮다.
    # 그래서 이 값은 오탐의 **하한 추정**이지 오탐률 그 자체가 아니다.  참고 지표.
    vw = _cache.get("vwater")
    if vw is not None and vw.shape == (H_, W_):
        land = wt & ~vw                       # 그날 물마스크는 물이라 했으나 상시 수역 밖
        out["브이월드"] = {"상시수역 물비율%": round(float((vw & wt).sum() / max(int(wt.sum()), 1) * 100), 2),
                        "수역밖 물화소": int(land.sum())}
        if land.any():
            out["브이월드"]["수역밖에서 녹조라 함"] = row(land)
    return out


def main():
    ap = argparse.ArgumentParser(description="오탐·정답구역 평가 도구")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-open", action="store_true", help="브라우저를 자동으로 열지 않음")
    args = ap.parse_args()
    if not os.path.isdir(BASE):
        sys.exit(f"기준 산출물이 없다: {BASE}\n먼저 python src/analysis/build_baseline24.py 실행")
    os.makedirs(MARKS, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    url = f"http://127.0.0.1:{args.port}"
    print(f"오탐 표시 도구 → {url}")
    print(f"  기준 산출물 {BASE}")
    print(f"  표시 저장   {MARKS}")
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료")


if __name__ == "__main__":
    main()
