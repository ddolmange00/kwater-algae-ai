# -*- coding: utf-8 -*-
r"""라벨링 웹앱 — 서버 (docs/DESIGN.md §2·§3).

    python tools/webapp.py                    # 브라우저가 자동으로 열린다
    python tools/webapp.py --port 8800

라벨은 3-상태다 (docs/DESIGN.md §2). 사람은 최소한만 칠하고, 물의 녹조 유무는
NDCI 임계값이 자동으로 정한다.

    edit 0 = 자동      → NDCI > 임계 ? 녹조(1) : 없음(0)
         1 = 녹조 없음  → 0   (육지·나무·정반사·오탐)
         2 = 녹조 있음  → 1   (놓친 녹조·스컴)
         3 = 학습 제외  → 255 (땅↔물·스컴↔땅 경계)

저장 (label.npy, uint8):
    label = (NDCI > 임계) ? 1 : 0        # NDCI = (RedEdge−Red)/(RedEdge+Red), NDWI 안 씀
    label[edit==1] = 0 · label[edit==2] = 1 · label[edit==3] = 255 · label[~valid] = 255

의존성 없음 (stdlib http.server). numpy 만 쓴다.
"""
import argparse
import json
import mimetypes
import os
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

# 한국어 Windows 콘솔(cp949)에서 시작 안내의 '—' 등 출력 시 UnicodeEncodeError 로
# 서버가 시작도 못 하고 죽는 것을 막는다 (make_algae_labels.py 와 동일 가드).
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
BAND_SCALE = 4.0 / 65535.0        # 반사율 → uint16 (정반사로 1.0 넘는 값까지 담는다)
IGNORE = 255

# K-water greenalgae.tif 로 잰 촬영일별 녹조 강도 (참고용).
ALGAE = {
    "20220920": (37.8, "심함"), "20220916": (36.3, "심함"), "20220831": (26.3, "보통"),
    "20221013": (12.0, "보통"), "20221011": (11.3, "보통"), "20221015": (10.1, "보통"),
    "20221019": (8.9, "약함"), "20221005": (5.7, "약함"), "20220819": (2.0, "약함"),
    "20221021": (0.7, "없음"), "20220812": (0.3, "없음"), "20221017": (0.1, "없음"),
}

ROOT = "./dataset"
_cache = {}
_lock = threading.Lock()


def _ndci(x):
    """원본 반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI (H,W). NDWI 안 씀."""
    R, RE = x[2], x[3]
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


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
        if os.path.exists(st + "_edit.npy"):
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
    valid = np.load(st + "_valid.npy")
    H, W = valid.shape

    # 사람이 칠한 편집 상태 (있으면 이어서). 없으면 전부 '자동(0)'.
    edit = np.zeros((H, W), np.uint8)
    if os.path.exists(st + "_edit.npy"):
        edit = np.load(st + "_edit.npy").astype(np.uint8)

    # 배경 표시용 밴드별 스트레치 (p2/p98). 감마·밝기 보정 없음.
    v = valid.astype(bool)
    st_lo, st_hi = [], []
    for i in range(5):
        a = x[i][v]
        lo, hi = (np.percentile(a, [2, 98]) if a.size else (0.0, 1.0))
        st_lo.append(float(lo)); st_hi.append(float(hi))

    meta = {}
    mp = os.path.join(ROOT, date, "_meta.json")
    if os.path.exists(mp):
        meta = json.load(open(mp, encoding="utf-8"))
    br = meta.get("brush", {})

    rec = {
        "x": np.clip(x / BAND_SCALE, 0, 65535).astype("<u2"),   # (5,H,W) uint16
        # 0/255 로 보낸다. 셰이더 uValid 는 R8(UNORM)이라 바이트 1은 1/255=0.004 로 읽혀
        # `valid < 0.5` 에 걸려 유효 픽셀까지 30%로 어두워졌다(전체 화면이 어둡던 원인).
        # 255 로 보내면 유효=1.0, 무효=0.0 로 정확히 구분된다.
        "valid": (valid.astype(np.uint8) * 255),
        "edit": edit,
        "info": {
            "date": date, "cid": cid, "w": int(W), "h": int(H),
            "bandScale": BAND_SCALE, "stretchLo": st_lo, "stretchHi": st_hi,
            "threshold": br.get("threshold", 0.10),     # 촬영일별 NDCI 임계
            "alpha": br.get("alpha", 0.85),             # 라벨 오버레이 진하기 (0·1·255 3색)
            "saved": os.path.exists(st + "_label.npy"),
        },
    }
    with _lock:
        if len(_cache) > 6:
            _cache.pop(next(iter(_cache)))
        _cache[key] = rec
    return rec


def save_capture(date, cid, edit, thresh):
    """edit + NDCI 임계값 → label.npy (uint8 {0,1,255}) + edit.npy."""
    st = os.path.join(ROOT, date, f"IMG_{cid}")
    x = np.load(st + "_x.npy").astype(np.float32)
    valid = np.load(st + "_valid.npy").astype(bool)
    ndci = _ndci(x)

    label = (ndci > thresh).astype(np.uint8)     # 자동: 임계 위 = 녹조
    label[edit == 1] = 0                          # 녹조 없음
    label[edit == 2] = 1                          # 녹조 있음
    label[edit == 3] = IGNORE                     # 학습 제외
    label[~valid] = IGNORE                        # 무효 → 제외

    np.save(st + "_label.npy", label.astype(np.uint8))
    np.save(st + "_edit.npy", edit.astype(np.uint8))
    _persist_threshold(date, thresh)
    with _lock:
        _cache.pop((date, cid), None)
    return {"ok": True, "counts": {
        "yes": int((label == 1).sum()), "no": int((label == 0).sum()),
        "ig": int((label == IGNORE).sum())}}


def _persist_threshold(date, thresh):
    """조절한 임계값을 그 촬영일 _meta.json 에 저장 → 다음에 열 때 그대로 (촬영일별)."""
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

            m = re.fullmatch(r"/api/cap/(\d+)/(\w+)/(info|bands|valid|edit)", p)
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
        thresh = 0.10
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
            edit = np.frombuffer(buf[:H_ * W_], np.uint8).reshape(H_, W_)
            return self._json(save_capture(date, cid, edit.copy(), thresh))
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
    print("녹조 라벨링 웹앱  —  5밴드 → 녹조 이진(0/1)")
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
