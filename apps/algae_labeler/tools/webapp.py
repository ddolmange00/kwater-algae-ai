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
    label = (7px 평균 NDCI > 임계) ? 1 : 0   # NDCI = (RedEdge−Red)/(RedEdge+Red), NDWI 안 씀
                                             # 평활·조각정리 규칙 = tools/algae_rule.py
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

import algae_rule                       # 자동 판정 규칙 SSOT (셰이더·재라벨링과 공유)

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

from algae_dates import ALGAE     # 촬영일별 녹조 강도 (24일 전수, 실측) — 목록 정렬용

HERE = os.path.dirname(os.path.abspath(__file__))
# 프로젝트 루트 = tools/ → algae_labeler/ → apps/ → <루트>
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

# 전처리 결과가 쌓이는 곳 (--root 로 바꿀 수 있다).
ROOT = os.path.join(PROJ, "data", "02_interim")
# 원본 촬영일 폴더들이 있는 곳 (--raw 로 바꿀 수 있다). 앱에서 전처리를 돌릴 때 쓴다.
RAW = os.environ.get("ALGAE_FRAMES") or os.path.join(PROJ, "data", "01_raw")
BAND_DIRS = ("Blue", "Green", "Red", "Rededge", "Nir")

_cache = {}
_lock = threading.Lock()

# 전처리 작업 상태 {촬영일: {state, stage, done, total, msg, error}}
_jobs = {}
_job_lock = threading.Lock()


# ────────────────────────── 원본 → 전처리 ──────────────────────────
def raw_dates():
    """원본 촬영일 폴더 목록 (5밴드 폴더가 다 있는 것만) + 전처리 진행 상태."""
    out = []
    if not os.path.isdir(RAW):
        return out
    for d in sorted(os.listdir(RAW)):
        p = os.path.join(RAW, d)
        if not os.path.isdir(p) or not all(
                os.path.isdir(os.path.join(p, b)) for b in BAND_DIRS):
            continue
        try:                      # 캡처 수 추정 = Blue 폴더의 tif 개수
            n = sum(1 for f in os.listdir(os.path.join(p, "Blue"))
                    if f.lower().endswith(".tif"))
        except OSError:
            n = 0
        done_dir = os.path.join(ROOT, d)
        pre = 0
        if os.path.isdir(done_dir):
            pre = sum(1 for f in os.listdir(done_dir)
                      if f.startswith("IMG_") and f.endswith("_x.npy"))
        pct, tag = ALGAE.get(d, (0.0, "?"))
        out.append({"date": d, "raw_captures": n, "preprocessed": pre,
                    "algae": pct, "algae_tag": tag, "job": job_status(d)})
    out.sort(key=lambda r: -r["algae"])
    return out


def job_status(date):
    with _job_lock:
        j = _jobs.get(date)
        return dict(j) if j else {"state": "idle"}


def start_job(date):
    """전처리를 백그라운드 스레드로 시작. 이미 돌고 있으면 그대로 둔다."""
    with _job_lock:
        j = _jobs.get(date)
        if j and j.get("state") == "running":
            return dict(j)
        for d, other in _jobs.items():       # 동시에 여러 개 돌리면 디스크·CPU가 엉킨다
            if d != date and other.get("state") == "running":
                return {"state": "busy", "msg": f"{d} 전처리가 진행 중이다. 끝난 뒤 다시 시도."}
        _jobs[date] = {"state": "running", "stage": "start", "done": 0, "total": 0,
                       "msg": "준비 중…", "error": None}

    def prog(stage, done, total, msg):
        with _job_lock:
            j = _jobs.get(date)
            if j is not None:
                j.update(stage=stage, done=int(done), total=int(total), msg=str(msg))

    def run():
        try:
            sys.path.insert(0, HERE)
            # 지연 임포트 — 라벨링만 하는 팀원은 cv2/tifffile/PIL 없이도 앱이 뜬다.
            import preprocess as pp
            pp.build_one(date, RAW, ROOT, 1, 0, progress=prog)
            with _job_lock:
                j = _jobs[date]
                if j.get("stage") == "error":
                    j.update(state="error", error=j.get("msg"))
                else:
                    j.update(state="done", msg=j.get("msg") or "완료")
            with _lock:
                _cache.clear()          # 새 데이터 → 캐시 무효화
        except ImportError as e:
            with _job_lock:
                _jobs[date].update(state="error", error=(
                    f"전처리에 필요한 패키지가 없다 ({e}).  "
                    f"명령창에서:  pip install numpy tifffile opencv-python pillow"))
        except Exception as e:
            import traceback
            traceback.print_exc()
            with _job_lock:
                _jobs[date].update(state="error", error=str(e))

    threading.Thread(target=run, daemon=True).start()
    return job_status(date)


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

    meta = _read_meta(date)
    br = meta.get("brush", {})
    # 화면 전송 스케일은 촬영일별 (기본 4.0/65535).
    # 20230814·20230816 은 DLS 조도가 100배 작게 기록돼 반사율이 40~100배 크다.
    # 기본값 그대로면 Blue·Green 이 100% 포화돼 0 이 되고 Red 만 남아 화면이 검붉어진다(실측).
    scale = float(meta.get("band_scale") or BAND_SCALE)

    rec = {
        "x": np.clip(x / scale, 0, 65535).astype("<u2"),        # (5,H,W) uint16
        # 0/255 로 보낸다. 셰이더 uValid 는 R8(UNORM)이라 바이트 1은 1/255=0.004 로 읽혀
        # `valid < 0.5` 에 걸려 유효 픽셀까지 30%로 어두워졌다(전체 화면이 어둡던 원인).
        # 255 로 보내면 유효=1.0, 무효=0.0 로 정확히 구분된다.
        "valid": (valid.astype(np.uint8) * 255),
        "edit": edit,
        "info": {
            "date": date, "cid": cid, "w": int(W), "h": int(H),
            "bandScale": scale, "stretchLo": st_lo, "stretchHi": st_hi,
            "threshold": br.get("threshold", 0.10),     # 촬영일별 NDCI 임계 (= 위쪽 경계)
            "alpha": br.get("alpha", 0.85),             # 라벨 오버레이 진하기 (0·1·255 3색)
            "saved": os.path.exists(st + "_label.npy"),
            # 슬라이더 값이 '상위 몇 %' 인지 화면에 보여주기 위한 분위수 표 (재현 가능성)
            "ndciQ": meta.get("ndci_q", {}),
            "pHi": br.get("p_hi", 95), "pLo": br.get("p_lo", 85),
        },
    }
    with _lock:
        if len(_cache) > 6:
            _cache.pop(next(iter(_cache)))
        _cache[key] = rec
    return rec


def _read_meta(date):
    """<촬영일>/_meta.json — 판정 기준(분위수 표·임계)이 들어 있다. 없으면 빈 dict."""
    mp = os.path.join(ROOT, date, "_meta.json")
    if not os.path.exists(mp):
        return {}
    try:
        return json.load(open(mp, encoding="utf-8"))
    except Exception:
        return {}


def _quantile_of(meta, value):
    """그 촬영일 물 화소 NDCI 분포에서 value 가 몇 분위인지 (0~100). 없으면 None."""
    qq = meta.get("ndci_q")
    if not qq:
        return None
    items = sorted((int(p), v) for p, v in qq.items())
    for p, v in items:
        if value <= v:
            return float(p)
    return 100.0


def _quantile_at(meta, pct):
    """분위수 pct 에 해당하는 NDCI 값. 없으면 None."""
    qq = meta.get("ndci_q")
    if not qq:
        return None
    p = int(round(min(99, max(1, pct))))
    return float(qq[str(p)])


def save_capture(date, cid, edit, thresh):
    """edit + 이중 임계 → label.npy (uint8 {0,1,255}) + edit.npy.

    판정 기준 (문서/설계/라벨링_임계기준_20260809.md)
    ------------------------------------------------
        상위 (100-p_hi)% 이상  → 녹조 (1)
        하위 p_lo% 이하        → 녹조 아님 (0)
        그 사이                → 학습 제외 (255)

    경계를 정확히 어디에 그을지 모른다는 것을 인정하고, **모르는 구간은 학습시키지 않는다.**
    이러면 임계값 선택에 대한 민감도 자체가 줄어든다.

    슬라이더가 정하는 것은 위쪽 임계(thresh) 하나뿐이고, 아래쪽 임계는
    "같은 분위수에서 (p_hi - p_lo) 만큼 내려간 지점" 으로 자동으로 따라간다.
    → 사람이 슬라이더를 만져도 두 경계의 간격은 규칙으로 고정된다.
    """
    st = os.path.join(ROOT, date, f"IMG_{cid}")
    x = np.load(st + "_x.npy").astype(np.float32)
    valid = np.load(st + "_valid.npy").astype(bool)
    ndci = _ndci(x)

    meta = _read_meta(date)
    br = meta.get("brush", {})
    p_hi, p_lo = br.get("p_hi", 95), br.get("p_lo", 85)

    # 아래 임계 결정
    #  · 슬라이더를 건드리지 않았으면 → 캘리브레이션된 값을 그대로 쓴다 (가장 정확)
    #  · 사람이 움직였으면 → 그 값이 몇 분위인지 되짚고 (p_hi-p_lo) 만큼 내린 지점
    cal = meta.get("threshold_calibrated") or {}
    t_lo = None
    if cal.get("lo_value") is not None and abs(thresh - br.get("threshold", 1e9)) < 1e-9:
        t_lo = float(cal["lo_value"])
    else:
        pct_hi = _quantile_of(meta, thresh)
        if pct_hi is not None:
            t_lo = _quantile_at(meta, pct_hi - (p_hi - p_lo))

    # 라벨 생성은 algae_rule.compute_label 하나로 통일한다 (SSOT).
    # 여기에 따로 구현하면 캘리브레이션 경로와 어긋난다 — 실제로 어긋나서 목표 5% 가
    # 1.6% 로 나온 적이 있다(edit==3 처리 누락).
    label = algae_rule.compute_label(ndci, valid, edit, thresh, t_lo)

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
            if p == "/api/raw":
                return self._json(raw_dates())

            mj = re.fullmatch(r"/api/job/(\d+)", p)
            if mj:
                return self._json(job_status(mj.group(1)))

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
        path = self.path.split("?")[0]
        mp = re.fullmatch(r"/api/preprocess/(\d+)", path)
        if mp:
            return self._json(start_job(mp.group(1)))

        m = re.fullmatch(r"/api/cap/(\d+)/(\w+)/save", path)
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
    global ROOT, RAW
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT, help="전처리 결과가 쌓이는 곳 (기본 data/02_interim)")
    ap.add_argument("--raw", default=RAW, help="원본 촬영일 폴더들이 있는 경로 (기본 data/01_raw)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    ROOT, RAW = a.root, a.raw
    os.makedirs(ROOT, exist_ok=True)

    # 전처리된 데이터가 없어도 서버는 뜬다 — 앱 첫 화면에서 원본을 골라 전처리할 수 있다.
    ds, rw = date_dirs(), raw_dates()
    print("녹조 라벨링 웹앱  —  5밴드 → 녹조 이진(0/1)")
    print("─" * 56)
    for d in ds:
        print(f"  [라벨링 가능] {d['date']}  {d['captures']:3d}캡처  완료 {d['done']:3d}  "
              f"녹조 {d['algae']:4.1f}% {d['algae_tag']}")
    for r in rw:
        if not r["preprocessed"]:
            print(f"  [전처리 필요] {r['date']}  원본 {r['raw_captures']:3d}장  "
                  f"녹조 {r['algae']:4.1f}% {r['algae_tag']}")
    if not ds and not rw:
        print(f"  !! 전처리된 데이터도 원본 폴더도 없다.")
        print(f"     결과 폴더: {os.path.abspath(ROOT)}")
        print(f"     원본 폴더: {os.path.abspath(RAW)}")
    url = f"http://127.0.0.1:{a.port}/"
    print("─" * 56)
    print(f"  {url}   (Ctrl+C 로 종료)")

    # 포트가 이미 쓰이면(앞서 켠 창을 안 닫았을 때) 조용히 죽지 말고 다음 포트로 옮긴다.
    # 실제로 bat 을 두 번 눌렀다가 아무 메시지 없이 종료돼 원인을 찾기 어려웠다.
    #
    # ⚠️ Windows 주의: HTTPServer 는 allow_reuse_address = 1 이 기본이라
    #    **이미 LISTEN 중인 포트에도 바인딩이 '성공'** 한다(리눅스와 동작이 다르다).
    #    그러면 서버가 뜬 것처럼 보이는데 요청은 먼저 뜬 쪽만 받는다 = 조용한 고장.
    #    끄지 않으면 아래 충돌 감지가 통째로 무력화된다.
    class _Server(ThreadingHTTPServer):
        allow_reuse_address = False

    srv = None
    for port in range(a.port, a.port + 20):
        try:
            srv = _Server(("127.0.0.1", port), H)
            break
        except OSError:
            print(f"  (포트 {port} 은 이미 사용 중 — 다음 포트를 시도한다)")
    if srv is None:
        print("!! 쓸 수 있는 포트를 못 찾았다. 앞서 켠 검은 창들을 닫고 다시 실행할 것.")
        return
    if port != a.port:
        url = f"http://127.0.0.1:{port}/"
        print(f"  → {url} 로 열었다")

    if not a.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료")


if __name__ == "__main__":
    main()
