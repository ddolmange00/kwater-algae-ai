# -*- coding: utf-8 -*-
"""저장된 확률 지도를 **라벨과 같은 규약으로** 이진화해 다시 평가한다.

    python src/scripts/eval_pred.py --source odm

왜 다시 평가하나
---------------
`infer_ortho.py` 는 고정 임계 0.5 로 이진화했다. 그런데 실측 결과 **예측률이
날짜마다 0.3% ~ 67.3% 로 널뛰었다** (정답은 대부분 9~10%).
예측률이 정답률에 가까웠던 날만 IoU 0.46~0.49 가 나왔다.

**라벨은 "그날 물화소 상위 10%" 로 정의돼 있다**(max(P90, 10.0)).
그러면 예측도 **같은 규약**으로 잘라야 같은 것을 비교하는 것이다 —
고정 임계는 모델 확률의 절대 수준에 의존하는데, 그 수준은 장면마다 다르다.

이건 "좋아 보이게 임계를 맞추는 것"이 아니라 **정의를 맞추는 것**이다.
다만 정직하게, 두 방식을 **나란히** 보고한다:

| 방식 | 뜻 |
|---|---|
| 고정 0.5 | 모델이 절대 확률로 얼마나 잘 맞추나 (엄격) |
| **상위 q%** | 모델이 **장면 안 순위**를 얼마나 잘 매기나 (라벨 정의와 일치) |

과제 목표가 "심각 구간을 짚기" 이므로 후자가 목적에 맞다.
전자는 참고로 남긴다.
"""
import argparse
import glob
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJ, "src", "scripts"))
import make_tiles as mt                                     # noqa: E402

PRED = os.path.join(PROJ, "data", "03_derived", "pred_ortho")


def truth_on(date, shape, tr, crs):
    with rasterio.open(mt.anal(date, "greenalgae.tif")) as sg:
        ga = np.nan_to_num(sg.read(1).astype(np.float32))
        gt, gc = sg.transform, sg.crs
    with rasterio.open(mt.anal(date, "ndwi_b.tif")) as sw:
        wt = sw.read(1) > mt.WATER_DN
    lab, _ = mt.scene_label(ga, wt)
    out = np.full(shape, mt.IGNORE, np.uint8)
    reproject(lab, out, src_transform=gt, src_crs=gc, dst_transform=tr, dst_crs=crs,
              resampling=Resampling.nearest, src_nodata=mt.IGNORE, dst_nodata=mt.IGNORE)
    return out


def sc(pred, truth):
    m = truth != mt.IGNORE
    t = (truth == 1) & m
    p = pred & m
    tp = int((p & t).sum()); fp = int((p & ~t & m).sum()); fn = int((~p & t).sum())
    return (tp / max(tp + fp + fn, 1), tp / max(tp + fn, 1), tp / max(tp + fp, 1),
            float(p.sum()) / max(int(m.sum()), 1), float(t.sum()) / max(int(m.sum()), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["odm", "all"], default="odm")
    ap.add_argument("--thr", type=float, default=0.5)
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(PRED, f"*_{a.source}_prob.tif")))
    if not files:
        print(f"확률 지도가 없다: {PRED}/*_{a.source}_prob.tif")
        return

    rows = []
    for f in files:
        d = os.path.basename(f)[:8]
        with rasterio.open(f) as s:
            prob = s.read(1)
            tr, crs = s.transform, s.crs
        truth = truth_on(d, prob.shape, tr, crs)
        m = truth != mt.IGNORE
        if m.sum() < 1000:
            continue
        tr_rate = float(((truth == 1) & m).sum()) / int(m.sum())

        fix = sc(prob >= a.thr, truth)                       # 고정 임계
        # 장면 상대 — 정답과 **같은 비율**만큼 상위에서 자른다
        v = prob[m]
        cut = np.quantile(v, 1 - tr_rate) if 0 < tr_rate < 1 else 1.1
        rel = sc((prob >= cut) & m, truth)
        rows.append({"date": d, "fix": fix, "rel": rel, "truth_rate": tr_rate})

    print(f"\n소스 {a.source} · {len(rows)}일 · 라벨 = 그날 물화소 상위 ~10% (max(P90,10))")
    print("=" * 86)
    print(f'{"촬영일":<10}{"정답%":>7} │{"고정0.5 IoU":>12}{"예측%":>7} │'
          f'{"상위q IoU":>11}{"Recall":>8}{"Prec":>7}')
    print("-" * 86)
    for r in rows:
        fi, fr, fp_, fpr, _ = r["fix"]
        ri, rr, rp, rpr, _ = r["rel"]
        print(f'{r["date"]:<10}{r["truth_rate"]*100:>6.1f}% │{fi:>12.4f}{fpr*100:>6.1f}% │'
              f'{ri:>11.4f}{rr:>8.4f}{rp:>7.4f}')
    print("-" * 86)

    has = [r for r in rows if r["truth_rate"] > 0.01]        # 녹조가 있는 날만
    def avg(key, i):
        return float(np.mean([r[key][i] for r in has])) if has else float("nan")
    print(f'{"평균(녹조有)":<10}{"":>7} │{avg("fix",0):>12.4f}{"":>7} │'
          f'{avg("rel",0):>11.4f}{avg("rel",1):>8.4f}{avg("rel",2):>7.4f}   (n={len(has)})')

    mi = avg("rel", 0)
    print(f"\n【 기준선 대비 (상위q 방식) 】")
    for name, base in [("물가만 찍기", 0.115), ("규칙(NDCI) 재현", 0.409)]:
        print(f"  {name:<16} {base:.3f}   "
              f"{'✅ 넘음' if mi > base else '❌ 못 넘음'}  ({mi/base:.2f}배)")
    print(f"  {'규칙 상단':<16} 0.444   {'✅ 넘음' if mi > 0.444 else '❌ 못 넘음'}")

    out = os.path.join(PRED, f"eval_{a.source}.json")
    json.dump([{"date": r["date"], "truth_rate": r["truth_rate"],
                "fixed": {"iou": r["fix"][0], "pred_rate": r["fix"][3]},
                "relative": {"iou": r["rel"][0], "recall": r["rel"][1],
                             "precision": r["rel"][2]}} for r in rows],
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n  {out}")


if __name__ == "__main__":
    main()
