# -*- coding: utf-8 -*-
r"""라벨링 웹앱 — 서버 (docs/DESIGN.md §3).

    python tools/webapp.py                    # 브라우저가 자동으로 열린다
    python tools/webapp.py --port 8800

왜 웹인가
    tkinter 판은 슬라이더를 움직일 때마다 numpy 가 히트맵 전체를 다시 만들었다.
    웹은 5밴드를 **텍스처로 한 번만 올리고**, 색·확대·오버레이를 전부 **셰이더에서** 처리한다.
    → 색 상한/투명도/확대가 60fps 로 즉각 반응한다. 라벨링은 몇십 시간짜리 작업이라
      반응 속도가 곧 피로도다.

의존성 없음 (stdlib http.server). numpy 만 쓴다.

라벨 의미 (docs/DESIGN.md §1·§4) — ★ 임계값 위만 녹조:
    label = where(draft > 임계값, draft, NaN)   손 안 댄 곳: 임계 위=지수, 아래=NaN
    edit 1 = 지움       → label = NaN            오인식 (나무·정반사)
         2 = 진하기 조정 → label = val            놓친 녹조·스컴 (임계 무시하고 남긴다)
         3 = 판단 불가   → 손실·평가에서 제외

    NaN = "녹조 아님". 임계값은 사람이 눈으로 정한다 (실측이 없으므로).
"""
import argparse
import io
import json
import mimetypes
import os
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
BAND_SCALE = 4.0 / 65535.0        # 반사율 → uint16 (정반사로 1.0 넘는 값까지 담는다)

# K-water greenalgae.tif 로 잰 촬영일별 녹조 강도 (DATA.md ⑨).
ALGAE = {
    "20220920": (37.8, "심함"), "20220916": (36.3, "심함"), "20220831": (26.3, "보통"),
    "20221013": (12.0, "보통"), "20221011": (11.3, "보통"), "20221015": (10.1, "보통"),
    "20221019": (8.9, "약함"), "20221005": (5.7, "약함"), "20220819": (2.0, "약함"),
    "20221021": (0.7, "없음"), "20220812": (0.3, "없음"), "20221017": (0.1, "없음"),
}

ROOT = "./dataset"
_cache = {}
_lock = threading.Lock()


# ────────────────────────── 데이터 ──────────────────────────
def date_dirs():
    out = []
    for d in sorted(os.listdir(ROOT)) if os.path.isdir(ROOT) else []:
        p = os.path.join(ROOT, d)
        if not os.path.isdir(p):
            continue
        caps = sorted(f[4:-6] for f in os.listdir(p)
                      if f.startswith("IMG_") and f.endswith("_x.npy"))
        if not caps:
            continue
        done = sum(1 for c in caps if os.path.exists(os.path.join(p, f"IMG_{c}_label.npy")))
        pct, tag = ALGAE.get(d, (0.0, "?"))
        out.append({"date": d, "captures": len(caps), "done": done,
                    "algae": pct, "algae_tag": tag})
    out.sort(key=lambda r: -r["algae"])
    return out


def capture_list(date):
    p = os.path.join(ROOT, date)
    caps = sorted(f[4:-6] for f in os.listdir(p)
                  if f.startswith("IMG_") and f.endswith("_x.npy"))
    out = []
    for c in caps:
        st = os.path.join(p, f"IMG_{c}")
        done = os.path.exists(st + "_label.npy")
        n_edit = 0
        if done:
            e = np.load(st + "_edit.npy", mmap_mode="r")
            n_edit = int((np.asarray(e) > 0).sum())
        out.append({"cid": c, "done": done, "edited": n_edit})
    return out


def load_capture(date, cid):
    key = (date, cid)
    with _lock:
        if key in _cache:
            return _cache[key]
    st = os.path.join(ROOT, date, f"IMG_{cid}")
    x = np.load(st + "_x.npy").astype(np.float32)            # (5,H,W) 반사율
    draft = np.load(st + "_draft.npy").astype(np.float32)    # (H,W) NaN=물 아님
    valid = np.load(st + "_valid.npy")

    H, W = draft.shape
    edit = np.zeros((H, W), np.uint8)
    val = np.zeros((H, W), np.float32)
    if os.path.exists(st + "_edit.npy"):
        edit = np.load(st + "_edit.npy").astype(np.uint8)
        lab = np.load(st + "_label.npy").astype(np.float32)
        m = edit == 2
        val[m] = lab[m]

    # 표시용 스트레치 기준 (밴드별 p2/p98). 셰이더 uniform 으로 넘긴다.
    v = valid
    st_lo, st_hi = [], []
    for i in range(5):
        a = x[i][v]
        lo, hi = (np.percentile(a, [2, 98]) if a.size else (0.0, 1.0))
        st_lo.append(float(lo)); st_hi.append(float(hi))

    # 자연색 RGB 표시용 — raw 밴드를 그대로 합성하되 '물(중앙값) 밝기'만 고정 목표로 맞춘다.
    #  ★ 세 밴드에 같은 배율을 곱한다 → 밴드 비율(=자연색)이 그대로 보존된다.
    #  ★ 배율 기준을 p99.5(밝은 꼬리)가 아니라 중앙값으로 잡는다 → 정반사·밝은 물체가 있어도
    #     물이 캄캄해지지 않고, 캡처마다 밝기가 일정하다. (x 순서 [B,G,R,RE,NIR])
    lum = 0.3 * x[2][v] + 0.6 * x[1][v] + 0.1 * x[0][v]
    Lmed = float(np.median(lum)) if lum.size else 0.3
    rgb_scale = 0.5 / max(Lmed, 1e-6)      # 물 밝기를 0.5 근처로

    meta = {}
    mp = os.path.join(ROOT, date, "_meta.json")
    if os.path.exists(mp):
        meta = json.load(open(mp, encoding="utf-8"))
    br = meta.get("brush", {})

    rec = {
        "x": np.clip(x / BAND_SCALE, 0, 65535).astype("<u2"),   # (5,H,W) uint16
        "draft": draft.astype("<f4"),
        "valid": valid.astype(np.uint8),
        "edit": edit,
        "val": val.astype("<f4"),
        "info": {
            "date": date, "cid": cid, "w": int(W), "h": int(H),
            "bandScale": BAND_SCALE, "stretchLo": st_lo, "stretchHi": st_hi,
            "rgbScale": rgb_scale,
            "rgbGamma": 1.0 / 1.4,      # 물 장면은 감마<1 로 어두운 영역을 들어올린다
            "offsets": br.get("offsets", [0.05, 0.10, 0.15]),
            "baseLevel": br.get("base_level", 0.0),
            "scumLevel": br.get("scum_level", 0.30),
            "vmin": br.get("vmin", 0.0), "vmax": br.get("vmax", 0.20),
            "threshold": br.get("threshold", 0.05),
            "saved": os.path.exists(st + "_label.npy"),
        },
    }
    with _lock:
        if len(_cache) > 6:
            _cache.pop(next(iter(_cache)))
        _cache[key] = rec
    return rec


def save_capture(date, cid, edit, val, thresh):
    """edit/val + 임계값 → label.npy + edit.npy.

    ★ 임계값 위 화소만 지수를 갖는다. 나머지는 NaN.
        label = draft         (draft > thresh)          임계 위 = 지수
              = NaN           (draft <= thresh)         임계 아래 = 없음
        label[edit==1] = NaN                            지움
        label[edit==2] = val                            진하기 조정 (임계 무시하고 남긴다)
    """
    st = os.path.join(ROOT, date, f"IMG_{cid}")
    draft = np.load(st + "_draft.npy").astype(np.float32)
    label = np.where(np.isfinite(draft) & (draft > thresh), draft, np.nan).astype(np.float32)
    label[edit == 1] = np.nan
    m = edit == 2
    label[m] = val[m]
    np.save(st + "_label.npy", label.astype(np.float32))
    np.save(st + "_edit.npy", edit.astype(np.uint8))
    _persist_threshold(date, thresh)
    with _lock:
        _cache.pop((date, cid), None)
    return {"ok": True, "counts": {str(k): int((edit == k).sum()) for k in (1, 2, 3)}}


def _persist_threshold(date, thresh):
    """사용자가 조절한 임계값을 그 촬영일 _meta.json 에 저장 → 다음에 열 때 그대로."""
    mp = os.path.join(ROOT, date, "_meta.json")
    try:
        meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        meta.setdefault("brush", {})["threshold"] = round(float(thresh), 4)
        json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass


# ────────────────────────── HTTP ──────────────────────────
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/octet-stream", cache=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=31536000" if cache else "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj):
        self._send(200, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        p = self.path.split("?")[0]
        try:
            if p == "/" or p == "/index.html":
                return self._file("index.html")
            if re.fullmatch(r"/(app\.js|style\.css|gl\.js)", p):
                return self._file(p[1:])
            if p == "/api/dates":
                return self._json(date_dirs())

            m = re.fullmatch(r"/api/captures/(\d+)", p)
            if m:
                return self._json(capture_list(m.group(1)))

            m = re.fullmatch(r"/api/cap/(\d+)/(\w+)/(info|bands|draft|valid|edit|val)", p)
            if m:
                date, cid, what = m.groups()
                rec = load_capture(date, cid)
                if what == "info":
                    return self._json(rec["info"])
                return self._send(200, rec[{"bands": "x"}.get(what, what)].tobytes())

            self._send(404, b"not found", "text/plain")
        except Exception as ex:
            import traceback
            traceback.print_exc()
            self._send(500, str(ex).encode(), "text/plain")

    def do_POST(self):
        m = re.fullmatch(r"/api/cap/(\d+)/(\w+)/save", self.path.split("?")[0])
        if not m:
            return self._send(404, b"not found", "text/plain")
        date, cid = m.groups()
        q = self.path.split("?", 1)
        thresh = 0.05
        if len(q) > 1:
            mm = re.search(r"thresh=([-\d.]+)", q[1])
            if mm:
                thresh = float(mm.group(1))
        n = int(self.headers.get("Content-Length", 0))
        buf = b""
        while len(buf) < n:
            chunk = self.rfile.read(min(1 << 20, n - len(buf)))
            if not chunk:
                break
            buf += chunk
        try:
            info = load_capture(date, cid)["info"]
            H_, W_ = info["h"], info["w"]
            npx = H_ * W_
            edit = np.frombuffer(buf[:npx], np.uint8).reshape(H_, W_)
            val = np.frombuffer(buf[npx:npx + npx * 4], "<f4").reshape(H_, W_)
            return self._json(save_capture(date, cid, edit.copy(), val.copy(), thresh))
        except Exception as ex:
            import traceback
            traceback.print_exc()
            return self._send(500, str(ex).encode(), "text/plain")

    def _file(self, name):
        path = os.path.join(WEB, name)
        if not os.path.exists(path):
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(path)[0] or "text/plain"
        with open(path, "rb") as f:
            body = f.read()
        self._send(200, body, ctype + ("; charset=utf-8" if ctype.startswith("text") else ""))


def main():
    global ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="./dataset")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    ROOT = a.root

    ds = date_dirs()
    if not ds:
        raise SystemExit(f"{os.path.abspath(ROOT)} 에 전처리된 촬영일이 없다.\n"
                         f"먼저:  python tools/preprocess.py 20220920 --stride 4")
    print("녹조 라벨링 웹앱")
    print("─" * 56)
    for d in ds:
        print(f"  {d['date']}   {d['captures']:3d}캡처   완료 {d['done']:3d}   "
              f"녹조 {d['algae']:4.1f}%  {d['algae_tag']}")
    url = f"http://127.0.0.1:{a.port}/"
    print("─" * 56)
    print(f"  {url}   (Ctrl+C 로 종료)")

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    if not a.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료")


if __name__ == "__main__":
    main()
