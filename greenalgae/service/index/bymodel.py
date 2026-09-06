# -*- coding: utf-8 -*-
"""모델별 판정 결과 보관 — 어느 모델이 무엇을 냈는지 나란히 두고 견준다.

## 왜 필요한가

`runs/active.txt` 를 바꿔 가며 판정을 다시 돌리면 `out/<날짜>/ai.tif` 와 색인이
**덮인다.** 그래서 「attunet-s31 과 unet-s0 중 어느 쪽이 이 촬영일을 더 잘 봤나」를
나중에 물어볼 수가 없었다 — 다시 돌려 보는 수밖에 없었다.

## 무엇을 남기나

색인이 한 촬영일을 끝낼 때마다 그 요약을 **모델 이름 아래** 복사해 둔다.

    data/ai/by_model/<모델>/<날짜>.json     색인 요약 (면적 · 등급 · 지수 · 경보)
    data/ai/by_model/<모델>/<날짜>_ai.png   그 판정 지도 (있으면)

무거운 `ai.tif`(수십 MB)는 복사하지 않는다 — 견주는 데 쓰는 것은 숫자와 그림이고,
원본이 필요하면 그 모델을 다시 걸어 돌리면 된다. 촬영일 24일 × 모델 4개에
수십 MB 면 끝난다.

## 모델 이름

`runs/active.txt` 가 가리키는 체크포인트의 **폴더 이름**을 쓴다
(`runs/attunet-s31/best.pt` → `attunet-s31`). 사람이 붙인 이름이라 그대로 읽힌다.
"""
from __future__ import annotations

import json
import os
import shutil

from greenalgae import paths

BY_MODEL = os.path.join(paths.INDEX_DIR, "by_model")

# 견줄 때 꺼내는 값. 면적·등급은 색인의 **주 판정 블록**(methods.<primary>) 안에 있고
# 물 면적은 촬영일 공통이라 바깥에 있다 — 두 곳에서 꺼낸다.
FIELDS = ("act_ha", "severe_ha", "judged_ha", "shore_share", "water_ha", "frames")


def active_name(ckpt=None):
    """지금 판정에 걸린 모델 이름. 못 찾으면 None."""
    p = ckpt
    if p is None:
        a = os.path.join(paths.ROOT, "runs", "active.txt")
        if not os.path.exists(a):
            return None
        p = open(a, encoding="utf-8").read().strip()
    if not p:
        return None
    d = os.path.basename(os.path.dirname(os.path.abspath(p)))
    return d or None


def model_of(date):
    """그 촬영일 `ai.tif` 를 **실제로 만든** 모델 이름 — `ai_meta.json["model"]["run"]`.

    `active.txt` 이름으로 보관하면 안 된다 (2026-09-06 실측): 모델을 바꾼 뒤 색인만 다시
    구우면 옛 모델의 판정이 새 모델 이름 아래 복사돼, 「모델별 결과 비교」의 두 열이
    같은 숫자의 사본이 됐다(24일 중 19일). 못 읽으면 None → active_name 으로 물러선다.
    """
    p = paths.ai_meta_json(date)
    try:
        with open(p, encoding="utf-8") as f:
            return (json.load(f).get("model") or {}).get("run") or None
    except (OSError, ValueError):
        return None


def snapshot(date, model=None, log=None):
    """그 촬영일의 색인 요약을 모델 이름 아래로 복사한다. 모델을 모르면 아무것도 안 한다."""
    model = model or model_of(date) or active_name()
    src = paths.index_json(date)
    if not model or not os.path.exists(src):
        return None
    out = os.path.join(BY_MODEL, model)
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(src, os.path.join(out, "%s.json" % date))
    png = paths.index_png(date, "ai")
    if os.path.exists(png):
        shutil.copyfile(png, os.path.join(out, "%s_ai.png" % date))
    if log:
        log("    모델별 보관 — %s/%s" % (model, date))
    return os.path.join(out, "%s.json" % date)


def models():
    """보관된 모델 이름들 (판정을 한 번이라도 돌린 순서와 무관하게 이름순)."""
    if not os.path.isdir(BY_MODEL):
        return []
    return sorted(d for d in os.listdir(BY_MODEL)
                  if os.path.isdir(os.path.join(BY_MODEL, d)))


def _read(model, date):
    p = os.path.join(BY_MODEL, model, "%s.json" % date)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def pick(r):
    """색인 요약 하나 → 견줄 값만. 주 판정 블록이 없으면 바깥 값만 낸다."""
    blk = (r.get("methods") or {}).get(r.get("primary") or "ai") or {}
    out = {}
    for k in FIELDS:
        v = blk.get(k, r.get(k))
        if v is not None:
            out[k] = v
    f = (r.get("flight") or {}).get("frames")
    if f is not None:
        out["frames"] = f
    return out


def compare(dates=None):
    """모델 × 촬영일 표 — 화면이 그대로 그린다.

    {"models": [이름…], "dates": [날짜…],
     "rows": [{"date":…, "by": {모델: {값들…}}}, …]}
    """
    ms = models()
    have = set()
    for m in ms:
        for f in os.listdir(os.path.join(BY_MODEL, m)):
            if f.endswith(".json"):
                have.add(f[:-5])
    ds = sorted(have, reverse=True) if dates is None else [d for d in dates if d in have]

    rows = []
    for d in ds:
        by = {}
        for m in ms:
            r = _read(m, d)
            if not r:
                continue
            by[m] = pick(r)
            by[m]["png"] = os.path.exists(os.path.join(BY_MODEL, m, "%s_ai.png" % d))
        if by:
            rows.append({"date": d, "by": by})
    return {"models": ms, "dates": ds, "rows": rows, "fields": list(FIELDS)}


def png_path(model, date):
    p = os.path.join(BY_MODEL, model, "%s_ai.png" % date)
    return p if os.path.exists(p) else None
