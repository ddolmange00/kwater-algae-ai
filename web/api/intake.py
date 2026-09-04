# -*- coding: utf-8 -*-
"""원본 반입 — 촬영일 폴더를 만들어 탐색기로 열고, 넣은 뒤 제대로 들어갔는지 본다.

    POST /api/raw/prepare  {date}    <원본>/<날짜>/{Blue,Green,Red,Rededge,Nir} 생성 + 탐색기
    GET  /api/raw/check?date=        밴드별 장수 · 5밴드 일치 · 빠진 밴드 · 촬영 고도

## 왜 폴더를 만들어 주나

현장 PC 에서 SD 카드를 옮기는 사람이 밴드 폴더 다섯을 손으로 만들어야 했다. 이름을
하나라도 다르게 적으면(`RedEdge` · `NIR` · `red`) 그 촬영일은 파이프라인에 **아예 안
보인다** — 폴더 이름이 곧 밴드 식별자이기 때문이다(`greenalgae/learn/webapp.py:BAND_DIRS` 가
진실이고, 여기서 그 상수를 그대로 쓴다. 두 벌을 적으면 언젠가 갈린다).

## 파일 업로드는 붙이지 않는다

브라우저 업로드를 넣으면 촬영일 하나(1,200~1,400장 · 수 GB)를 HTTP 로 한 번 더 복사하게
된다. 녹조누리는 **원본이 놓인 그 PC 에서 도는 로컬 앱**이라 탐색기로 끌어다 놓는 쪽이
언제나 빠르고, 중간에 끊길 일도 없다. 그래서 서버가 하는 일은 폴더를 만들어 그 자리를
열어 주는 것까지다.

## 지역(장소)은 여기서 안 만든다

원본 폴더는 **활성 지역의 것**이다(`paths.RAW_ROOT`). 지역을 더하거나 바꾸는 것은
설정 › 지역(`/api/regions` · `/api/region/switch`)이 이미 하는 일이라, 여기에 두 번째
길을 내지 않는다 — 두 곳에서 만들 수 있게 되면 어느 쪽이 진실인지 알 수 없다.
"""
from __future__ import annotations

import os

from greenalgae import paths
from greenalgae.learn.webapp import BAND_DIRS          # ("Blue", "Green", "Red", "Rededge", "Nir")

MIN_ALT_M = 300.0        # 촬영 고도 하한 (GPS 해발) — 아래 `_altitude` 주석 참고
ALT_SAMPLE = 5           # 고도를 볼 Green 프레임 수 — **비행 중간**에서 고른다 (아래 주석)


def _dir_of(date):
    """`<원본>/<날짜>` — 날짜 형식을 못 박고 원본 폴더 **밖으로는 한 발도** 못 나가게.

    `is_date` 가 이미 여덟 자리 숫자만 통과시키지만, 경로를 만드는 자리에서 한 번 더
    확인한다 — 나중에 누가 이 함수를 다른 입력으로 부를 수 있다."""
    if not paths.is_date(str(date or "")):
        return None
    root = os.path.abspath(paths.RAW_ROOT)
    p = os.path.abspath(os.path.join(root, str(date)))
    if os.path.dirname(p) != root:
        return None
    return p


def _tifs(band_dir):
    """그 밴드 폴더의 tif 목록. **폴더가 없으면 None** — 0장과 구별해야 한다
    (「빠진 밴드」와 「빈 밴드」는 사람이 할 일이 다르다)."""
    try:
        return sorted(f for f in os.listdir(band_dir)
                      if f.lower().endswith((".tif", ".tiff")))
    except OSError:
        return None


def _open_explorer(path):
    """→ (열었나, 못 연 사유). 탐색기를 못 열어도 폴더는 이미 만들어져 있으므로
    실패는 오류가 아니라 안내다 — 화면이 경로를 그대로 보여 준다."""
    fn = getattr(os, "startfile", None)          # Windows 전용 — 다른 OS 에는 없다
    if fn is None:
        return False, "이 운영체제에서는 탐색기를 열 수 없습니다 — 아래 경로를 직접 여십시오"
    try:
        fn(path)
        return True, None
    except OSError as e:
        return False, "탐색기를 열지 못했습니다 (%s) — 아래 경로를 직접 여십시오" % e


# ── 폴더 만들기 ─────────────────────────────────────────────────────
def prepare(date):
    """활성 지역의 `<원본>/<날짜>/` 에 밴드 폴더 다섯을 만들고 탐색기로 연다.
    이미 있으면 그대로 쓴다 — 다시 눌러도 사진이 지워지지 않는다."""
    p = _dir_of(date)
    if not p:
        return {"error": "촬영일은 YYYYMMDD 여덟 자리입니다"}
    made = []
    try:
        for b in BAND_DIRS:
            q = os.path.join(p, b)
            if not os.path.isdir(q):
                os.makedirs(q, exist_ok=True)
                made.append(b)
    except OSError as e:
        return {"error": "폴더를 만들 수 없습니다 — %s" % e}
    opened, why = _open_explorer(p)
    return {"ok": True, "date": str(date), "path": p, "bands": list(BAND_DIRS),
            "created": made, "opened": opened, "why": why}


# ── 검사 ────────────────────────────────────────────────────────────
def _altitude(green_dir):
    """Green 앞 몇 장의 GPS 고도.

    ⚠ 이 값은 **해발 고도**다 (`greenalgae/capture.py:read_frame_meta` 의 `alt` = GPSAltitude).
    수면 표고를 뺀 대지 고도가 아니므로 "몇 m 위에서 찍었나" 를 정확히 말하지 못한다 —
    「너무 낮게 걸고 이륙하지 않았나」를 거칠게 잡는 눈금으로만 쓴다.

    고도 읽기는 **실패해도 검사 전체가 살아야 한다** — tifffile 이 없거나 XMP·EXIF 가
    깨진 원본도 밴드 장수는 세어 줘야 한다. 그래서 사유만 남기고 넘어간다.
    """
    fs = _tifs(green_dir)
    if not fs:
        return {"n": 0, "why": "Green 밴드에 사진이 없어 고도를 못 봤습니다"}
    try:
        from greenalgae.capture import read_frame_meta   # v8 은 부르기만 한다 (고치지 않는다)
    except Exception as e:                       # tifffile 미설치 등
        return {"n": 0, "why": "고도를 못 읽었습니다 — %s" % e}
    # ★ 앞쪽을 보면 안 된다 (2026-09-05 실측). 모든 촬영일의 첫 몇 장은 이륙 전
    #   지상 보정판 촬영이라 고도가 18 m 다 — 앞 3장을 보던 예전 규칙은 멀쩡한
    #   촬영일마다 「고도가 낮습니다」를 띄웠다(20231009·20220812 둘 다 18.3 m).
    #   비행 본체는 중간에 있다 (같은 날들의 중앙값 510 m). 그래서 가운데를 본다.
    mid = len(fs) // 2
    half = ALT_SAMPLE // 2
    sample = fs[max(0, mid - half):mid - half + ALT_SAMPLE] or fs[:ALT_SAMPLE]
    vals, why = [], None
    for f in sample:
        try:
            vals.append(float(read_frame_meta(os.path.join(green_dir, f))["alt"]))
        except Exception as e:                   # 태그가 없는 프레임 한 장에 검사가 죽지 않게
            why = why or ("고도를 못 읽었습니다 — %s" % e)
    if not vals:
        return {"n": 0, "why": why or "고도를 못 읽었습니다"}
    # 한 장이 튀어도 촬영일을 오판하지 않게 중앙값으로 본다
    lo = sorted(vals)[len(vals) // 2]
    out = {"n": len(vals), "min_m": round(lo, 1),
           "values": [round(v, 1) for v in vals], "why": why}
    if lo < MIN_ALT_M:
        out["problem"] = ("촬영 고도가 낮습니다 — GPS 해발 %.0f m (기준 %d m) · "
                          "정사영상 해상도와 겹침이 모자랄 수 있습니다" % (lo, int(MIN_ALT_M)))
    return out


def check(date):
    """그 촬영일 폴더 품질 검사. 문제를 **사람이 할 일의 말**로 적는다.

    → {date, path, exists, bands: {Blue: 249, …}, missing: [], frames, alt, ok, problems}
      `bands` 의 값이 `null` 이면 그 밴드 폴더 자체가 없다는 뜻이다 (0장이 아니다).
    """
    p = _dir_of(date)
    if not p:
        return {"error": "촬영일은 YYYYMMDD 여덟 자리입니다"}
    if not os.path.isdir(p):
        return {"date": str(date), "path": p, "exists": False, "ok": False,
                "bands": {b: None for b in BAND_DIRS}, "missing": list(BAND_DIRS),
                "frames": 0, "alt": {"n": 0, "why": "촬영일 폴더 없음"},
                "problems": ["촬영일 폴더가 없습니다 — 「폴더 만들고 열기」를 먼저 누르십시오"]}

    counts, missing, problems = {}, [], []
    for b in BAND_DIRS:
        fs = _tifs(os.path.join(p, b))
        counts[b] = None if fs is None else len(fs)
        if fs is None:
            missing.append(b)
    if missing:
        problems.append("밴드 폴더가 없습니다 — " + " · ".join(missing))

    have = [n for n in counts.values() if n is not None]
    top = max(have) if have else 0               # 가장 많이 든 밴드가 기준 장수다
    if not missing and top == 0:
        problems.append("사진이 한 장도 없습니다 — 밴드 폴더에 tif 를 넣으십시오")
    for b in BAND_DIRS:
        n = counts[b]
        if n is None or top == 0 or n == top:
            continue
        problems.append("%s 밴드 %d장 부족 (%d / %d)" % (b, top - n, n, top))

    alt = _altitude(os.path.join(p, "Green"))
    if alt.get("problem"):
        problems.append(alt["problem"])

    return {"date": str(date), "path": p, "exists": True, "bands": counts,
            "missing": missing, "frames": top, "alt": alt,
            "ok": not problems, "problems": problems}
