# -*- coding: utf-8 -*-
"""경로 · 좌표계 · 손잡이 — 여기서만 정한다.

예전에는 이 파일이 네 벌이었다 (v3 · v4 · v5 · v6). 굽는 쪽과 서비스가 폴더로 갈려
있었기 때문인데, 상수를 두 벌 두면 언젠가 갈린다 — 실제로 뷰어 기본 굽기가 `v3/out` 을
가리키는 동안 서비스는 `v5/out` 을 읽고 있었다. v7 이 한 벌로 합쳤고, greenalgae 도 그대로 한 벌이다.

    data/raw_kwater/<촬영일>/{Blue,Green,Red,Rededge,Nir}/*.tif      원본
              │
              ├─ pose/     → sfm/<날짜>/poses.npz                    ② 자세
              └─ reflect/ + compose/                                 ①③④ 반사율·합성
                        → greenalgae/out/<날짜>/ score.tif · chla.tif · map_rgb.tif · meta.json
                                         ai_prob.tif · ai.tif        ④ detect/infer.py
                                          │
                                          └─ service/ → greenalgae/data/<판정>/index · alerts
                                                        greenalgae/data/<판정>/ops · config
"""
from __future__ import annotations

import os
import sys

from greenalgae.console import use_stdout_utf8  # noqa: F401  — 재수출 (부르는 곳이 여럿이다)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:                      # `python greenalgae/build.py` 처럼 직접 실행할 때
    sys.path.insert(0, ROOT)


# ── 지역 — 어느 수역의 폴더인가 (config/regions.json · greenalgae/regions.py) ──────
# 2026-08-26. 대청호 하나뿐일 때는 아래 경로가 여기 박혀 있었다. 이제 활성 지역 프로필이
# 원본·자세·산출·색인·학습셋·스컴 마스크 폴더를 정하고, 여기는 그 값을 상수로 굳힌다.
# 상수라서 지역을 바꾸면 서버를 다시 띄운다 (web/serve.py 감독 루프 · 종료 코드 3).
from greenalgae import regions as _regions            # noqa: E402  — paths 를 import 하지 않는 모듈

_R = _regions.active()
REGION = _R["id"]                             # 예: daecheong_hoenam
REGION_NAME = _R["name"]                      # 예: 대청호 회남수역
REGION_CENTER = list(_R.get("center") or [36.436, 127.579])
REGION_ZOOM = int(_R.get("zoom") or 14)
REGION_DATASET = list(_R["dataset"])          # 라벨링·학습이 읽을 학습셋 폴더들
REGION_FIXED = _R["fixed"]                    # 스컴 고정마스크 폴더

# ── 입력 ────────────────────────────────────────────────────────────
RAW_ROOT = os.environ.get("ALGAE_RAW", _R["raw"])
SFM_DIR = _R["sfm"]                           # pose/sfm.py 산출 (자세)
LABEL_DIR = os.path.join(ROOT, "data", "labels_reviewed")   # 사람 판단 (edit·valid·label)


# ── 굽기 산출 — **한 곳이다** ────────────────────────────────────────
# 예전에는 굽기가 둘이었다 (greenalgae/out = map-tool 반사율 · greenalgae/out = v1 반사율). map-tool 쪽은
# 2026-08-13 에 물러났다 — 2022 카메라(DA03-2002389-MS) 밴드계수가 compose/maptool/calib/
# bands.json 에 **미확정**이라 무시돼 그 해 색이 깨졌고(Blue 가 벤더 All.tif 참값의 69%),
# 임계값 −0.03 과 1차 학습모델이 그대로 통하는 쪽도 v1 반사율이다. 근거는 docs/REFLECT.md.
#
# 다른 반사율로 구워 보려면 굽기 폴더를 따로 준다:  build.py <날짜> --frames maptool --out greenalgae/out_mt
OUT_DIR = os.environ.get("ALGAE_OUT", _R["out"])
SRC_OUT = OUT_DIR                             # 서비스가 읽는 굽기 (예전 v4 의 SRC_OUT)
SRC = "v1"                                    # 색인에 남기는 굽기 이름 (정보 탭 「굽기」 줄)

CACHE_DIR = os.path.join(HERE, "cache", "warp")   # 밴드정합 워프 (촬영일당 한 번만 푼다)
PROB_CACHE = os.path.join(HERE, "cache", "prob")  # 프레임별 모델 확률 (지워도 된다)


# ── 놓친 스컴 후처리 (scum/) ────────────────────────────────────────
# 가장 짙은 스컴은 NIR 이 크게 튀어 NDWI 가 '육지'로 밀어내고, 순백이라 NDCI 도 0 으로
# 무너진다 — 지수도 AI 도 **체계적으로** 빠뜨린다. 그래서 지수가 아니라 가시광 흰색과
# 위치(물 마스크)로 찾아 판정에 채운다. 근거는 docs/SCUM.md.
FIXED_DIR = os.path.join(HERE, "scum", "fixed")   # 수역별 물 마스크 (위성 초안 → 사람이 다듬는다)

# 고정마스크는 그 지역 것이다 — 활성 지역 프로필의 fixed (기본 fixed/<지역 id>/)


def mask_tif(kind, region=None):
    """`<fixed>/<kind>_mask.tif` — kind 는 lake (도로 마스크는 없앴다 — scum/detect.py).
    region 을 주면 fixed/<region>/ 을 본다."""
    base = REGION_FIXED if region is None else os.path.join(FIXED_DIR, region)
    return os.path.join(base, kind + "_mask.tif")

SCUM_WHITE = 0.60   # 가시광 흰색 임계 — 낮출수록 넓게 잡는다
SCUM_VALUE = 0.40   # 스컴에 넣는 판정값. 눈금(grade.SCALES["ai"]) 최상단 0.20 을 넘는 심각
SCUM_EXG = 0.22     # 조류 매트의 초록우세도(ExG) 임계 — 물가식생·얕은곳과 가르는 선
"""매트는 흰 스컴과 **반대쪽**으로 빠진다 — 희지 않고 진한 초록이다. 실측(20220812):
매트 ExG 0.29 · 물가식생 0.12. 그 사이를 0.22 로 끊는다. 근거는 detect.find_mat."""


# ── 원본 RGB — 판정과 **같은 굽기** ──────────────────────────────────
# 출처가 갈리면 관리자가 판정을 의심할 때 볼 그림이 판정과 다른 자를 쓰게 된다.
RGB_OUT = OUT_DIR
RGB_SRC = SRC

# 그 굽기의 **어느 판**을 그리나. 기본은 평균 — 판정과 같은 규칙으로 합친 그림이라
# 화면이 매끈하고 태양반사도 프레임 이음매도 없다.
#   avg   map_rgb.tif       물은 겹침 평균 — 판정과 같은 규칙 (기본)
#   best  map_rgb_best.tif  물까지 최선 뷰 한 장 — 수면 무늬가 2.3배 살지만 태양반사·
#                           이음매가 남고 화소마다 촬영 시각이 다르다 (compose/rgbbest.py)
# best 파일이 없으면 조용히 avg 로 내려간다.
RGB_VIEW = os.environ.get("ALGAE_RGB_VIEW", "avg")


# ── 판정 모델 (detect/) ─────────────────────────────────────────────
# 1차 학습모델. 재검수 12일(2,673 장)로 학습했고 수치는 runs/<이름>/best.json 에 있다.
#   unet2     IoU 0.879 · dice 0.936 · τ 0.30      ← 기본 · **지금 들어 있는 것**
#   attunet2  IoU 0.855 · dice 0.922 · τ 0.10        (아직 이 PC 에 없다)
# τ 는 체크포인트에 박혀 있다 (학습 때 검증셋에서 고른 값). --tau 로 덮어쓸 수 있다.
#
# 2026-08-24 에 `runs/unet` (IoU 0.865 · τ 0.35) 을 걷어내고 unet2 를 넣었다. 폴더 이름을
# 바꿔 끼운 것은 의도다 — 확률 캐시 태그가 `<폴더이름>_t<타일>` 이라(detect/infer.py:tag)
# 같은 이름에 다른 가중치를 넣으면 **옛 모델이 캐시해 둔 확률이 조용히 재사용된다.**
def _active_ckpt():
    """학습 앱이 「판정에 적용」을 누르면 `runs/active.txt` 에 경로 한 줄을 남긴다.

    그 전에는 모델을 갈아끼우려면 이 파일을 고치거나 `--ckpt` 를 매번 쳐야 했다. 수자원공사
    PC 에서는 라벨을 더 칠하고 다시 학습하는 일이 반복되는데, 그때마다 소스를 고치게 할 수는
    없다. 순서는 **환경변수 > active.txt > 기본값** 이다 — 실험용 `ALGAE_CKPT` 가 언제나 이긴다.
    """
    p = os.environ.get("ALGAE_CKPT")
    if p:
        return p
    mark = os.path.join(ROOT, "runs", "active.txt")
    if os.path.exists(mark):
        try:
            with open(mark, encoding="utf-8") as f:
                q = f.read().strip()
            if q and os.path.exists(q):
                return q
        except OSError:
            pass
    return os.path.join(ROOT, "runs", "unet2", "best.pt")


CKPT = _active_ckpt()


# ── 서비스 — 주 판정 하나로 갈린다 ──────────────────────────────────
# 예전에는 이 갈래가 폴더 둘이었다 (v4 = 규칙식 :8012 · v6 = AI :8013). 코드는 이미
# 한 벌이었고 다른 것은 손잡이 둘뿐이라, v7 은 손잡이만 남기고 폴더를 합쳤다.
#
#   python web/serve.py                 AI    · :8014 · data/ai     (2026-08-26 부터 기본)
#   python web/serve.py --primary ndci  규칙식 · :8015 · data/ndci  (legacy)
#
# 산출·현장상태를 판정별로 나눠 두는 것은 의도다 — 경보·출동 지시가 서로 다른 판정을
# 따르므로 섞이면 상황실이 어느 쪽을 따르는지 알 수 없다.
#
# ⚠ 화면은 2026-08-25 에 web(녹조누리) 한 벌이 됐다. 여기 남은 것은 **자료 경로**뿐이고,
#   web 가 이 상수들과 grade·methods·alert·ops 를 그대로 import 한다. 옛 화면
#   (greenalgae/serve.py · service/app · service/api)은 archive/greenalgae-service-screen/ 으로 물러났다.
PRIMARY = os.environ.get("ALGAE_PRIMARY", "ai")   # 기본 AI (2026-08-26) — service/methods.py 와 같은 값이어야 한다

DATA = os.environ.get("ALGAE_OPS_DATA", os.path.join(_R["data"], PRIMARY))
INDEX_DIR = os.path.join(DATA, "index")       # service/index/build.py 산출
ALERT_DIR = os.path.join(DATA, "alerts")      # service/alert/rules.py 산출
OPS_DIR = os.path.join(DATA, "ops")           # 인력·장비·티켓 (사람이 바꾼다)
CONFIG_DIR = os.path.join(DATA, "config")     # 감시구역 등 현장 자료

# 화면 폴더·포트는 **web 가 자기 것을 갖는다** (web/paths.py:APP_DIR · PORT).
# 여기 있던 APP_DIR·PORT 는 옛 화면 것이라 같이 물러났다.

# 진단 뷰어의 화면 폴더(viewer/web)·포트(:8011)는 2026-08-26 에 녹조누리로 합쳐졌다 —
# 화면은 web/app, 라우팅은 viewer/server.py:dispatch 가 /api/viewer/… 로 받는다.


# ── 좌표계 ──────────────────────────────────────────────────────────
UTM = "EPSG:32652"                            # 합성 격자
WGS84 = "EPSG:4326"                           # 지도에 얹을 때

KST = "+09:00"


# ── 굽기 폴더 안의 파일들 ───────────────────────────────────────────
def out_dir(date, root=None):
    return os.path.join(root or OUT_DIR, date)


def score_tif(date, root=None):
    return os.path.join(out_dir(date, root), "score.tif")


def prob_tif(date, root=None):
    return os.path.join(out_dir(date, root), "ai_prob.tif")


def ai_tif(date, root=None):
    return os.path.join(out_dir(date, root), "ai.tif")


def meta_json(date, root=None):
    return os.path.join(out_dir(date, root), "meta.json")


def ai_meta_json(date, root=None):
    """판정 굽기 기록. 굽기 폴더의 meta.json 은 **건드리지 않는다** — 합성의 기록이다."""
    return os.path.join(out_dir(date, root), "ai_meta.json")


def ai_orig_tif(date, root=None):
    """스컴 후처리 전의 판정. `scum/apply.py` 가 처음 한 번 떠 둔다 — 후처리는 **항상 여기서**
    다시 적용하므로 몇 번을 돌려도 결과가 같다. 되돌리기도 이 파일을 덮는 것뿐이다."""
    return os.path.join(out_dir(date, root), "ai_orig.tif")


def scum_tif(date, root=None):
    """후처리가 찾아낸 짙은 스컴 (좌표 박힌 이진 마스크). 판정에 심은 것과 별개로 남긴다 —
    무엇을 더 채웠는지 눈으로 대조할 수 있어야 한다."""
    return os.path.join(out_dir(date, root), "scum.tif")


def cache_dir(date, tag):
    return os.path.join(PROB_CACHE, date, tag)


# ── 서비스 산출 ─────────────────────────────────────────────────────
def ensure(*dirs):
    for d in dirs:
        os.makedirs(d, exist_ok=True)


def index_json(date):
    return os.path.join(INDEX_DIR, date + ".json")


def index_png(date, name):
    """화면에 얹을 PNG — `<날짜>_<이름>.png` (이름: rgb · ndci · ndci_s10 · chla …)."""
    return os.path.join(INDEX_DIR, "%s_%s.png" % (date, name))


def alert_json(date):
    return os.path.join(ALERT_DIR, date + ".json")


# ── 촬영일 목록 ─────────────────────────────────────────────────────
def date_dir(base, date):
    return os.path.join(base, date)


def is_date(x):
    return len(x) == 8 and x.isdigit()


def dates_in(base):
    """`<base>/YYYYMMDD/` 목록 (최신 먼저)."""
    if not os.path.isdir(base):
        return []
    return sorted((x for x in os.listdir(base)
                   if is_date(x) and os.path.isdir(os.path.join(base, x))), reverse=True)


def indexed_dates():
    """색인이 만들어진 촬영일 (최신 먼저)."""
    if not os.path.isdir(INDEX_DIR):
        return []
    return sorted((f[:-5] for f in os.listdir(INDEX_DIR)
                   if f.endswith(".json") and is_date(f[:-5])), reverse=True)


def bakeable_dates():
    """굽기가 끝난 촬영일 — **주 판정 파일이 있는 것**.

    주 판정이 AI 면 `ai.tif` 가 있어야 색인할 수 있다. score.tif 로 고정해 두면
    detect/infer.py 가 아직 안 판정한 날을 색인하려다 죽는다.
    """
    from greenalgae.service import methods
    f = methods.get(methods.PRIMARY)["file"]
    return [d for d in dates_in(SRC_OUT)
            if os.path.exists(os.path.join(SRC_OUT, d, f))]
