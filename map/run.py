# -*- coding: utf-8 -*-
"""녹조 심각구역 지도 — 폴더를 연결해두면 새 촬영일을 알아서 처리하고 화면에 띄운다.

    실행_녹조지도.bat  더블클릭          (또는)
    uv run python map/run.py --watch "D:\\드론촬영"

화면
    [20260811 ⏳63%] [20260809 ✅] [20260801 ⚠]      ← 날짜 탭 (상태·진행률)
    ┌ 지도 (V-World 2D + 등급 폴리곤) ┬ 선택 구역 ┐
    │  구역 클릭 → 확대              │ 면적·등급 │
    │                                │ 드론 RGB  │
    └────────────────────────────────┴───────────┘

왜 "탭 누르면 생성" 이 아니라 "감지 즉시 백그라운드" 인가
--------------------------------------------------------
촬영일 1개가 자세(SfM) 4.6분 + 판정·합성 3분 = **약 8분**이다(실측).
화면에서 기다리게 할 수 없다. 폴더에 사진이 들어오면 바로 처리를 시작하고,
탭에는 진행률을 보여준다. 사용자는 나중에 와서 완료된 탭을 누르면 된다.
(현행 K-water 워크플로가 촬영→산출 3~16일인 것과 비교하면 여전히 압도적이다)

폴더 완성 판정
    5밴드 파일 수가 서로 같고 · N초 동안 폴더가 변하지 않으면 완성으로 본다.
    복사 중인 폴더를 처리하면 프레임이 빠진 채 자세가 풀린다.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

if hasattr(sys.stdout, "reconfigure"):       # 콘솔이 cp949 여도 한글·기호를 못 찍어 죽지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
# map/run.py → 한 단계 위가 저장소 루트. 패키지(algae_ortho·models)는 map/ 아래에 있다.
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import numpy as np                                              # noqa: E402

PORT = int(os.environ.get("ALGAE_MAP_PORT", "8010"))
WEB = os.path.join(HERE, "web")
ALGAE = os.path.join(ROOT, "data", "03_derived", "algae")
CATALOG = os.path.join(ALGAE, "catalog.json")
WATCHLIST = os.path.join(ALGAE, "watch.json")
SETTLE_SEC = 60                    # 폴더가 이만큼 안 변하면 복사가 끝난 것으로 본다
BAND_SUFFIX = (1, 2, 3, 4, 5)

_lock = threading.Lock()
_state: dict = {}                  # 촬영일 → {status, progress, msg, ...}
_queue: list = []
_watch: list = []                  # 감시 폴더 여러 개 — 화면에서 추가·삭제한다


# ══════════════════════════════════════════════════════════════════════
# 카탈로그
# ══════════════════════════════════════════════════════════════════════
def load_catalog():
    global _state
    if os.path.exists(CATALOG):
        try:
            _state = json.load(open(CATALOG, encoding="utf-8"))
        except Exception:
            _state = {}
    # 이미 산출된 촬영일을 흡수한다.
    # ★ 이미 done 이어도 **meta.json 을 항상 다시 읽는다** — 디스크 쪽이 진실이다.
    #   catalog 의 사본만 믿었더니 명령줄로 다시 산출한 결과(레이어 4장·raw 반사율)가
    #   화면에 반영되지 않고 예전 요약이 계속 떴다.
    if os.path.isdir(ALGAE):
        for d in sorted(os.listdir(ALGAE)):
            mp = os.path.join(ALGAE, d, "meta.json")
            if not os.path.isfile(mp):
                continue
            try:
                m = json.load(open(mp, encoding="utf-8"))
            except Exception:
                continue
            prev = _state.get(d, {})
            # ⚠ 진행 중인 것을 덮지 않는다 — meta.json 은 **지난번** 산출물이다.
            #   덮으면 재시작 때 큐에 있던 작업이 통째로 "완료"로 둔갑해 사라진다
            #   (실측 2026-08-11: 재산출 21건이 그렇게 날아갔다).
            if prev.get("status") in ("queued", "running"):
                prev["meta"] = m
                continue
            _state[d] = dict({"src": prev["src"]} if "src" in prev else {},
                             status="done", progress=100,
                             msg=f"완료 · {round(m.get('sec', 0) / 60, 1)}분", meta=m)
    save_catalog()


def save_catalog():
    os.makedirs(ALGAE, exist_ok=True)
    tmp = CATALOG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_state, f, ensure_ascii=False)
    os.replace(tmp, CATALOG)


def set_state(date, **kw):
    with _lock:
        _state.setdefault(date, {})
        _state[date].update(kw)
        save_catalog()


# ── 감시 폴더 목록 ────────────────────────────────────────────────────
def load_watch(initial=None):
    """감시 폴더는 실행 인자가 아니라 **화면에서 추가**하는 것이 기본이다.

    현장에서는 촬영마다 저장 위치가 다르다. bat 을 고쳐 쓰게 하면 안 된다.
    """
    global _watch
    if os.path.exists(WATCHLIST):
        try:
            _watch = [p for p in json.load(open(WATCHLIST, encoding="utf-8"))
                      if isinstance(p, str)]
        except Exception:
            _watch = []
    if initial and os.path.isdir(initial) and initial not in _watch:
        _watch.append(initial)
    save_watch()


def save_watch():
    os.makedirs(ALGAE, exist_ok=True)
    tmp = WATCHLIST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_watch, f, ensure_ascii=False)
    os.replace(tmp, WATCHLIST)


def pick_folder():
    """OS 폴더 선택 창. 별도 프로세스로 띄운다 — Tk 를 서버 스레드에서 돌리면 죽는다."""
    import subprocess
    code = ("import tkinter as tk;from tkinter import filedialog;"
            "r=tk.Tk();r.withdraw();r.attributes('-topmost',True);"
            "print(filedialog.askdirectory(title='드론 사진이 든 상위 폴더를 고르세요'))")
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=180)
        return (r.stdout or "").strip().splitlines()[-1].strip() if r.stdout.strip() else ""
    except Exception:
        return ""


# ══════════════════════════════════════════════════════════════════════
# 폴더 감시
# ══════════════════════════════════════════════════════════════════════
def scan_date_dir(d):
    """(밴드별 파일 수, 마지막 수정시각). 5밴드가 다 있고 수가 같아야 완성."""
    counts, mtime = {}, 0.0
    for sub in os.listdir(d):
        p = os.path.join(d, sub)
        if not os.path.isdir(p):
            continue
        for f in os.listdir(p):
            m = re.fullmatch(r"IMG_\d+_([1-9])\.tif", f, re.I)
            if m:
                counts[int(m.group(1))] = counts.get(int(m.group(1)), 0) + 1
                try:
                    mtime = max(mtime, os.path.getmtime(os.path.join(p, f)))
                except OSError:
                    pass
    return counts, mtime


def is_complete(counts, mtime):
    if not all(counts.get(b, 0) > 0 for b in BAND_SUFFIX):
        return False, "밴드 결손"
    n = {counts[b] for b in BAND_SUFFIX}
    if len(n) != 1:
        return False, f"밴드별 장수 불일치 {sorted(counts.items())}"
    if time.time() - mtime < SETTLE_SEC:
        return False, f"복사 중 (마지막 변경 {int(time.time()-mtime)}초 전)"
    return True, f"캡처 {n.pop()}장"


def resume_pending():
    """재시작 때 붕 뜬 작업을 되살린다.

    ⚠ 이게 없으면 **재시작 한 번에 그 촬영일은 영원히 안 돈다** (실측 2026-08-11)
        상태(`queued`·`running`)는 catalog.json 에 남는데 큐는 메모리에만 있다.
        서버가 죽으면 큐는 사라지고, `scan_once` 는 그 상태를 "이미 처리 중"으로 보고
        건너뛴다. 실제로 10개 촬영일이 그렇게 멈춰 있었다.
    ★ 감시 폴더 목록과 무관하게 **각 촬영일이 기억하는 `src` 로** 되살린다 —
      폴더를 목록에서 뺐어도 이미 큐에 있던 일은 마저 끝내는 게 맞다.
    """
    n = 0
    for date, v in sorted(_state.items()):
        if v.get("status") not in ("queued", "running"):
            continue
        src = v.get("src")
        if src and os.path.isdir(src):
            set_state(date, status="queued", progress=0,
                      msg=f"재시작 후 이어서 처리 · {v.get('msg', '')}".strip(" ·"))
            with _lock:
                _queue.append(date)
            n += 1
        else:
            set_state(date, status="waiting", progress=0,
                      msg="원본 폴더를 찾지 못해 대기 — 감시 폴더를 다시 추가하세요")
    if n:
        print(f"[복구] 재시작 전에 걸려 있던 {n}건을 큐에 되돌렸습니다", flush=True)
    return n


def scan_once():
    """감시 폴더 전부를 한 번 훑는다. 화면의 '지금 확인' 도 이걸 부른다."""
    for watch_dir in list(_watch):
        if not (watch_dir and os.path.isdir(watch_dir)):
            continue
        for name in sorted(os.listdir(watch_dir)):
            p = os.path.join(watch_dir, name)
            if not (os.path.isdir(p) and re.fullmatch(r"20\d{6}", name)):
                continue
            st = _state.get(name, {}).get("status")
            if st in ("done", "running", "queued", "failed"):
                # 이미 상태가 있어도 **원본 폴더 연결은 항상 최신으로 고쳐둔다.**
                # 폴더를 새로 붙였는데 화면에 아무 변화가 없으면 "인식이 안 된다"로 보인다.
                if _state[name].get("src") != p:
                    set_state(name, src=p)
                continue
            counts, mtime = scan_date_dir(p)
            ok, why = is_complete(counts, mtime)
            if ok:
                set_state(name, status="queued", progress=0, msg=why, src=p)
                with _lock:
                    _queue.append(name)
                print(f"[감시] {name} 큐 등록 — {why}", flush=True)
            else:
                set_state(name, status="waiting", progress=0, msg=why, src=p)


def watcher(interval=20):
    while True:
        try:
            scan_once()
        except Exception:
            traceback.print_exc()
        time.sleep(interval)


# ══════════════════════════════════════════════════════════════════════
# 처리 워커
# ══════════════════════════════════════════════════════════════════════
def worker():
    while True:
        date = None
        with _lock:
            if _queue:
                date = _queue.pop(0)
        if date is None:
            time.sleep(2)
            continue
        try:
            # ★ 원본 메타가 깨진 촬영일은 **시작하기 전에** 끊는다.
            #   20230814·20230816 은 DLS `DL03-1651126-SC` 로 찍혀 방사보정 계수 a1 = 0,
            #   BandSensitivity 1.79e9, 조도 0 이다 — 반사율이 원리적으로 안 나온다.
            #   그냥 두면 자세(SfM) 5분을 태우고 **틀린 분포도**를 만들어 낸다.
            from algae_ortho.reflect import Reflectance
            R = Reflectance(date)
            if R.mode == "unusable":
                set_state(date, status="failed", progress=0,
                          msg=f"원본 메타 손상으로 산출 불가 — {R.note}")
                print(f"[차단] {date} · {R.note}", flush=True)
                continue

            set_state(date, status="running", progress=5, msg="자세(SfM) 푸는 중 …")
            from algae_ortho.pipeline import run_date

            # 진행률은 단계 비중으로 근사한다 (자세가 대부분)
            def prog(p, m):
                set_state(date, status="running", progress=p, msg=m)

            t0 = time.time()
            prog(10, "자세(SfM) — 촬영일당 약 5분")
            info = run_date(date, engine=os.environ.get("ALGAE_ENGINE", "compare"),
                            verbose=True)
            info["elapsed_min"] = round((time.time() - t0) / 60, 1)
            set_state(date, status="done", progress=100,
                      msg=f"완료 · {info['elapsed_min']}분", meta=info)
            print(f"[처리] {date} 완료 {info['elapsed_min']}분", flush=True)
        except Exception as e:
            traceback.print_exc()
            set_state(date, status="failed", progress=0, msg=str(e)[:300])


# ══════════════════════════════════════════════════════════════════════
# 타일·이미지 서빙
# ══════════════════════════════════════════════════════════════════════
def png_bytes(arr_rgb, alpha=None):
    from PIL import Image
    a = np.clip(arr_rgb, 0, 1)
    img = (a * 255).astype(np.uint8)
    if alpha is not None:
        img = np.dstack([img, (np.clip(alpha, 0, 1) * 255).astype(np.uint8)])
        im = Image.fromarray(img, "RGBA")
    else:
        im = Image.fromarray(img, "RGB")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def stretch(a, m):
    v = a[m]
    if v.size < 50:
        return np.zeros_like(a)
    lo, hi = np.percentile(v, [2, 98])
    return np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1)


# ══════════════════════════════════════════════════════════════════════
# 판정 레이어 — 켜고 끄고 겹쳐 본다
# ══════════════════════════════════════════════════════════════════════
# 색 눈금은 **낮은 값이 투명**하다. 그래야 여러 판정을 쌓아도 서로를 가리지 않는다.
RAMPS = {
    # 심각도(NDCI · U-Net 확률) — 청록에서 빨강으로
    "algae": [(0.00, (34, 197, 94)), (0.45, (250, 204, 21)),
              (0.75, (249, 115, 22)), (1.00, (220, 38, 38))],
    # 농도(Chl-a µg/L) — 파랑에서 빨강으로
    "chla": [(0.00, (37, 99, 235)), (0.30, (13, 148, 136)), (0.55, (163, 230, 53)),
             (0.80, (245, 158, 11)), (1.00, (190, 18, 60))],
}
def layer_meta(name):
    """색 눈금·단위는 **판정 레지스트리**가 정한다 — 여기 목록을 따로 두지 않는다.

    코드에 표를 박아 두면 새 판정을 넣었을 때 화면이 그 판정을 모르거나
    엉뚱한 눈금으로 칠한다(§ 소비자까지 배선).
    """
    from algae_ortho.registry import discover
    for e in discover():
        if e.id == name:
            return {"label": e.label, "unit": e.unit, "ramp": e.ramp, "range": e.range}
    # 예전에 산출된 촬영일이 갖고 있는 구 레이어 — 읽을 수는 있게 둔다
    old = {"chlab": ("Chl-a 기존식", "µg/L", "chla", None),
           "chla": ("Chl-a 우리식", "µg/L", "chla", None),
           "model": ("U-Net", "", "algae", (0.0, 1.0)),
           "attn": ("Attention U-Net", "", "algae", (0.0, 1.0))}
    if name in old:
        lb, un, rp, rg = old[name]
        return {"label": lb, "unit": un, "ramp": rp, "range": rg}
    return {"label": name, "unit": "", "ramp": "algae", "range": None}


def ramp_rgb(t, name):
    """0~1 → RGB (0~1). 구간 선형 보간."""
    stops = RAMPS.get(name, RAMPS["algae"])
    xs = np.array([s[0] for s in stops], np.float32)
    cs = np.array([s[1] for s in stops], np.float32) / 255.0
    t = np.clip(t, 0, 1)
    return np.dstack([np.interp(t, xs, cs[:, i]) for i in range(3)])


def read_layer(date, name, maxdim=2000, shore_m=0.0):
    """score.tif 에서 판정 한 장을 읽는다 — (값, 유효, 물, 경계4326).

    shore_m > 0 이면 물가에서 그만큼을 물마스크에서 깎는다(침식).

    ⚠ 왜 물가를 뺄 수 있게 두는가 (2026-08-11 실측)
        20230914 에서 전체 물의 **3.0%** 만 물가 2화소 이내인데, 상위 10% 판정의
        **16.7%** 가 그 안에 있었다 — 물가 편중이 5.5배다.
        물가 화소는 물과 육지가 섞여(mixed pixel) 육지 식생의 RedEdge 가 들어오므로
        NDCI 가 치솟는다. 즉 상당 부분이 녹조가 아니라 **경계 인공물**일 수 있다.
        다만 녹조는 실제로도 연안·정체수역에 몰리므로 침식은 진짜 신호도 깎는다.
        그래서 기본값은 0(안 깎음)이고, 얼마나 달라지는지를 화면이 수치로 보여준다.
    """
    import rasterio
    from rasterio.warp import transform_bounds
    p = os.path.join(ALGAE, date, "score.tif")
    with rasterio.open(p) as s:
        idx = {(d or "").lower(): i + 1 for i, d in enumerate(s.descriptions)}
        if name not in idx:
            return None
        f = max(max(s.height, s.width) // maxdim, 1)
        h, w = s.height // f, s.width // f
        val = np.array(s.read(idx[name], out_shape=(h, w)), np.float32)
        wat = np.array(s.read(idx["water"], out_shape=(h, w)), np.float32) > 0.5
        cov = np.array(s.read(idx["alpha"], out_shape=(h, w)), np.float32) > 0
        px_m = abs(s.transform.a) * f
        b = transform_bounds(s.crs, "EPSG:4326", *s.bounds, densify_pts=21)
    if shore_m > 0:
        from scipy import ndimage
        k = max(int(round(shore_m / max(px_m, 1e-6))), 1)
        wat = ndimage.binary_erosion(wat, iterations=k)
    return val, cov, wat, b


def shore_bias(date, name, maxdim=1200, pct=10.0, ring_m=10.0):
    """상위 pct% 판정이 물가에 얼마나 몰렸는지 — 1.0 이면 편중 없음."""
    import rasterio
    from scipy import ndimage
    r = read_layer(date, name, maxdim)
    if r is None:
        return None
    val, cov, wat, _ = r
    with rasterio.open(os.path.join(ALGAE, date, "score.tif")) as s:
        px_m = abs(s.transform.a) * max(max(s.height, s.width) // maxdim, 1)
    m = cov & wat & np.isfinite(val)
    if m.sum() < 500:
        return None
    k = max(int(round(ring_m / max(px_m, 1e-6))), 1)
    ring = wat & ~ndimage.binary_erosion(wat, iterations=k)     # 물가 띠
    base = float(ring[m].mean())
    top = m & (val >= np.percentile(val[m], 100.0 - pct))
    hit = float(ring[top].mean())
    return {"ring_m": ring_m, "pct": pct,
            "water_in_ring": round(base, 4), "top_in_ring": round(hit, 4),
            "ratio": round(hit / base, 2) if base > 0 else None}


def layer_png(date, name, water_only=True, lo_pct=60.0, hi_pct=99.0, shore_m=0.0):
    """판정 한 장을 색으로 칠한 PNG. 낮은 값은 투명해 겹쳐 볼 수 있다.

    ⚠ 색 범위는 **그날 물 화소의 분위수**로 잡는다.
      촬영일 간 반사도 드리프트가 커서(프레임 NDCI p90 이 −0.038~+0.309) 절대값을
      고정 눈금에 걸면 어떤 날은 전부 파랗고 어떤 날은 전부 빨갛게 나온다.
    """
    r = read_layer(date, name, shore_m=shore_m)
    if r is None:
        return None, None, None
    val, cov, wat, b = r
    m = cov & (wat if water_only else True) & np.isfinite(val)
    if m.sum() < 50:
        return None, None, None
    meta = layer_meta(name)
    rng = meta["range"]
    lo, hi = rng if rng else (float(np.percentile(val[m], lo_pct)),
                              float(np.percentile(val[m], hi_pct)))
    if hi - lo < 1e-9:
        hi = lo + 1e-9
    t = np.clip((val - lo) / (hi - lo), 0, 1)
    rgb = ramp_rgb(t, meta["ramp"])
    # 아래쪽 30% 는 서서히 투명해진다 — 낮은 값이 지도를 덮지 않게
    a = np.where(m, np.clip(t / 0.30, 0, 1) * 0.85, 0.0).astype(np.float32)
    stats = {"layer": name, "label": meta["label"], "unit": meta["unit"],
             "lo": round(lo, 4), "hi": round(hi, 4),
             "median": round(float(np.median(val[m])), 4),
             "p95": round(float(np.percentile(val[m], 95)), 4),
             "n": int(m.sum()), "shore_m": shore_m}
    sb = shore_bias(date, name)
    if sb:
        stats["shore_ratio"] = sb["ratio"]      # 물가 편중 배수 (1.0 = 편중 없음)
    return png_bytes(rgb, a), b, stats


def compare_png(date, a_name, b_name, pct=10.0, maxdim=2000, shore_m=0.0):
    """두 판정을 같은 상위 N% 로 잘라 **겹침을 색으로** 보여준다.

    두 판정만 따로 보면 "비슷해 보인다"에서 끝난다. 같은 기준으로 자른 뒤
    누가 어디를 더 잡았는지 칠해야 오탐·누락이 눈에 들어온다.

        둘 다 잡음   흰색      ← 합의
        A 만 잡음    파랑      ← B 가 놓쳤거나 A 의 오탐
        B 만 잡음    빨강      ← A 가 놓쳤거나 B 의 오탐

    같은 상위 N% 로 자르는 이유 — 단위가 다르면(NDCI 무차원 vs Chl-a µg/L)
    절대 임계로는 비교 자체가 성립하지 않는다. 면적을 맞춰 놓고 **위치**를 본다.

    `pct` 는 **상위 몇 %** 인지다 (10 = 상위 10%).
    ⚠ 여기를 뒤집으면 비교가 통째로 무의미해진다 — 상위 90% 를 잡으면 물의 대부분이
      양성이 되어 어떤 두 판정을 넣어도 IoU 가 0.82~0.86 으로 나온다(실측으로 겪음).
    """
    ra = read_layer(date, a_name, maxdim, shore_m=shore_m)
    rb = read_layer(date, b_name, maxdim, shore_m=shore_m)
    if ra is None or rb is None:
        return None, None, None
    va, cov, wat, bnds = ra
    vb = rb[0]
    m = cov & wat & np.isfinite(va) & np.isfinite(vb)
    if m.sum() < 50:
        return None, None, None
    ca = float(np.percentile(va[m], 100.0 - pct))
    cb = float(np.percentile(vb[m], 100.0 - pct))
    A, B = m & (va >= ca), m & (vb >= cb)
    both, ao, bo = A & B, A & ~B, B & ~A
    rgb = np.zeros(va.shape + (3,), np.float32)
    rgb[both] = (1.00, 1.00, 1.00)
    rgb[ao] = (0.22, 0.52, 1.00)
    rgb[bo] = (0.94, 0.27, 0.27)
    alpha = np.where(A | B, 0.9, 0.0).astype(np.float32)
    inter, union = int(both.sum()), int((A | B).sum())
    stats = {"a": a_name, "b": b_name, "pct": pct,
             "cut_a": round(ca, 4), "cut_b": round(cb, 4),
             "both": inter, "a_only": int(ao.sum()), "b_only": int(bo.sum()),
             "iou": round(inter / union, 4) if union else 0.0,
             "n_water": int(m.sum()), "shore_m": shore_m}
    return png_bytes(rgb, alpha), bnds, stats


def map_overlay(date, maxdim=2000):
    """지도에 얹을 배경 RGB (EPSG:4326 bounds 와 함께)."""
    import rasterio
    from rasterio.warp import transform_bounds
    p = os.path.join(ALGAE, date, "map_rgb.tif")
    with rasterio.open(p) as s:
        f = max(max(s.height, s.width) // maxdim, 1)
        h, w = s.height // f, s.width // f
        ch = [s.read(i, out_shape=(h, w)) for i in (1, 2, 3)]
        al = s.read(4, out_shape=(h, w))
        b = transform_bounds(s.crs, "EPSG:4326", *s.bounds, densify_pts=21)
    m = al > 0
    rgb = np.dstack([stretch(c, m) for c in ch])
    return png_bytes(rgb, m.astype(np.float32)), b


def crop_png(date, w, s_, e, n, res=0.25, maxdim=1400):
    """클릭한 구역만 고해상도 RGB — 전체를 미리 만들지 않기 위한 것."""
    import pyproj
    from algae_ortho import crop_rgb, load_pose
    from algae_ortho.frames import Frames
    meta = json.load(open(os.path.join(ALGAE, date, "meta.json"), encoding="utf-8"))
    cam, shots, ref, pm = load_pose(date)
    fwd = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32652", always_xy=True)
    X0, Y0 = fwd.transform(w, s_)
    X1, Y1 = fwd.transform(e, n)
    # UTM → ENU (아핀 역변환)
    from algae_ortho import enu_to_utm_affine
    M, _ = enu_to_utm_affine(ref["latitude"], ref["longitude"])
    A = np.array([[M[0, 0], M[0, 1]], [M[1, 0], M[1, 1]]])
    bvec = np.array([M[0, 2], M[1, 2]])
    Ai = np.linalg.inv(A)
    (e0, n0) = Ai @ (np.array([X0, Y0]) - bvec)
    (e1, n1) = Ai @ (np.array([X1, Y1]) - bvec)
    box = (min(e0, e1), min(n0, n1), max(e0, e1), max(n0, n1))
    span = max(box[2] - box[0], box[3] - box[1])
    res = max(res, span / maxdim)
    mo = crop_rgb(Frames(date), shots, cam, meta["wsurf_m"], box, res)
    if mo is None:
        return None
    m = mo["cov"]
    rgb = np.dstack([stretch(c, m) for c in mo["rgb"]])
    return png_bytes(rgb, m.astype(np.float32))


# ══════════════════════════════════════════════════════════════════════
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _png(self, png, bounds=None, stats=None):
        """PNG + 부가정보 응답.

        ⚠ HTTP 헤더는 **latin-1 만 담는다.** 한글 레이블을 그대로 넣으면
          `send_header` 가 UnicodeEncodeError 를 던지는데, 그 시점엔 상태줄과 앞선
          헤더가 이미 나간 뒤라 예외 처리기가 두 번째 응답을 같은 스트림에 써 버린다.
          브라우저는 그 뒤범벅을 "200 · application/json" 으로 읽고 이미지가 깨진다
          (실측 2026-08-11: "U-Net (1차)" 의 '차' 에서 터졌다. 영문 이름만 멀쩡했다).
          → **본문을 먼저 다 만들고**, 헤더 값은 ASCII 로만 보낸다.
        """
        head = {}
        if bounds is not None:
            head["X-Bounds"] = json.dumps(bounds)
        if stats is not None:
            # ensure_ascii=True → 한글이 \uXXXX 로 이스케이프돼 latin-1 에 안전하다
            head["X-Stats"] = json.dumps(stats, ensure_ascii=True)
        try:
            for k, v in head.items():
                v.encode("latin-1")
        except UnicodeEncodeError as ex:
            return self._send(500, json.dumps(
                {"error": f"헤더 인코딩 실패: {ex}"}, ensure_ascii=False))
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        for k, v in head.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(png)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        return self.wfile.write(png)

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _add_watch(self, p):
        """폴더를 감시 목록에 넣는다. **날짜 폴더를 직접 골라도 받아준다.**

        사용자는 `…/20260811` 을 고르기 쉽다. 그때는 상위 폴더를 대신 등록한다 —
        안 그러면 그 안에서 날짜 폴더를 못 찾아 조용히 아무 일도 안 일어난다.
        """
        if not p or not os.path.isdir(p):
            return {"ok": False, "msg": f"폴더가 없습니다: {p}"}
        p = os.path.abspath(p)
        if re.fullmatch(r"20\d{6}", os.path.basename(p)):
            p = os.path.dirname(p)
        found = sum(1 for n in os.listdir(p)
                    if re.fullmatch(r"20\d{6}", n) and os.path.isdir(os.path.join(p, n)))
        with _lock:
            if p not in _watch:
                _watch.append(p)
                save_watch()
        threading.Thread(target=scan_once, daemon=True).start()
        return {"ok": True, "path": p, "dates": found,
                "msg": (f"날짜 폴더 {found}개를 찾았습니다" if found else
                        "이 폴더 안에 YYYYMMDD 폴더를 만들고 사진을 넣으세요")}

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._send(200, open(os.path.join(WEB, "index.html"),
                                            encoding="utf-8").read(),
                                  "text/html; charset=utf-8")
            if u.path.startswith("/web/"):
                p = os.path.join(WEB, os.path.basename(u.path))
                if not os.path.isfile(p):
                    return self._send(404, "{}")
                ct = ("text/css" if p.endswith(".css") else
                      "application/javascript" if p.endswith(".js") else "text/plain")
                return self._send(200, open(p, encoding="utf-8").read(),
                                  ct + "; charset=utf-8")
            if u.path == "/api/state":
                with _lock:
                    return self._send(200, json.dumps(
                        {"watch": [{"path": p, "exists": os.path.isdir(p)} for p in _watch],
                         "dates": _state, "busy": len(_queue)}, ensure_ascii=False))
            if u.path == "/api/watch/pick":
                p = pick_folder()
                if not p:
                    return self._send(200, json.dumps({"ok": False, "msg": "취소"}))
                return self._send(200, json.dumps(self._add_watch(p), ensure_ascii=False))
            if u.path == "/api/watch/add":
                p = (q.get("path", [""])[0] or "").strip().strip('"')
                return self._send(200, json.dumps(self._add_watch(p), ensure_ascii=False))
            if u.path == "/api/watch/remove":
                p = (q.get("path", [""])[0] or "").strip()
                with _lock:
                    if p in _watch:
                        _watch.remove(p)
                        save_watch()
                return self._send(200, json.dumps({"ok": True}))
            if u.path == "/api/rescan":
                threading.Thread(target=scan_once, daemon=True).start()
                return self._send(200, json.dumps({"ok": True}))
            if u.path == "/api/retry":
                d = q.get("date", [""])[0]
                if _state.get(d, {}).get("status") in ("failed", "done"):
                    set_state(d, status="queued", progress=0, msg="다시 처리 대기")
                    with _lock:
                        _queue.append(d)
                return self._send(200, json.dumps({"ok": True}))
            if u.path == "/api/retry-failed":
                n = 0
                for d, v in sorted(_state.items()):
                    if v.get("status") != "failed":
                        continue
                    set_state(d, status="queued", progress=0, msg="다시 처리 대기")
                    with _lock:
                        _queue.append(d)
                    n += 1
                return self._send(200, json.dumps({"ok": True, "n": n}))
            if u.path == "/api/judges":
                # 등록된 판정 목록 — 화면은 이 목록으로 체크박스를 만든다.
                # 코드에 박아두면 새 판정을 넣어도 화면이 모른다 (registry.py 참조).
                from algae_ortho.registry import discover
                return self._send(200, json.dumps(
                    [e.to_dict() for e in discover()], ensure_ascii=False))
            if u.path == "/api/zones":
                d = q.get("date", [""])[0]
                nm = (q.get("layer", [""])[0] or "").strip()
                # 판정마다 심각구역이 다르다 — 요청한 판정 것을 준다
                cands = ([os.path.join(ALGAE, d, f"zones_{nm}.geojson")] if nm else [])
                cands.append(os.path.join(ALGAE, d, "zones.geojson"))
                for p in cands:
                    if os.path.isfile(p):
                        return self._send(200, open(p, encoding="utf-8").read())
                return self._send(404, "{}")
            if u.path == "/api/overlay":
                d = q.get("date", [""])[0]
                png, b = map_overlay(d)
                return self._png(png, [b[1], b[0], b[3], b[2]])
            if u.path == "/api/layer":
                d = q.get("date", [""])[0]
                nm = q.get("name", [""])[0]
                png, b, st = layer_png(d, nm,
                                       shore_m=float(q.get("shore", ["0"])[0]))
                if png is None:
                    return self._send(404, json.dumps({"error": f"레이어 없음: {nm}"},
                                                      ensure_ascii=False))
                return self._png(png, [b[1], b[0], b[3], b[2]], st)
            if u.path == "/api/compare":
                d = q.get("date", [""])[0]
                png, b, st = compare_png(d, q.get("a", ["ndci"])[0],
                                         q.get("b", ["chlab"])[0],
                                         float(q.get("pct", ["10"])[0]),
                                         shore_m=float(q.get("shore", ["0"])[0]))
                if png is None:
                    return self._send(404, json.dumps({"error": "비교 불가"},
                                                      ensure_ascii=False))
                return self._png(png, [b[1], b[0], b[3], b[2]], st)
            if u.path == "/api/bounds":
                d = q.get("date", [""])[0]
                _, b = map_overlay(d, maxdim=64)
                return self._send(200, json.dumps({"bounds": [[b[1], b[0]], [b[3], b[2]]]}))
            if u.path == "/api/crop":
                d = q.get("date", [""])[0]
                w, s_, e, n = (float(q[k][0]) for k in ("w", "s", "e", "n"))
                png = crop_png(d, w, s_, e, n)
                if png is None:
                    return self._send(404, "{}")
                return self._png(png)
            return self._send(404, "{}")
        except Exception as ex:
            traceback.print_exc()
            return self._send(500, json.dumps({"error": str(ex)}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", default=os.environ.get("ALGAE_WATCH", ""),
                    help="감시 폴더를 미리 하나 등록한다 (보통은 화면에서 추가한다)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()

    load_catalog()
    load_watch(a.watch or None)
    resume_pending()
    threading.Thread(target=watcher, daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()

    url = f"http://127.0.0.1:{a.port}/"
    print("=" * 66)
    print("  녹조 심각구역 지도")
    print(f"  감시 폴더 : {', '.join(_watch) if _watch else '(없음 — 화면에서 추가하세요)'}")
    print(f"  화면      : {url}")
    print(f"  촬영일    : 완료 {sum(1 for v in _state.values() if v.get('status')=='done')} · "
          f"전체 {len(_state)}")
    print("=" * 66, flush=True)
    if not a.no_open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    class S(ThreadingHTTPServer):
        daemon_threads = True
    S(("127.0.0.1", a.port), H).serve_forever()


if __name__ == "__main__":
    main()
