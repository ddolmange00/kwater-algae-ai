# -*- coding: utf-8 -*-
"""라벨링 에러 의심 캡처 탐지.

원리: 독립적으로 학습된 두 모델이 **서로는 일치**하는데 **정답과만 둘 다 어긋나면**
정답(라벨) 쪽이 이상할 가능성이 높다. 모델 문제라면 두 모델이 제각각 틀린다.

    python greenalgae/learn/find_label_issues.py --data ./dataset --runs runs --report report

분류:
    over_label  : 라벨엔 녹조가 있는데 두 모델 다 아니라고 함 (FN 지배)
                  → -0.03 임계가 만든 과한 라벨 또는 edit 미수정 의심
    miss_label  : 두 모델 다 녹조라는데 라벨엔 없음 (FP 지배)
                  → 라벨 누락(덜 칠함) 의심
산출: report/label_suspects.csv (의심도 순) + 날짜별 집계 출력
"""
import argparse
import csv
import os
import sys
from collections import Counter, defaultdict

import numpy as np
import torch

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from eval_all import load_run, predict   # noqa: E402

IGNORE = 255


def iou(a, b, m):
    inter = int((a & b & m).sum())
    union = int(((a | b) & m).sum())
    return inter / max(union, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--report", default="report")
    ap.add_argument("--gt-iou-max", type=float, default=0.45,
                    help="두 모델 모두 정답 IoU 가 이보다 낮은 캡처만 검사")
    ap.add_argument("--agree-min", type=float, default=0.60,
                    help="모델끼리 IoU 가 이 이상이면 라벨 의심")
    a = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    runs = {x: load_run(a.runs, x, dev) for x in ["unet", "attunet"]}

    rows = list(csv.DictReader(open(os.path.join(a.report, "metrics_per_capture.csv"),
                                    encoding="utf-8")))
    per = defaultdict(dict)
    for r in rows:
        per[(r["date"], r["capture"], r["split"])][r["arch"]] = float(r["iou"])
    cands = [(d, c, sp, v["unet"], v["attunet"]) for (d, c, sp), v in per.items()
             if len(v) == 2 and max(v.values()) < a.gt_iou_max]
    print(f"검사 대상: 정답 IoU<{a.gt_iou_max} 인 캡처 {len(cands)}개 (전체 {len(per)}개 중)")

    suspects = []
    for i, (d, c, sp, ui, ai) in enumerate(sorted(cands)):
        stem = os.path.join(a.data, d, c)
        x = np.load(stem + "_x.npy").astype(np.float32)
        lab = np.load(stem + "_label.npy")
        m = np.load(stem + "_valid.npy").astype(bool) & (lab != IGNORE)
        gt = lab == 1
        pu = predict(runs["unet"], x, dev) > runs["unet"]["tau"]
        pa = predict(runs["attunet"], x, dev) > runs["attunet"]["tau"]
        agree = iou(pu, pa, m)
        if agree < a.agree_min:
            continue                              # 모델끼리도 다르다 → 라벨 탓 아님
        both = pu & pa
        fn = int((gt & ~both & m).sum())          # 라벨엔 있는데 모델들은 없다고
        fp = int((~gt & both & m).sum())          # 모델들은 있다는데 라벨엔 없다고
        kind = "over_label" if fn >= fp else "miss_label"
        # 의심도: 모델 일치도 × (정답과의 괴리)
        score = agree * (1 - max(ui, ai))
        suspects.append(dict(date=d, split=sp, capture=c, kind=kind,
                             model_agree=round(agree, 4),
                             unet_iou=round(ui, 4), attunet_iou=round(ai, 4),
                             fn_px=fn, fp_px=fp, suspect_score=round(score, 4)))
        if (i + 1) % 50 == 0:
            print(f"  {i + 1}/{len(cands)}", flush=True)

    suspects.sort(key=lambda r: -r["suspect_score"])
    out = os.path.join(a.report, "label_suspects.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(suspects[0].keys()) if suspects else
                           ["date", "split", "capture", "kind"])
        w.writeheader(); w.writerows(suspects)

    print(f"\n라벨 의심 캡처 {len(suspects)}개 → {out}")
    print("\n날짜별 집계 (over=과한 라벨 · miss=라벨 누락):")
    cnt = Counter((r["date"], r["kind"]) for r in suspects)
    for d in sorted({r["date"] for r in suspects}):
        o, mi = cnt.get((d, "over_label"), 0), cnt.get((d, "miss_label"), 0)
        sp = next(r["split"] for r in suspects if r["date"] == d)
        print(f"  {d} ({sp:4}): 의심 {o + mi:3}개  (over {o} / miss {mi})")
    print("\n상위 15개:")
    print(f"{'date':10} {'capture':10} {'kind':10} {'agree':>6} {'uIoU':>6} {'aIoU':>6}")
    for r in suspects[:15]:
        print(f"{r['date']:10} {r['capture']:10} {r['kind']:10} "
              f"{r['model_agree']:6.3f} {r['unet_iou']:6.3f} {r['attunet_iou']:6.3f}")


if __name__ == "__main__":
    main()
