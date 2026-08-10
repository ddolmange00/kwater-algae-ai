# -*- coding: utf-8 -*-
"""★ 핵심 검증 — 정사영상에 모델을 돌려 녹조 분포도를 그리고, K-water 것과 비교한다.

    # 우리 ODM 정사영상에 추론 (핵심)
    python src/scripts/infer_ortho.py --ckpt runs/tiles/best.pt --source odm --dates 20230907

    # K-water All.tif 에 추론 (대조군 — 도메인 차이가 얼마나 손해인지)
    python src/scripts/infer_ortho.py --ckpt runs/tiles/best.pt --source all --dates 20230907

    # 전 촬영일
    python src/scripts/infer_ortho.py --ckpt runs/tiles/best.pt --source odm --all

왜 이게 핵심인가 (owner 발화)
----------------------------
> "ODM으로 정사영상 만들고 나서 여기다가 학습 모델 돌릴 수 있을지가 제일 핵심이야.
>  그게 안되면 다 소용없어. 이 ODM결과물 안에다가 녹조 분포도 새로 그려주면
>  학습모델이 산출한 녹조 분포도를 제일 all tif스럽게 만들어 준다는거를 보여주는거니까."

= **K-water 자료 없이 raw 사진만으로 같은 수준의 분포도를 만드는가.**

넘어야 할 기준선 (실측)
----------------------
| 방법 | 심각구역 IoU |
|---|---|
| 물가 3칸만 찍기 | 0.115  ← 이보다 못하면 무의미 |
| **규칙(NDCI 지표)으로 재현** | **0.409~0.444**  ← **모델이 넘어야 하는 선** |
| 우리 모델 | ? |

규칙을 못 넘으면 "AI 를 왜 쓰나"에 답할 수 없다.

정답 정의
--------
K-water `greenalgae.tif` 에 `make_tiles.scene_label` 과 **같은 규약**을 적용한 것:
9.2m 격자 · 물화소 평균 · 컷 = max(그날 P90, 10.0).
우리 ODM 산출물은 K-water 격자와 약 2m 어긋나므로(12일 실측 중앙 2.4m)
정답을 **K-water 격자에서 만들고 우리 격자로 재투영**해 비교한다.
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJ, "src", "scripts"))
import make_tiles as mt                                    # noqa: E402  규약 재사용

RAW = os.path.join(PROJ, "data", "01_raw")
ODM = os.path.join(PROJ, "data", "03_derived", "ortho_odm")
OUT = os.path.join(PROJ, "data", "03_derived", "pred_ortho")

TILE, STRIDE = mt.TILE, 256          # 겹쳐 추론하고 평균 — 타일 경계 이음매를 없앤다
NODATA = mt.NODATA


# ── 입력 만들기 ────────────────────────────────────────────────────────────
def open_source(date, source):
    """(경로, 밴드 인덱스 5개) — 소스마다 밴드 순서가 다르다.

        All.tif  1 Blue · 2 Green · 3 Red · 4 RedEdge · 5 NIR
        ODM      1 Red  · 2 Green · 3 Blue · 4 NIR    · 5 RedEdge  (+6 alpha)
    """
    if source == "all":
        return mt.anal(date, "All.tif"), [1, 2, 3, 4, 5]
    p = os.path.join(ODM, f"{date}_odm.tif")
    return p, [3, 2, 1, 5, 4]        # → Blue,Green,Red,RedEdge,NIR 순으로 맞춘다


def water_mask(path, bands, shape):
    """물마스크 = NDWI(Green,NIR) > 0. 소스 자체에서 계산한다.

    K-water `ndwi_b.tif` 를 쓰면 우리 ODM 격자와 어긋나므로 쓰지 않는다.
    """
    with rasterio.open(path) as s:
        g = s.read(bands[1]).astype(np.float32)
        n = s.read(bands[4]).astype(np.float32)
        alpha = s.read(s.count).astype(np.float32) if s.count >= 6 else None
    d = g + n
    nd = np.where(np.abs(d) > 1e-9, (g - n) / np.where(d == 0, 1, d), -1.0)
    m = (nd > 0) & np.isfinite(g) & (g != NODATA)
    if alpha is not None:
        m &= alpha > 0
    return m


def scene_percentiles(path, bands, water):
    """장면 물화소 p2~p98 — make_tiles 와 같은 정규화 기준."""
    q = np.zeros((5, 2), np.float32)
    sub = water[::2, ::2]
    with rasterio.open(path) as s:
        for i, b in enumerate(bands):
            a = s.read(b)[::2, ::2]
            v = a[sub]
            v = v[np.isfinite(v) & (v != NODATA)]
            q[i] = np.percentile(v, [mt.PCT_LO, mt.PCT_HI]) if v.size else (0.0, 1.0)
            del a, v
    return q


def infer(path, bands, water, q, model, dev, bs=8):
    """겹쳐 자른 타일을 추론하고 평균해 확률 지도를 만든다."""
    import torch
    with rasterio.open(path) as s:
        H, W = s.height, s.width
        prof = s.profile
        tr, crs = s.transform, s.crs
    prob = np.zeros((H, W), np.float32)
    cnt = np.zeros((H, W), np.float32)

    ys = list(range(0, max(H - TILE, 0) + 1, STRIDE)) or [0]
    xs = list(range(0, max(W - TILE, 0) + 1, STRIDE)) or [0]
    if H >= TILE and ys[-1] != H - TILE:
        ys.append(H - TILE)
    if W >= TILE and xs[-1] != W - TILE:
        xs.append(W - TILE)
    boxes = [(y, x) for y in ys for x in xs
             if water[y:y + TILE, x:x + TILE].mean() >= 0.05]   # 물이 거의 없는 타일은 건너뜀

    src = rasterio.open(path)
    t0 = time.time()
    for k in range(0, len(boxes), bs):
        chunk = boxes[k:k + bs]
        raw = np.zeros((len(chunk), 5, TILE, TILE), np.float32)
        for i, (y, x) in enumerate(chunk):
            win = rasterio.windows.Window(x, y, TILE, TILE)
            for bi, b in enumerate(bands):
                raw[i, bi] = src.read(b, window=win, boundless=True, fill_value=0.0)
        xin, _ = mt.to_channels(raw, q)
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16,
                                             enabled=dev.type == "cuda"):
            p = torch.sigmoid(model(torch.from_numpy(xin.astype(np.float32)).to(dev)
                                    ).squeeze(1)).float().cpu().numpy()
        for i, (y, x) in enumerate(chunk):
            prob[y:y + TILE, x:x + TILE] += p[i]
            cnt[y:y + TILE, x:x + TILE] += 1
        if (k // bs) % 20 == 0:
            el = time.time() - t0
            print(f"    타일 {min(k+bs,len(boxes))}/{len(boxes)}  {el:.0f}s", flush=True)
    src.close()
    prob = np.divide(prob, cnt, out=np.zeros_like(prob), where=cnt > 0)
    prob[~water] = 0.0
    return prob, prof, tr, crs, len(boxes)


# ── 정답 (K-water 격자에서 만들어 우리 격자로 옮긴다) ──────────────────────
def truth_on(date, dst_shape, dst_tr, dst_crs):
    with rasterio.open(mt.anal(date, "greenalgae.tif")) as sg:
        ga = np.nan_to_num(sg.read(1).astype(np.float32))
        gt, gc = sg.transform, sg.crs
    with rasterio.open(mt.anal(date, "ndwi_b.tif")) as sw:
        wt = sw.read(1) > mt.WATER_DN
    lab, info = mt.scene_label(ga, wt)                 # 같은 규약 (9.2m 격자 · max(P90,10))
    out = np.full(dst_shape, mt.IGNORE, np.uint8)
    reproject(lab, out, src_transform=gt, src_crs=gc,
              dst_transform=dst_tr, dst_crs=dst_crs,
              resampling=Resampling.nearest, src_nodata=mt.IGNORE, dst_nodata=mt.IGNORE)
    return out, info


def scores(pred, truth):
    m = truth != mt.IGNORE
    t = (truth == 1) & m
    p = pred & m
    tp = int((p & t).sum()); fp = int((p & ~t & m).sum()); fn = int((~p & t).sum())
    return {"iou": tp / max(tp + fp + fn, 1), "recall": tp / max(tp + fn, 1),
            "precision": tp / max(tp + fp, 1),
            "pred_rate": float(p.sum()) / max(int(m.sum()), 1),
            "truth_rate": float(t.sum()) / max(int(m.sum()), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--source", choices=["odm", "all"], default="odm")
    ap.add_argument("--dates", nargs="+")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--thr", type=float, default=0.5)
    ap.add_argument("--bs", type=int, default=8)
    a = ap.parse_args()

    import torch
    import segmentation_models_pytorch as smp

    dates = a.dates or sorted(d for d in os.listdir(RAW)
                              if os.path.isdir(mt.anal(d, "")) and
                              os.path.exists(mt.anal(d, "greenalgae.tif")))
    if a.source == "odm":
        dates = [d for d in dates if os.path.exists(os.path.join(ODM, f"{d}_odm.tif"))]

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(a.ckpt, map_location=dev, weights_only=False)
    ch = ck.get("args", {}).get("channels", mt.C)
    model = smp.Unet("resnet34", encoder_weights=None, in_channels=ch, classes=1).to(dev)
    model.load_state_dict(ck["model"]); model.eval()
    print(f"모델 {a.ckpt} · {ch}채널 · val IoU {ck.get('best', float('nan')):.4f} · {dev}")
    print(f"소스 {a.source} · 촬영일 {len(dates)}일 · 임계 {a.thr}\n")

    os.makedirs(OUT, exist_ok=True)
    rows = []
    for d in dates:
        path, bands = open_source(d, a.source)
        if not os.path.exists(path):
            print(f"  [없음] {d} ({a.source})")
            continue
        print(f"■ {d} ({a.source})")
        water = water_mask(path, bands, None)
        q = scene_percentiles(path, bands, water)
        prob, prof, tr, crs, ntile = infer(path, bands, water, q, model, dev, a.bs)
        pred = prob >= a.thr

        truth, tinfo = truth_on(d, prob.shape, tr, crs)
        s = scores(pred, truth)
        s.update(date=d, source=a.source, tiles=ntile, cut=tinfo["cut"])
        rows.append(s)
        print(f"    IoU {s['iou']:.4f} · Recall {s['recall']:.4f} · Prec {s['precision']:.4f}"
              f" · 예측 {s['pred_rate']*100:.1f}% vs 정답 {s['truth_rate']*100:.1f}%")

        prof.update(count=1, dtype="float32", compress="deflate", nodata=None)
        for k in ("photometric", "interleave"):
            prof.pop(k, None)
        op = os.path.join(OUT, f"{d}_{a.source}_prob.tif")
        with rasterio.open(op, "w", **prof) as dst:
            dst.write(prob.astype(np.float32), 1)
        print(f"    → {op}")

    if rows:
        mp = os.path.join(OUT, f"scores_{a.source}.json")
        json.dump(rows, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\n" + "=" * 62)
        print(f"{'촬영일':<10}{'IoU':>8}{'Recall':>9}{'Prec':>8}{'타일':>7}")
        print("-" * 62)
        for r in rows:
            print(f"{r['date']:<10}{r['iou']:>8.4f}{r['recall']:>9.4f}"
                  f"{r['precision']:>8.4f}{r['tiles']:>7}")
        print("-" * 62)
        mi = float(np.mean([r["iou"] for r in rows]))
        print(f"{'평균':<10}{mi:>8.4f}"
              f"{np.mean([r['recall'] for r in rows]):>9.4f}"
              f"{np.mean([r['precision'] for r in rows]):>8.4f}")
        print()
        print("【 기준선 대비 】")
        print(f"  물가만 찍기      0.115   {'✅ 넘음' if mi > 0.115 else '❌ 못 넘음'}")
        print(f"  규칙(NDCI) 재현  0.409~0.444   "
              f"{'✅ 넘음' if mi > 0.444 else ('△ 사이' if mi > 0.409 else '❌ 못 넘음')}")
        print(f"\n  {mp}")


if __name__ == "__main__":
    main()
