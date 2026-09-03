# -*- coding: utf-8 -*-
"""산출 단계표 · 설정값 · 모델 목록 — **읽기만 한다.**

## 산출 단계표 (`dates()`)

촬영일 하나가 화면에 뜨기까지 파일이 이렇게 생긴다 (greenalgae/paths.py 머리말):

    원본  data/raw_kwater/<지역>/<날짜>/{Blue,…}/*.tif
    자세  sfm/<날짜>/poses.npz                       pose/sfm.py
    산출  greenalgae/out/<날짜>/score.tif · map_rgb.tif        build.py
    AI    greenalgae/out/<날짜>/ai.tif                        detect/infer.py
    색인  greenalgae/data/<판정>/index/<날짜>.json             index.py
    경보  greenalgae/data/<판정>/alerts/<날짜>.json            index.py (rules)
    스컴  greenalgae/out/<날짜>/ai_orig.tif (보정 흔적)        scum/apply.py

    전처리 dataset*/<날짜>/IMG_*_x.npy                learn/preprocess.py (라벨링 화면)
           라벨링 재료지만 SfM 의 확인용 지도도 이것을 읽는다 — web/api/jobs.py:dataset_caps

어느 단계까지 왔는지를 폴더에서 그대로 읽는다. 상태를 따로 적어 두지 않는다 —
명령창으로 돌린 것과 화면으로 돌린 것이 같은 표에 같이 보여야 하기 때문이다.

## 설정값 (`settings()`)

임계값은 코드에 있다 (`greenalgae/service/grade.py` · `alert/rules.py`). 화면은 **보여 주기만**
한다 — 화면에서 고치게 하면 두 화면이 다른 자를 쓰게 된다 (docs/SERVICE.md). 대신
어느 파일의 어느 줄인지를 값 옆에 적는다.
"""
from __future__ import annotations

import glob
import json
import os
import time

from greenalgae import paths
from greenalgae.service import grade
from greenalgae.service.alert import rules
from web.api import jobs
from web.paths import ROOT


def _n_frames(d):
    p = os.path.join(paths.RAW_ROOT, d, "Blue")
    try:
        return sum(1 for f in os.listdir(p) if f.lower().endswith((".tif", ".tiff")))
    except OSError:
        return 0


def dates():
    raw = set(paths.dates_in(paths.RAW_ROOT))
    sfm = {d for d in paths.dates_in(paths.SFM_DIR)
           if os.path.exists(os.path.join(paths.SFM_DIR, d, "poses.npz"))}
    out = set(paths.dates_in(paths.OUT_DIR))
    idx = set(paths.indexed_dates())
    rows = []
    for d in sorted(raw | sfm | out | idx, reverse=True):
        o = os.path.join(paths.OUT_DIR, d)
        rows.append({
            "date": d,
            "raw": d in raw, "frames": _n_frames(d) if d in raw else 0,
            "sfm": d in sfm,
            "bake": os.path.exists(os.path.join(o, "score.tif")),
            "rgb": os.path.exists(os.path.join(o, "map_rgb.tif")),
            "rgbview": os.path.exists(os.path.join(o, "map_rgb_view.tif")),
            "ai": os.path.exists(os.path.join(o, "ai.tif")),
            "index": d in idx,
            "alert": os.path.exists(paths.alert_json(d)),
            "scum": os.path.exists(os.path.join(o, "ai_orig.tif")),
            "pre": jobs.dataset_caps(d)[1],                  # 전처리 캡처 장수 (SfM render 의 전제)
            "plan": jobs.plan(d) if d in raw else [],        # 원클릭이 돌릴 단계
        })
    return {"dates": rows, "primary": paths.PRIMARY, "job": jobs.status(),
            "mask": jobs.has_mask(), "model": jobs.has_model(), "ckpt": _rel(jobs.active_ckpt()),
            "queue": jobs.queued(), "notes": jobs.STEP_NOTE}


def _rel(p):
    """저장소 안이면 짧게 — 다른 드라이브면 그대로 (relpath 가 ValueError 를 낸다)."""
    try:
        return os.path.relpath(p, ROOT)
    except ValueError:
        return p


# 지금 판정에 쓰는 체크포인트 — 작업 쪽(web/api/jobs.py)이 「모델이 있나」를 먼저 보므로
# 그 한 벌을 여기서도 그대로 쓴다 (두 벌이면 표와 실행이 다른 모델을 가리키게 된다).
active_ckpt = jobs.active_ckpt


def models():
    """`runs/<이름>/best.json` — 학습앱 runs_list 와 같은 파일을 읽는다."""
    act = os.path.normpath(active_ckpt())
    rows = []
    for f in glob.glob(os.path.join(ROOT, "runs", "*", "best.json")):
        name = os.path.basename(os.path.dirname(f))
        if name.startswith("_"):
            continue
        try:
            with open(f, encoding="utf-8") as fp:
                b = json.load(fp)
        except (OSError, ValueError):
            continue
        cfg = {}
        try:
            with open(os.path.join(os.path.dirname(f), "config.json"), encoding="utf-8") as fp:
                cfg = json.load(fp)
        except (OSError, ValueError):
            pass
        ck = os.path.join(os.path.dirname(f), "best.pt")
        epochs = 0
        try:
            with open(os.path.join(os.path.dirname(f), "metrics.csv"), encoding="utf-8") as fp:
                epochs = max(0, sum(1 for _ in fp) - 1)
        except OSError:
            pass
        ds = cfg.get("dataset") or {}
        mt = os.path.getmtime(ck) if os.path.exists(ck) else os.path.getmtime(f)
        rows.append({"name": name, "epoch": b.get("epoch") or cfg.get("best_epoch"), "epochs": epochs,
                     "tau": b.get("tau") if b.get("tau") is not None else cfg.get("decision_tau"),
                     "iou": b.get("iou"), "dice": b.get("dice"),
                     "precision": b.get("precision"), "recall": b.get("recall"),
                     "arch": cfg.get("arch"), "base": cfg.get("base"), "ckpt": ck, "exists": os.path.exists(ck),
                     "mtime": mt, "trained": time.strftime("%Y-%m-%d", time.localtime(mt)),
                     "val_dates": cfg.get("val_dates") or [], "test_dates": cfg.get("test_dates") or [],
                     "data_dates": ds.get("dates"), "data_captures": ds.get("captures"),
                     "note": cfg.get("note") or "",
                     "active": os.path.normpath(ck) == act})
    rows.sort(key=lambda r: r["mtime"])
    for i, r in enumerate(rows):
        r["version"] = "v%d" % (i + 1)        # 학습 순서 = 버전
    rows.sort(key=lambda r: -r["mtime"])
    return {"models": rows, "active": act, "dir": os.path.join(ROOT, "runs")}


def settings():
    rel = lambda p: os.path.relpath(p, ROOT) if os.path.abspath(p).startswith(os.path.abspath(ROOT)) else p   # noqa: E731
    thresholds = [
        ("SITE_SEVERE_HA", rules.SITE_SEVERE_HA, "ha", "감시구역 반경 안 심각 면적 → 3단계"),
        ("SITE_NEAR_M", rules.SITE_NEAR_M, "m", "심각 구역이 감시구역에 접근 → 2단계"),
        ("HOT_SCORE_2", rules.HOT_SCORE_2, "", "구역 점수(면적×짙기) → 2단계"),
        ("HOT_SCORE_1", rules.HOT_SCORE_1, "", "구역 점수(면적×짙기) → 1단계"),
        ("SEVERE_HA", rules.SEVERE_HA, "ha", "전체 심각 면적 → 2단계"),
        ("SEVERE_PCT", rules.SEVERE_PCT, "%", "또는 판정된 물의 비율 → 2단계"),
        ("ACT_HA", rules.ACT_HA, "ha", "전체 짙음+심각 면적 → 1단계"),
        ("ACT_PCT", rules.ACT_PCT, "%", "또는 판정된 물의 비율 → 1단계"),
        ("SURGE_PCT", rules.SURGE_PCT, "%", "직전 비행 대비 증가율 → 2단계"),
        ("SURGE_HA", rules.SURGE_HA, "ha", "증가 절대량 하한 (작은 값의 큰 비율 방지)"),
        ("PREV_MAX_DAYS", rules.PREV_MAX_DAYS, "일", "직전 비행이 이보다 오래되면 비교 안 함 → 확인"),
        ("SHORE_RATIO", rules.SHORE_RATIO, "배", "상위 10% 판정의 물가 편중 → 확인"),
        ("COUNT_MIN", rules.COUNT_MIN, "장", "화소당 겹친 프레임 중앙값 하한 → 확인"),
        ("COV_MIN", rules.COV_MIN, "", "판정이 있는 격자 비율 하한 → 확인"),
        ("CROSS_IOU", rules.CROSS_IOU, "", "두 판정의 겹침 하한 (덜 겹치면 확인)"),
    ]
    return {
        "primary": paths.PRIMARY,
        "region": {"id": paths.REGION, "name": paths.REGION_NAME},
        "paths": [
            ("원본", rel(paths.RAW_ROOT), os.path.isdir(paths.RAW_ROOT), "ALGAE_RAW"),
            ("SfM", rel(paths.SFM_DIR), os.path.isdir(paths.SFM_DIR), ""),
            ("합성", rel(paths.OUT_DIR), os.path.isdir(paths.OUT_DIR), "ALGAE_OUT"),
            ("색인", rel(paths.INDEX_DIR), os.path.isdir(paths.INDEX_DIR), "ALGAE_OPS_DATA"),
            ("경보", rel(paths.ALERT_DIR), os.path.isdir(paths.ALERT_DIR), ""),
            ("현장 (인력·장비·지시)", rel(paths.OPS_DIR), os.path.isdir(paths.OPS_DIR), ""),
            ("감시구역", rel(os.path.join(paths.CONFIG_DIR, "sites.json")),
             os.path.exists(os.path.join(paths.CONFIG_DIR, "sites.json")), ""),
            ("모델", "runs", os.path.isdir(os.path.join(ROOT, "runs")), "ALGAE_CKPT"),
            ("판정 모델", rel(active_ckpt()), os.path.exists(active_ckpt()), "runs/active.txt"),
            ("스컴 고정마스크", rel(os.path.join(paths.FIXED_DIR, paths.REGION)),
             os.path.isdir(os.path.join(paths.FIXED_DIR, paths.REGION)), "ALGAE_REGION"),
        ],
        "grade": {
            "act": grade.ACT, "severe": grade.SEVERE, "shore_m": grade.SHORE_M,
            "names": list(grade.NAMES),
            "scales": {m: grade.spec(m) for m in grade.SCALES},
            "where": "greenalgae/service/grade.py",
        },
        "alert": {"levels": list(rules.LEVELS), "thresholds": thresholds,
                  "where": "greenalgae/service/alert/rules.py",
                  "rebuild": "python greenalgae/index.py --all"},
        "scum": {"white": paths.SCUM_WHITE, "value": paths.SCUM_VALUE, "region": paths.REGION,
                 "where": "greenalgae/paths.py"},
        "sites": _sites(),
        "python": jobs.python(),
    }


def _sites():
    p = os.path.join(paths.CONFIG_DIR, "sites.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []
