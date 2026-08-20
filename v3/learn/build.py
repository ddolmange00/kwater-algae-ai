# -*- coding: utf-8 -*-
"""학습 재료 만들기 — raw + 사람 판단(`edit`) → `x` · `valid` · `edit` · `label`.

    python v3/learn/build.py                      # 재검수 12일 전부
    python v3/learn/build.py --relabel            # x 는 그대로, label 만 다시 (빠르다)
    python v3/learn/build.py --relabel --threshold 0.09
    python v3/learn/build.py --dry                # 임계값만 재고 안 쓴다

v1 과 무엇이 같고 무엇이 다른가
──────────────────────────────────────────────────────────────────────
같다   격자 (5, 880, 1200) · 밴드 순서 · `edit` 덮어쓰기 규칙 · 촬영일 분할
       **임계값 하나를 전 촬영일에 똑같이 쓴다** (v1 은 -0.03 이었다)
다르다 `x` 의 방사보정 — v1 은 BandSensitivity 상대보정 + 비네팅 생략,
       여기는 map-tool `reflect.py` (MicaSense a1·a2·a3 + 비네팅 + π·L/E).

임계값을 왜 다시 잡나
──────────────────────────────────────────────────────────────────────
라벨은 `(NDCI > 임계) → edit 로 덮어쓰기` 다. 방사보정이 바뀌면 NDCI 분포가 통째로
움직인다 (물화소 실측: v1 -0.038 → v3 +0.117). v1 의 -0.03 을 그대로 쓰면 양성이
99% 로 튄다. 그래서 v1 의 -0.03 과 **같은 자리**를 v3 눈금에서 찾는다.

    기준 = 12 일 전체를 합쳐 v1 이 자동으로 양성이라 한 비율
    → 그 비율을 재현하는 NDCI 값 하나 (촬영일별로 다르게 두지 않는다)

사람이 칠한 곳(`edit>0`, 화소의 61%)은 그대로 살아남는다. 바뀌는 것은 자동 영역뿐이다.
임계값은 `--threshold` 로 손으로 정한다. 눈으로 보고 정하던 웹앱(`v3/label/`)은
2026-08-13 에 물러났다 — `archive/v3/label/` (사유는 `archive/README.md`).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from v3.paths import (DATASET_DIR, LABEL_DIR, RAW_ROOT, REVIEWED_DATES,
                      TEST_DATES, VAL_DATES, use_stdout_utf8)

CROP = 40          # v1 ALIGN_CROP — 정합 워프로 생긴 테두리. 격자를 v1 과 맞추려면 같아야 한다
IGNORE = 255
V1_THRESH = -0.03  # v1 데이터셋 전체가 쓴 임계값 (재현 대상은 이 값이 만든 '비율' 이다)
NBIN, LO, HI = 40000, -1.0, 1.0     # NDCI 히스토그램 — 칸 하나가 5e-5


def ndci(x):
    return (x[3] - x[2]) / np.maximum(x[3] + x[2], 1e-6)


def _bin(v):
    return np.clip(((np.clip(v, LO, HI) - LO) / (HI - LO) * NBIN).astype(np.int32), 0, NBIN - 1)


def threshold_at(hist, rate):
    """상위 `rate` 비율이 넘도록 하는 NDCI 값.

    표본이 아니라 히스토그램으로 구한다. 캡처마다 N 개씩 뽑으면 자동영역이 작은 캡처가
    과대 대표되어 임계값이 치우친다 — 실제로 표본 방식은 녹조 비율을 15.33% → 13.02%
    로 깎았다.
    """
    cdf = np.cumsum(hist) / hist.sum()
    i = int(np.searchsorted(cdf, 1.0 - rate))
    return float(LO + min(i + 1, NBIN) / NBIN * (HI - LO))


def rate_at(hist, th):
    return float(hist[_bin(np.array([th]))[0] + 1:].sum()) / hist.sum()


def stems_of(date):
    d = os.path.join(LABEL_DIR, date)
    if not os.path.isdir(d):
        return []
    return sorted(f[: -len("_edit.npy")] for f in os.listdir(d) if f.endswith("_edit.npy"))


# ══════════════════════════════════════════════════════════════════════
# 1 회차 — x·valid·edit 를 놓고, 임계값에 필요한 통계를 모은다
# ══════════════════════════════════════════════════════════════════════
def scan(date, relabel=False, log=print):
    stems = stems_of(date)
    if not stems:
        log(f"  {date}: `edit` 가 없다 — v3/learn/fetch.py labels 를 먼저 돌린다"); return None
    src, dst = os.path.join(LABEL_DIR, date), os.path.join(DATASET_DIR, date)
    os.makedirs(dst, exist_ok=True)
    refl = None
    if not relabel:
        from v3.algae_ortho.reflect import Reflectance
        refl = Reflectance(date, raw_dir=RAW_ROOT)

    keep, pos, n = [], 0, 0
    hist = np.zeros(NBIN, np.int64)
    for st in stems:
        edit = np.load(f"{src}/{st}_edit.npy")
        lab1 = np.load(f"{src}/{st}_label.npy")
        if relabel:
            xp = f"{dst}/{st}_x.npy"
            if not os.path.exists(xp):
                log(f"    {st}: x 가 없다 — --relabel 을 빼고 돌린다"); continue
            x3 = np.load(xp).astype(np.float32)
            v = np.load(f"{dst}/{st}_valid.npy")
        else:
            a = refl.read(st)
            if a is None:
                log(f"    {st}: raw 읽기 실패 — 건너뜀"); continue
            x3 = a[:, CROP:-CROP, CROP:-CROP]
            if x3.shape[1:] != edit.shape:
                log(f"    {st}: 격자 불일치 {x3.shape[1:]} vs {edit.shape} — 건너뜀"); continue
            v = np.load(f"{src}/{st}_valid.npy").astype(bool) & np.isfinite(x3).all(0)
            np.save(f"{dst}/{st}_x.npy", x3.astype(np.float16))
            np.save(f"{dst}/{st}_valid.npy", v)
        if not os.path.exists(f"{dst}/{st}_edit.npy"):
            shutil.copyfile(f"{src}/{st}_edit.npy", f"{dst}/{st}_edit.npy")   # 라벨링툴이 읽는다
        m = v & (edit == 0)                    # 자동 판정 영역 — 여기서만 임계값이 작동한다
        pos += int((lab1[m] == 1).sum()); n += int(m.sum())
        s = ndci(x3)[m]
        if s.size:
            hist += np.bincount(_bin(s), minlength=NBIN)
        keep.append(st)
    if not keep or not n:
        log(f"  {date}: 쓸 캡처가 없다"); return None
    log(f"  {date}  캡처 {len(keep):4d}   v1 자동양성률 {pos/n*100:5.2f}%")
    return {"date": date, "stems": keep, "pos": pos, "n": n, "hist": hist}


# ══════════════════════════════════════════════════════════════════════
# 2 회차 — 임계값 하나로 전 촬영일 라벨을 만든다
# ══════════════════════════════════════════════════════════════════════
def write_labels(rec, th, log=print):
    date = rec["date"]
    src, dst = os.path.join(LABEL_DIR, date), os.path.join(DATASET_DIR, date)
    cnt = np.zeros(3, np.int64)
    for st in rec["stems"]:
        x3 = np.load(f"{dst}/{st}_x.npy").astype(np.float32)
        v = np.load(f"{dst}/{st}_valid.npy")
        edit = np.load(f"{src}/{st}_edit.npy")
        lab = (ndci(x3) > th).astype(np.uint8)
        lab[edit == 1] = 0
        lab[edit == 2] = 1
        lab[edit == 3] = IGNORE
        lab[~v] = IGNORE
        np.save(f"{dst}/{st}_label.npy", lab)
        for i, k in enumerate((0, 1, IGNORE)):
            cnt[i] += int((lab == k).sum())
    tot = cnt.sum()
    got, want = rate_at(rec["hist"], th), rec["pos"] / rec["n"]
    log(f"  {date}  라벨 없음 {cnt[0]/tot*100:5.2f}%  있음 {cnt[1]/tot*100:5.2f}%  "
        f"제외 {cnt[2]/tot*100:5.2f}%   자동양성 v1 {want*100:5.2f}% → v3 {got*100:5.2f}%")
    return {"date": date, "captures": len(rec["stems"]),
            "v1_auto_rate": want, "v3_auto_rate": got,
            "label": {"none": int(cnt[0]), "algae": int(cnt[1]), "ignore": int(cnt[2])}}


def main():
    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="v3 방사보정으로 학습 재료를 만든다")
    ap.add_argument("dates", nargs="*", default=list(REVIEWED_DATES))
    ap.add_argument("--dry", action="store_true", help="임계값만 재고 저장하지 않는다")
    ap.add_argument("--relabel", action="store_true",
                    help="이미 만든 x 를 그대로 쓰고 label 만 다시 만든다 (raw 안 읽음)")
    ap.add_argument("--threshold", type=float, default=None,
                    help="임계값을 직접 지정. 없으면 v1 전체 자동양성률에서 구한다")
    a = ap.parse_args()

    os.makedirs(DATASET_DIR, exist_ok=True)
    print(f"raw      {RAW_ROOT}\n사람판단 {LABEL_DIR}\n산출     {DATASET_DIR}\n")
    t0 = time.time()

    print("[1/2] 훑기")
    recs = [r for r in (scan(d, relabel=a.relabel) for d in a.dates) if r]
    if not recs:
        return
    H = sum(r["hist"] for r in recs)
    pooled = sum(r["pos"] for r in recs) / sum(r["n"] for r in recs)
    th = a.threshold if a.threshold is not None else threshold_at(H, pooled)
    how = "직접 지정" if a.threshold is not None else f"v1 전체 자동양성률 {pooled*100:.2f}% 재현"
    print(f"\n임계값 = {th:+.4f}   ({how})   ★ 전 촬영일 공통\n")
    if a.dry:
        for r in recs:
            print(f"  {r['date']}  v1 {r['pos']/r['n']*100:5.2f}%  →  "
                  f"이 임계값이면 {rate_at(r['hist'], th)*100:5.2f}%")
        return

    print("[2/2] 라벨")
    out = [write_labels(r, th) for r in recs]
    meta = {"source": "v3/algae_ortho/reflect.py (map-tool)", "crop": CROP,
            "threshold": round(th, 4), "threshold_scope": "all_dates",
            "v1_threshold": V1_THRESH, "v1_auto_rate": pooled,
            "rule": "전 촬영일 공통 임계값. v1(-0.03)의 전체 자동양성률을 v3 눈금에서 재현한 값",
            "val": list(VAL_DATES), "test": list(TEST_DATES), "dates": out}
    with open(os.path.join(DATASET_DIR, "_build.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    tot = sum(r["label"]["algae"] for r in out)
    den = tot + sum(r["label"]["none"] for r in out)
    print(f"\n촬영일 {len(out)}개 · 캡처 {sum(r['captures'] for r in out)}개 · "
          f"녹조 {tot/den*100:.2f}% · {time.time()-t0:.0f}초  →  {DATASET_DIR}/_build.json")


if __name__ == "__main__":
    main()
