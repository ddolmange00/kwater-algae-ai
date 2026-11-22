# -*- coding: utf-8 -*-
"""이미 있는 `edit.npy` 는 그대로 두고, `label.npy` 만 **현재 판정 기준**으로 다시 만든다.

    python tools/rebuild_labels.py            # 전 촬영일
    python tools/rebuild_labels.py 20220831   # 특정 촬영일만
    python tools/rebuild_labels.py --dry      # 계획·영향만 출력

왜 필요한가
-----------
라벨은 **저장할 때마다 새로 계산되는 산출물**이다.

    label = algae_rule.algae_mask(NDCI, region, 임계)  +  edit 덮어쓰기

팀이 만들어 둔 `label.npy` 는 촬영일마다 **제각각인 옛 임계**로 만들어졌다
(역산 결과 상위 1.1% ~ 57.1%, 50배 차이 — 문서/기획/03_라벨링/현행_라벨링도구/라벨링_임계기준.md §3).
2026-08-09 에 기준을 분위수(상위 5% = 녹조 / 하위 85% = 없음 / 사이 10% = 제외)로
통일했으므로, **다시 열어 저장하지 않은 프레임은 옛 기준 라벨이 그대로 남아 있다.**

이 스크립트가 그 간극을 메운다.

    보존하는 것 : edit.npy (사람이 칠한 육지·오탐·제외·녹조)  ← 진짜 자산
    다시 만드는 것 : label.npy (자동 판정 부분)               ← 산출물

되돌리기
--------
원본 zip 이 프로젝트 루트에 남아 있다. `import_label_zips.py` → `restore_labels.py` 로
언제든 원래 label 을 되돌릴 수 있다.
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webapp as W                                   # noqa: E402  판정 로직 SSOT

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
W.ROOT = os.path.join(PROJ, "data", "02_interim")


def rebuild_date(date, dry=False):
    d = os.path.join(W.ROOT, date)
    if not os.path.isdir(d):
        return None
    edits = sorted(f for f in os.listdir(d) if f.endswith("_edit.npy"))
    if not edits:
        return None

    meta = W._read_meta(date)
    br = meta.get("brush", {})
    thr = br.get("threshold")
    if thr is None:
        print(f"  [건너뜀] {date}: _meta.json 에 임계가 없다 "
              f"(preprocess.py {date} --meta-only 를 먼저 실행)")
        return None

    n = 0
    before = {"algae": 0, "ig": 0, "tot": 0}
    after = {"algae": 0, "ig": 0, "tot": 0}
    for f in edits:
        cid = f[4:8]
        st = os.path.join(d, f"IMG_{cid}")
        if not os.path.exists(st + "_x.npy"):
            continue
        edit = np.load(st + "_edit.npy").astype(np.uint8)

        if os.path.exists(st + "_label.npy"):
            old = np.load(st + "_label.npy")
            before["algae"] += int((old == 1).sum())
            before["ig"] += int((old == 255).sum())
            before["tot"] += old.size

        if dry:
            n += 1
            continue

        W.save_capture(date, cid, edit, thr)          # ← 앱과 같은 로직으로 재생성
        new = np.load(st + "_label.npy")
        after["algae"] += int((new == 1).sum())
        after["ig"] += int((new == 255).sum())
        after["tot"] += new.size
        n += 1

    return n, thr, before, after


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 전부)")
    ap.add_argument("--dry", action="store_true", help="다시 만들지 않고 대상만 센다")
    a = ap.parse_args()

    dates = a.dates or sorted(x for x in os.listdir(W.ROOT)
                              if os.path.isdir(os.path.join(W.ROOT, x)))
    print(f"{'촬영일':<10}{'프레임':>7}{'임계':>10}{'녹조% 전→후':>18}{'제외% 전→후':>18}")
    print("-" * 65)
    tot = 0
    for d in dates:
        r = rebuild_date(d, a.dry)
        if not r:
            continue
        n, thr, b, af = r
        tot += n
        if a.dry:
            print(f"{d:<10}{n:>7}{thr:>+10.4f}{'(dry)':>18}{'':>18}")
        else:
            pb = 100 * b["algae"] / max(b["tot"], 1)
            pa = 100 * af["algae"] / max(af["tot"], 1)
            ib = 100 * b["ig"] / max(b["tot"], 1)
            ia = 100 * af["ig"] / max(af["tot"], 1)
            print(f"{d:<10}{n:>7}{thr:>+10.4f}"
                  f"{f'{pb:.2f} → {pa:.2f}':>18}{f'{ib:.2f} → {ia:.2f}':>18}")
    print("-" * 65)
    print(f"{'합계':<10}{tot:>7} 프레임")
    if a.dry:
        print("(--dry 였다. 아무것도 쓰지 않았다)")


if __name__ == "__main__":
    main()
