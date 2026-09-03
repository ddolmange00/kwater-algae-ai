# -*- coding: utf-8 -*-
"""이미 칠한 「녹조 없음」(edit 1) 에서 **육지**(edit 4) 를 갈라낸다.

    python greenalgae/learn/migrate_land.py --dry            # 몇 장이 어떻게 바뀌는지만
    python greenalgae/learn/migrate_land.py 20220831         # 한 촬영일
    python greenalgae/learn/migrate_land.py --all --apply    # 전부 (백업 뜨고 실행)
    python greenalgae/learn/migrate_land.py --all --restore  # 되돌리기

## 왜 자동으로 갈라도 되나

2026-08-27 실측 — `edit` 화소의 **51.4 %가 1(녹조 없음)** 이고, 그 대부분이 육지다.
전 캡처를 사람이 다시 칠하는 것은 비현실적이라 **기계가 먼저 갈라 두고 사람은
확인·수정만** 한다. 규칙은 `ai_prefill` 이 육지를 찾던 것과 같다.

    육지  = edit 1  ∧  NDCI > 임계          ← 수식은 "녹조"라는데 사람이 아니라 한 곳
    물    = edit 1  ∧  NDCI ≤ 임계          ← 수식도 사람도 "녹조 아님" — 정반사·그림자

식생은 RedEdge 반사가 커서 NDCI 가 높다. 그래서 「수식은 녹조라는데 사람이 지웠다」
가 곧 육지다. 반대로 물 위 정반사·그림자는 NDCI 가 낮은 채로 사람이 지운 것이라
임계 아래에 남는다.

⚠ 완벽하지 않다 — 물 위의 밝은 오탐 중 NDCI 가 높은 것은 육지로 넘어간다.
  그래서 **초안**이고, 라벨링 앱에서 사람이 확인한다. `--dry` 로 비율을 먼저 본다.

## 되돌리기

바꾸기 전 `_edit.premig.npy` 를 한 번 떠 둔다. `--restore` 는 그걸 되돌리고
`label.npy` 도 다시 만든다. 여러 번 돌려도 결과가 같다 (백업은 처음 한 번만).
"""
from __future__ import annotations

import argparse
import glob
import json
import os

import numpy as np

from greenalgae.learn import codes

ROOTS = ("dataset", "dataset_archive", "dataset_pending")
BAK = "_edit.premig.npy"


def ndci(x):
    """반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI. webapp._ndci · relabel.ndci 와 같은 식."""
    R, RE = x[2].astype(np.float32), x[3].astype(np.float32)
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def thresh_of(date_dir, default=-0.03):
    try:
        m = json.load(open(codes.meta_path(date_dir), encoding="utf-8"))
        return float(m.get("brush", {}).get("threshold", default))
    except Exception:
        return default


def one(x_path, thresh, apply_it):
    """캡처 하나. 반환 (바뀐 화소, edit1 화소)."""
    st = x_path[: -len("_x.npy")]
    ep = st + "_edit.npy"
    if not os.path.exists(ep):
        return 0, 0
    edit = np.load(ep).astype(np.uint8)
    n1 = int((edit == codes.EDIT_WATER).sum())
    if not n1:
        return 0, 0

    land = (edit == codes.EDIT_WATER) & (ndci(np.load(x_path).astype(np.float32)) > thresh)
    n = int(land.sum())
    if not (apply_it and n):
        return n, n1

    bak = st + BAK
    if not os.path.exists(bak):          # 백업은 처음 한 번만 — 여러 번 돌려도 원본이 남는다
        np.save(bak, edit)
    edit[land] = codes.EDIT_LAND
    np.save(ep, edit)

    valid = np.load(st + "_valid.npy").astype(bool)
    label = (ndci(np.load(x_path).astype(np.float32)) > thresh).astype(np.uint8)
    codes.apply_edit(label, edit)
    label[~valid] = codes.IGNORE
    codes.check(label, edit, valid)      # 무효 화소는 검사에서 뺀다 (codes.check 머리말)
    np.save(st + "_label.npy", label)
    return n, n1


def restore(x_path, thresh):
    st = x_path[: -len("_x.npy")]
    bak = st + BAK
    if not os.path.exists(bak):
        return False
    edit = np.load(bak).astype(np.uint8)
    np.save(st + "_edit.npy", edit)
    valid = np.load(st + "_valid.npy").astype(bool)
    label = (ndci(np.load(x_path).astype(np.float32)) > thresh).astype(np.uint8)
    codes.apply_edit(label, edit)
    label[~valid] = codes.IGNORE
    np.save(st + "_label.npy", label)
    os.remove(bak)
    return True


def date_dirs(dates):
    out = []
    for r in ROOTS:
        for p in sorted(glob.glob(os.path.join(r, "*"))):
            d = os.path.basename(p)
            if len(d) == 8 and d.isdigit() and (not dates or d in dates):
                out.append(p)
    return out


def main():
    ap = argparse.ArgumentParser(description="edit 1(녹조 없음) → 육지(4) 분리")
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 --all)")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--apply", action="store_true", help="실제로 바꾼다 (기본은 미리보기)")
    ap.add_argument("--restore", action="store_true", help="_edit.premig.npy 로 되돌린다")
    ap.add_argument("--thresh", type=float, default=None,
                    help="NDCI 임계 (기본: 촬영일 _meta.json 값)")
    a = ap.parse_args()
    if not a.dates and not a.all:
        ap.error("촬영일을 주거나 --all")

    tot_n = tot_1 = tot_cap = 0
    for p in date_dirs(set(a.dates)):
        th = a.thresh if a.thresh is not None else thresh_of(p)
        xs = sorted(glob.glob(os.path.join(p, "IMG_*_x.npy")))
        dn = d1 = dc = 0
        for x in xs:
            if a.restore:
                dc += 1 if restore(x, th) else 0
                continue
            n, n1 = one(x, th, a.apply)
            dn += n
            d1 += n1
            dc += 1 if n else 0
        if a.restore:
            print("%s  되돌림 %d캡처" % (os.path.basename(p), dc))
            tot_cap += dc
            continue
        pct = dn / d1 * 100 if d1 else 0
        print("%-10s τ=%+.3f  edit1 %11d → 육지 %11d (%5.1f%%)  캡처 %d/%d"
              % (os.path.basename(p), th, d1, dn, pct, dc, len(xs)))
        tot_n += dn
        tot_1 += d1
        tot_cap += dc
        if a.apply and dc:
            codes.stamp_schema(p)

    if a.restore:
        print("\n합계 되돌림 %d캡처" % tot_cap)
    else:
        pct = tot_n / tot_1 * 100 if tot_1 else 0
        print("\n합계  edit1 %d 화소 중 육지 %d (%.1f%%) · 캡처 %d"
              % (tot_1, tot_n, pct, tot_cap))
        if not a.apply:
            print("미리보기였다. 실제로 바꾸려면 --apply")


if __name__ == "__main__":
    main()
