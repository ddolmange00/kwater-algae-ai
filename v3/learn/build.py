# -*- coding: utf-8 -*-
"""학습 재료 만들기 — raw + 사람 판단(`edit`) → `x` · `valid` · `label`.

    python v3/learn/build.py                 # 재검수 12일 전부
    python v3/learn/build.py 20230904        # 한 날짜만
    python v3/learn/build.py --dry 20230904  # 임계값만 재고 안 쓴다

v1 과 무엇이 같고 무엇이 다른가
──────────────────────────────────────────────────────────────────────
같다   격자 (5, 880, 1200) · 밴드 순서 · `edit` 덮어쓰기 규칙 · 촬영일 분할
다르다 `x` 의 방사보정 — v1 은 BandSensitivity 상대보정 + 비네팅 생략,
       여기는 map-tool `reflect.py` (MicaSense a1·a2·a3 + 비네팅 + π·L/E).

임계값을 왜 다시 잡나
──────────────────────────────────────────────────────────────────────
라벨은 `(NDCI > 임계) → edit 로 덮어쓰기` 다. 방사보정이 바뀌면 NDCI 분포가 통째로
움직인다 (20230831 물화소 실측: v1 -0.0382 → v3 +0.1170). v1 의 -0.03 을 그대로 쓰면
양성이 38.70% 로 튄다.

그래서 **촬영일마다** "v1 이 자동으로 양성이라 했던 비율"을 그대로 재현하는 값을 찾는다.
그 비율은 받아 둔 v1 `label` 에서 그대로 읽을 수 있다 — `edit==0 & valid` 영역에서
`label==1` 인 비율이 곧 `v1 NDCI > -0.03` 이다. v1 `x`(26 GiB)를 받을 필요가 없다.

사람이 칠한 곳(`edit>0`, 화소의 61%)은 그대로 살아남는다. 바뀌는 것은 자동 영역뿐이다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from v3.paths import (DATASET_DIR, LABEL_DIR, RAW_ROOT, REVIEWED_DATES,
                      TEST_DATES, VAL_DATES, use_stdout_utf8)

CROP = 40          # v1 ALIGN_CROP — 정합 워프로 생긴 테두리. 격자를 v1 과 맞추려면 같아야 한다
IGNORE = 255
V1_THRESH = -0.03  # v1 데이터셋 전체가 쓴 임계값 (참고용 · 재현 대상은 '비율' 이다)
NBIN = 40000       # NDCI [-1, 1] 히스토그램 — 칸 하나가 5e-5


def ndci(x):
    return (x[3] - x[2]) / np.maximum(x[3] + x[2], 1e-6)


def threshold_at(hist, rate):
    """상위 `rate` 비율이 넘도록 하는 NDCI 값. 히스토그램이라 표본 편향이 없다."""
    cdf = np.cumsum(hist) / hist.sum()
    i = int(np.searchsorted(cdf, 1.0 - rate))
    return float((min(i + 1, NBIN) / (NBIN / 2)) - 1.0)


def stems_of(date):
    d = os.path.join(LABEL_DIR, date)
    if not os.path.isdir(d):
        return []
    return sorted(f[: -len("_edit.npy")] for f in os.listdir(d) if f.endswith("_edit.npy"))


def read_v3(refl, stem):
    """v3 반사율 → v1 과 같은 격자로 자른다. 실패하면 None."""
    a = refl.read(stem)
    if a is None:
        return None
    return a[:, CROP:-CROP, CROP:-CROP]


def build_date(date, dry=False, relabel=False, log=print):
    from v3.algae_ortho.reflect import Reflectance

    stems = stems_of(date)
    if not stems:
        log(f"  {date}: `edit` 가 없다 — v3/learn/fetch.py 를 먼저 돌린다"); return None
    refl = None if relabel else Reflectance(date, raw_dir=RAW_ROOT)
    src, dst = os.path.join(LABEL_DIR, date), os.path.join(DATASET_DIR, date)
    os.makedirs(dst, exist_ok=True)

    # ── 1 회차: raw 를 한 번만 읽는다. `x`·`valid` 는 바로 디스크로 (한 날짜 2.8 GB 라
    #    메모리에 들고 있으면 안 된다). 임계값에 필요한 통계만 들고 나온다.
    #
    # ★ 분포는 **표본이 아니라 히스토그램**으로 모은다. 캡처마다 N 개씩 뽑으면 자동영역이
    #   작은 캡처가 과대 대표되어 임계값이 치우친다 — 실제로 표본 방식은 전 촬영일에서
    #   임계값을 높게 잡아 녹조 비율이 15.33% → 13.02% 로 깎였다.
    keep, auto_pos, auto_n = [], 0, 0
    hist = np.zeros(NBIN, np.int64)
    for st in stems:
        edit = np.load(f"{src}/{st}_edit.npy")
        v1v = np.load(f"{src}/{st}_valid.npy").astype(bool)
        lab1 = np.load(f"{src}/{st}_label.npy")
        if relabel:                                # 이미 만든 x 를 다시 쓴다 (raw 안 읽음)
            xp = f"{dst}/{st}_x.npy"
            if not os.path.exists(xp):
                log(f"    {st}: x 가 없다 — --relabel 을 빼고 돌린다"); continue
            x3 = np.load(xp).astype(np.float32)
            v = np.load(f"{dst}/{st}_valid.npy")
        else:
            x3 = read_v3(refl, st)
            if x3 is None:
                log(f"    {st}: raw 읽기 실패 — 건너뜀"); continue
            if x3.shape[1:] != edit.shape:
                log(f"    {st}: 격자 불일치 {x3.shape[1:]} vs {edit.shape} — 건너뜀"); continue
            v = v1v & np.isfinite(x3).all(0)      # v1 유효영역 ∩ v3 유효영역
        m = v & (edit == 0)                        # 자동 판정 영역 — 여기서만 임계값이 작동한다
        auto_pos += int((lab1[m] == 1).sum()); auto_n += int(m.sum())
        s = ndci(x3)[m]
        if s.size:
            hist += np.bincount(np.clip(((np.clip(s, -1, 1) + 1) * (NBIN / 2)).astype(np.int32),
                                        0, NBIN - 1), minlength=NBIN)
        if not (dry or relabel):
            np.save(f"{dst}/{st}_x.npy", x3.astype(np.float16))
            np.save(f"{dst}/{st}_valid.npy", v)
        keep.append(st)

    if not keep or not auto_n:
        log(f"  {date}: 쓸 캡처가 없다"); return None
    rate = auto_pos / auto_n
    th = threshold_at(hist, rate)
    got = float(hist[int((np.clip(th, -1, 1) + 1) * (NBIN / 2)) + 1:].sum()) / hist.sum()
    log(f"  {date}  캡처 {len(keep):4d}   v1 자동양성률 {rate*100:5.2f}%  →  v3 임계 {th:+.4f}"
        f"  (재현 {got*100:5.2f}%)")
    if abs(got - rate) > 0.005:
        log(f"           ⚠ 재현 오차 {abs(got-rate)*100:.2f}%p — 히스토그램 해상도를 올릴 것")
    if dry:
        return {"date": date, "captures": len(keep), "auto_pos_rate": rate, "threshold": th}

    # ── 2 회차: 라벨을 만든다 (v1/tools/relabel.py 규칙 그대로). 방금 쓴 `x` 를 다시 읽는다 ──
    cnt = np.zeros(3, np.int64)
    for st in keep:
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
    log(f"           라벨  없음 {cnt[0]/tot*100:5.2f}%  있음 {cnt[1]/tot*100:5.2f}%  "
        f"제외 {cnt[2]/tot*100:5.2f}%")
    return {"date": date, "captures": len(keep), "auto_pos_rate": rate, "threshold": th,
            "label": {"none": int(cnt[0]), "algae": int(cnt[1]), "ignore": int(cnt[2])}}


def main():
    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="v3 방사보정으로 학습 재료를 다시 만든다")
    ap.add_argument("dates", nargs="*", default=list(REVIEWED_DATES))
    ap.add_argument("--dry", action="store_true", help="임계값만 재고 저장하지 않는다")
    ap.add_argument("--relabel", action="store_true",
                    help="이미 만든 x 를 그대로 쓰고 label 만 다시 만든다 (raw 안 읽음)")
    a = ap.parse_args()

    os.makedirs(DATASET_DIR, exist_ok=True)
    print(f"raw      {RAW_ROOT}\n사람판단 {LABEL_DIR}\n산출     {DATASET_DIR}\n")
    out, t0 = [], time.time()
    for d in a.dates:
        t = time.time()
        r = build_date(d, dry=a.dry, relabel=a.relabel)
        if r:
            r["seconds"] = round(time.time() - t, 1)
            out.append(r)
    if a.dry or not out:
        return
    meta = {"source": "v3/algae_ortho/reflect.py (map-tool)", "crop": CROP,
            "v1_threshold": V1_THRESH, "rule": "촬영일별로 v1 자동양성률을 재현하는 임계값",
            "val": list(VAL_DATES), "test": list(TEST_DATES), "dates": out}
    with open(os.path.join(DATASET_DIR, "_build.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"\n촬영일 {len(out)}개 · 캡처 {sum(r['captures'] for r in out)}개 · "
          f"{time.time()-t0:.0f}초  →  {DATASET_DIR}/_build.json")


if __name__ == "__main__":
    main()
