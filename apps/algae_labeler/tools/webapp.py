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
import collections
import json
import mimetypes
import os
import re
import shutil
import sys
import threading
import time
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
# 격자 검수용 썸네일·의심도 색인 (make_review_index.py 산출물, --review 로 바꿀 수 있다).
REVIEW = os.path.join(PROJ, "data", "03_derived", "review")
BAND_DIRS = ("Blue", "Green", "Red", "Rededge", "Nir")

_cache = {}
_lock = threading.Lock()

# 촬영일별 캡처 목록 캐시 — capture_list 는 캡처마다 _edit.npy 를 mmap 로드해서
# 268캡처에 1.7초가 걸린다(실측). 격자→상세 점프마다 이걸 물면 왕복이 끊긴다.
_caps = {}
_caps_lock = threading.Lock()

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
    with _caps_lock:
        got = _caps.get(date)
    if got is not None:
        return got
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
    with _caps_lock:
        _caps[date] = out
    return out


def _caps_touch(date, cid, n_edit):
    """저장으로 바뀐 캡처 1건만 캐시에서 갱신한다 (목록 전체를 다시 읽지 않는다)."""
    with _caps_lock:
        for r in _caps.get(date, ()):
            if r["cid"] == cid:
                r["done"], r["edited"] = True, int(n_edit)
                break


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
            # 촬영일별 NDCI 임계 (= 위쪽 경계).
            # ★ NDCI_MIN 하한을 반드시 먹인다. 안 먹이면 화면과 저장이 다른 것을 그린다 —
            #   보정임계가 하한 포화(-0.5996)인 7개 촬영일(1,491프레임, 28.7%)에서
            #   셰이더가 `ndci > -0.5996` 으로 칠해 호수 전체가 초록이 된다.
            #   실측: 20231009 화면 68.3% vs 저장 0.52% (화소 일치 32.2%).
            #   저장 경로(algae_rule.compute_label)만 max(thresh,0) 을 걸고 있었다.
            "threshold": max(br.get("threshold", 0.10), algae_rule.NDCI_MIN),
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

    판정 기준 (문서/기획/03_라벨링/현행_라벨링도구/라벨링_임계기준.md)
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
    _caps_touch(date, cid, int((edit > 0).sum()))
    return {"ok": True, "counts": {
        "yes": int((label == 1).sum()), "no": int((label == 0).sum()),
        "ig": int((label == IGNORE).sum())},
        # 라벨이 바뀌면 격자 썸네일도 그 자리에서 다시 만든다. 안 하면 격자가
        # 고치기 전 그림을 계속 보여준다(생산자만 고치고 소비자를 안 고친 경우).
        "review": review_refresh(date, cid)}


def _persist_threshold(date, thresh):
    """조절한 임계값을 그 촬영일 _meta.json 에 저장 → 다음에 열 때 그대로 (촬영일별)."""
    mp = os.path.join(ROOT, date, "_meta.json")
    try:
        meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        meta.setdefault("brush", {})["threshold"] = round(float(thresh), 4)
        json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass


# ────────────────────── 격자 검수 (5,200장 전수 육안) ──────────────────────
# 색인·썸네일을 만드는 쪽 = tools/make_review_index.py (전량 94초 · 썸네일 32MB).
# 여기는 그 산출물을 읽어서 격자 화면에 먹이고, 사람 판정을 받아 적는 소비자다.
#
#   review_index.json   5,200 프레임 × 지표 72열 (3.3MB)  → 격자가 쓰는 9열만 남겨 보낸다
#   thumbs/…/<cid>.<서명>.webp                            → 파일명에 라벨 서명이 박혀 있다
#   review_state.json   사람 판정 {촬영일/cid: 1정상 2문제}   ← 이 서버가 쓴다
#   _patch.json         저장 후 다시 만든 프레임의 새 서명   ← 이 서버가 쓴다
#
# _patch.json 이 필요한 이유: 라벨을 고치면 썸네일 파일명(서명)이 바뀌는데
# review_index.json 은 그대로다. 패치를 겹쳐 주지 않으면 새로고침한 브라우저가
# 지워진 옛 파일을 불러 404 를 본다.
_rev = {"key": None, "data": None, "npx": 880 * 1200}
_rev_lock = threading.Lock()

REV_IDX = "review_index.json"
REV_STATE = "review_state.json"
REV_PATCH = "_patch.json"


def _rev_json(name, dv=None, strict=False):
    """검수 관련 json 읽기.

    strict=True 면 **파싱 실패를 삼키지 않고 올린다.** 판정 파일에는 반드시 이걸 쓴다 —
    한 번 못 읽고 {} 로 넘어가면 다음 저장이 새 배치만 남겨 **여태 한 검수가 통째로 사라진다.**
    "파일이 없다"(정상, 첫 실행)와 "파일이 깨졌다"(사고)는 다른 사건이다.
    """
    p = os.path.join(REVIEW, name)
    if not os.path.exists(p):
        return {} if dv is None else dv
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        if strict:
            raise
        return {} if dv is None else dv


def _rev_write(name, obj, backup=False):
    """원자적 저장 — 판정이 반쪽만 적힌 파일로 남지 않게.

    tmp 이름에 pid·스레드를 박는다. 고정 이름이면 창을 두 개 띄웠을 때
    서로의 tmp 를 덮어써 Windows 에서 PermissionError(WinError 32) 로 **전부 실패**한다
    (실측: 6스레드 x 30건 = 180회 전부 저장 실패).
    """
    os.makedirs(REVIEW, exist_ok=True)
    p = os.path.join(REVIEW, name)
    if backup and os.path.exists(p):
        try:
            shutil.copyfile(p, p + ".bak")      # 덮어쓰기 직전 마지막 성공본을 남긴다
        except OSError:
            pass
    tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, allow_nan=False)
    os.replace(tmp, p)


def _slim(r, npx):
    """격자 한 칸이 쓰는 것만. 5,200행이라 키를 짧게 둔다 (3.3MB → 0.8MB).

        d 촬영일 · c cid · t 썸네일 파일명 · n 녹조화소 · g 제외화소 · pa 녹조비율 · pi 제외비율
        ax 주축코드(C1~C7, 왜 의심되는지) · dp 오염px · o 의심도 순서(1이 가장 의심)

    n·g 는 화소 수를 정수로 보낸다 — 브라우저에서 비율×면적으로 되계산하면 반올림 때문에
    몇 px 씩 어긋난다 (실측: pi 를 5자리로 줄이면 751,788, 실제는 751,786).
    썸네일 URL = /api/review/thumb/<d>/<t>  (파일명에 라벨 서명이 박혀 있다)
    """
    ax = r.get("주축") or ""
    pi = float(r.get("p_ignore") or 0.0)
    return {"d": r["date"], "c": r["cid"], "t": r.get("thumb", "").rsplit("/", 1)[-1],
            "n": int(r.get("n_algae") or 0), "g": int(round(pi * npx)),
            "pa": round(float(r.get("p_algae") or 0.0), 6), "pi": round(pi, 5),
            "ax": ax.split("_")[0], "dp": int(r.get("오염px") or 0),
            "o": int(r.get("검수순서") or 0)}


def _is_stale(s):
    """썸네일이 지금 디스크의 라벨보다 옛것인가.

    이 앱 안에서 저장하면 save_capture → review_refresh 가 곧바로 다시 만든다.
    하지만 밖에서 라벨을 쓰는 경로가 있다 — restore_labels.py(shutil.copy2),
    import_label_zips.py, 그리고 옛 코드로 띄워 둔 다른 창. 그쪽으로 라벨이 바뀌면
    격자는 **아무 표시 없이 고치기 전 그림**을 계속 보여준다(조용한 거짓 정상).
    썸네일 파일명에 라벨의 크기·mtime 이 박혀 있으므로 그것과 대조해 잡아낸다.
    비교는 '더 최신인가(>)' 가 아니라 '같은가(==)' 여야 한다 — copy2·zip 복원은
    mtime 을 과거로 되돌리기 때문이다.
    5,200장 os.stat = 0.5초, 색인 캐시가 살아 있는 동안 한 번만 돈다.
    """
    try:
        st = os.stat(os.path.join(ROOT, s["d"], f"IMG_{s['c']}_label.npy"))
    except OSError:
        return False                      # 라벨 자체가 없으면 여기서 판단하지 않는다
    return not s["t"].endswith(f"-{st.st_size}-{st.st_mtime_ns}.webp")


def review_index():
    """색인(slim) — 원본 json 이나 패치의 mtime 이 바뀌면 다시 만든다."""
    ip, pp = os.path.join(REVIEW, REV_IDX), os.path.join(REVIEW, REV_PATCH)
    key = (os.path.getmtime(ip) if os.path.exists(ip) else 0,
           os.path.getmtime(pp) if os.path.exists(pp) else 0)
    with _rev_lock:
        if _rev["key"] == key and _rev["data"] is not None:
            return _rev["data"]
    raw = _rev_json(REV_IDX)
    frames = raw.get("프레임") or []
    if not frames:
        data = {"있음": False, "프레임": [], "촬영일": [], "축": {},
                "안내": f"검수 색인이 없다. 먼저 만들 것:\n"
                        f"  uv run python apps/algae_labeler/tools/make_review_index.py --workers 12\n"
                        f"  (전량 약 95초 · 썸네일 32MB → {REVIEW})"}
    else:
        patch = _rev_json(REV_PATCH)
        hw = raw.get("프레임크기") or [880, 1200]
        npx = int(hw[0]) * int(hw[1])
        thumbs = os.path.join(REVIEW, "thumbs")
        rows, dead = [], []
        for r in frames:
            s = _slim(r, npx)
            k = s["d"] + "/" + s["c"]
            q = patch.get(k)
            if q:                      # 저장으로 라벨이 바뀐 프레임 = 새 썸네일·새 수치
                # ★ 패치가 가리키는 썸네일이 실제로 있는지 본다.
                #   색인을 다시 만들면 옛 서명 파일이 지워지는데 패치는 그대로 남아,
                #   격자가 없는 파일을 불러 404(깨진 그림)를 낸다 — 게다가 수치도 옛값이다.
                #   패치가 죽었으면 색인 값을 쓴다(색인이 방금 다시 만들어진 쪽이므로 최신이다).
                t = q.get("t")
                if t and os.path.exists(os.path.join(thumbs, s["d"], t)):
                    s.update(q)
                else:
                    dead.append(k)
            rows.append(s)
        if dead:                       # 죽은 패치는 지운다 (다음 요청부터 검사 비용 0)
            with _rev_lock:
                cur = _rev_json(REV_PATCH)
                for k in dead:
                    cur.pop(k, None)
                _rev_write(REV_PATCH, cur)
            print(f"  [검수] 죽은 패치 {len(dead)}건 정리 (썸네일이 없어진 항목)")
        _rev["npx"] = npx
        data = {"있음": True, "생성시각": raw.get("생성시각"), "프레임화소": npx,
                "옛썸네일": 0,
                "축": raw.get("축", {}), "촬영일": raw.get("촬영일", []),
                "썸네일": raw.get("썸네일", {}), "프레임": rows}
    with _rev_lock:
        _rev["key"], _rev["data"] = key, data
    return data


def review_index_live():
    """색인 + **매 요청마다** 다시 도는 옛그림 검사.

    검사를 색인 캐시 안에 넣었더니 잡히지 않았다(실측): 캐시 열쇠가 review_index.json·
    _patch.json 의 mtime 이라, 밖에서 라벨만 바뀐 경우 캐시가 그대로 살아 '옛썸네일 0' 을
    답했다 — 막으려던 조용한 거짓 정상을 그대로 재현한 셈이다. 그래서 스캔은 캐시 밖에서 돈다
    (5,200 os.stat = 0.05~0.5초, 화면 열 때 한 번).
    """
    data = review_index()
    if not data.get("있음"):
        return data
    stale = 0
    for s in data["프레임"]:
        old = _is_stale(s)
        if old:
            s["old"] = 1
            stale += 1
        else:
            s.pop("old", None)
    data["옛썸네일"] = stale
    return data


def review_refresh(date, cid):
    """저장 직후 그 프레임의 썸네일·지표만 다시 만들고 패치에 적는다.

    순위(검수순서)는 다시 매기지 않는다 — 검수 도중에 순서가 흔들리면 어디까지
    봤는지 알 수 없게 된다. 순위를 갱신하려면 make_review_index.py 를 다시 돌린다.
    """
    if not os.path.exists(os.path.join(REVIEW, REV_IDX)):
        return None
    try:
        sys.path.insert(0, HERE)
        import make_review_index as mri     # 지연 임포트 — cv2 없이도 라벨링은 된다
    except Exception:
        return None
    try:
        mri.SRC, mri.OUT = ROOT, REVIEW
        r = mri.work((date, cid, mri.date_threshold(date),
                      mri.TW, mri.TH, "grid", mri.QUALITY, True))
        if not r.get("ok"):
            return None
        row, npx = r["row"], _rev["npx"]
        pi = float(row.get("p_ignore") or 0.0)
        q = {"t": row["thumb"].rsplit("/", 1)[-1], "n": int(row.get("n_algae") or 0),
             "g": int(round(pi * npx)),
             "pa": round(float(row.get("p_algae") or 0.0), 6), "pi": round(pi, 5)}
        with _rev_lock:
            patch = _rev_json(REV_PATCH)
            patch[f"{date}/{cid}"] = q
            _rev_write(REV_PATCH, patch)
            _rev["key"] = None            # 다음 조회 때 다시 만든다
        return q
    except Exception:
        import traceback
        traceback.print_exc()
        return None


def review_state(strict=False):
    st = _rev_json(REV_STATE, strict=strict)
    return st if isinstance(st.get("판정"), dict) else {"판정": {}}


def review_state_merge(items):
    """판정 병합 저장. 값 1=정상 · 2=문제 · 3=고침완료 · 0(또는 없음)=판정 지움.

    **반드시 잠금 안에서 읽고-고치고-쓴다.** 잠금 없이 하면 창을 두 개 띄웠을 때
    서로의 판정을 덮어쓴다 (실측: 8스레드 x 40건 = 320건 중 **40건만 저장, 280건 유실**).

    `3=고침완료` 는 문제로 찍고 상세에서 고친 뒤 누르는 값이다. 이게 없으면
    '문제만' 필터에 고친 것과 안 고친 것이 섞여 어디까지 했는지 알 수 없다.
    """
    with _rev_lock:
        try:
            st = review_state(strict=True)
        except Exception as ex:
            # 여태 한 검수를 조용히 지우느니 저장을 거부한다.
            return {"ok": False, "error":
                    f"판정 파일을 읽을 수 없다 ({ex}). 덮어쓰지 않고 멈춘다. "
                    f"{os.path.join(REVIEW, REV_STATE)}(.bak) 을 확인할 것."}
        j = st["판정"]
        for k, v in (items or {}).items():
            if not re.fullmatch(r"\d+/\w+", str(k)):
                continue
            v = int(v)
            if v in (1, 2, 3):
                j[k] = v
            else:
                j.pop(k, None)
        st["판정"] = j
        st["갱신"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _rev_write(REV_STATE, st, backup=True)
    c = collections.Counter(j.values())
    return {"ok": True, "정상": c[1], "문제": c[2], "고침": c[3], "검수": len(j)}


def review_thumb(date, name):
    """썸네일 파일 그대로. 파일명에 라벨 서명이 있어 영구 캐시가 안전하다."""
    base = os.path.abspath(os.path.join(REVIEW, "thumbs"))
    p = os.path.abspath(os.path.join(base, date, name))
    if not p.startswith(base + os.sep) or not os.path.exists(p):
        return None
    with open(p, "rb") as f:
        return f.read()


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

            # ── 격자 검수 ──
            if p == "/api/review/index":
                return self._json(review_index_live())
            if p == "/api/review/state":
                return self._json(review_state())
            mt = re.fullmatch(r"/api/review/thumb/(\d+)/([\w.\-]+\.webp)", p)
            if mt:
                body = review_thumb(*mt.groups())
                if body is None:
                    return self._send(404, b"no thumb", "text/plain")
                return self._send(200, body, "image/webp", cache=True)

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

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        buf = b""
        while len(buf) < n:
            chunk = self.rfile.read(min(1 << 20, n - len(buf)))
            if not chunk:
                break
            buf += chunk
        return buf

    def do_POST(self):
        path = self.path.split("?")[0]
        mp = re.fullmatch(r"/api/preprocess/(\d+)", path)
        if mp:
            return self._json(start_job(mp.group(1)))

        if path == "/api/review/state":
            try:
                items = json.loads(self._body().decode("utf-8") or "{}")
            except Exception as ex:
                return self._send(400, str(ex).encode(), "text/plain")
            return self._json(review_state_merge(items.get("판정") or {}))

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
        buf = self._body()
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
    global ROOT, RAW, REVIEW
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT, help="전처리 결과가 쌓이는 곳 (기본 data/02_interim)")
    ap.add_argument("--raw", default=RAW, help="원본 촬영일 폴더들이 있는 경로 (기본 data/01_raw)")
    ap.add_argument("--review", default=REVIEW,
                    help="격자 검수 색인·썸네일 (기본 data/03_derived/review)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    ROOT, RAW, REVIEW = a.root, a.raw, a.review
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
    ri = review_index_live()
    if ri.get("있음"):
        n1 = sum(1 for v in review_state()["판정"].values() if v == 1)
        nj = len(review_state()["판정"])
        print(f"  [격자 검수]  프레임 {len(ri['프레임']):,}장  ·  검수 {nj:,} (정상 {n1:,} · 문제 {nj-n1:,})")
        if ri.get("옛썸네일"):
            print(f"  !! 썸네일 {ri['옛썸네일']:,}장이 지금 저장된 라벨보다 옛것이다 "
                  f"(이 앱 밖에서 라벨이 바뀜). 다시 만들 것:")
            print(f"     uv run python apps/algae_labeler/tools/make_review_index.py --workers 12")
    else:
        print("  [격자 검수]  색인 없음 — make_review_index.py 를 먼저 돌릴 것")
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
