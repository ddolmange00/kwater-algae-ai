# -*- coding: utf-8 -*-
"""학습 모델을 All.tif 에 다시 돌려 **원본 해상도** 확률맵을 baseline24 에 저장한다.

    python src/analysis/model_fullres.py --arch unet            # 24일
    python src/analysis/model_fullres.py --arch unet 20220831   # 하루만
    python src/analysis/model_fullres.py --ckpt runs/base_6ch/best.pt --tag new

왜 다시 도나
------------
official_vs_model.py 는 추론은 원본으로 하고 **저장할 때 1/5 로 축소**했다(시각화용).
검수 도구에서 확대하면 흐려지는 이유가 그것이다. 여기서는 확률맵을 원본 격자로 저장한다.

출력  data/03_derived/baseline24/<촬영일>/
        model.f16 / model_att.f16 / model_new.f16     원본 해상도 확률 (float16)
        model_full.png ...                            원본 해상도 이진 판정
"""

import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

import warnings
warnings.filterwarnings("ignore")
Image.MAX_IMAGE_PIXELS = None

from _paths import DERIVED, RAW, ROOT  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import compare_three_methods as C  # noqa: E402
import official_vs_model as O  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
KEY = {"unet": "model", "attunet": "model_att"}


def run(date, arch, ckpt, key, device="cuda"):
    from models import load_model

    a, gsd = C.load_alltif(date)                     # 원본 해상도
    ga, ow = C.load_official(date, a.shape[1:])
    fin = np.all(np.isfinite(a), axis=0)
    water = (ow & fin) if ow is not None else ((C.ndwi_of(a) > 0) & fin)

    if ckpt:
        model, targs, ck = O.load_new_ckpt(ckpt, device)
        prob = O.new_model_prob(a, fin, model, targs.get("channels", 6), device)
        tau = 0.5
    else:
        lm = load_model(arch, "best", device=device)
        fmed, _ = C.frame_band_median(date)
        amed = np.array([np.nanmedian(a[i][water]) for i in range(5)])
        gain = amed / fmed if fmed is not None else np.ones(5)
        prob = C.model_prob(a / gain[:, None, None], lm, device=device)
        tau = lm.tau

    m = algae_rule.clean(prob > tau, water)
    d = os.path.join(BASE, date)
    os.makedirs(d, exist_ok=True)
    np.asarray(prob, np.float16).tofile(os.path.join(d, f"{key}.f16"))
    Image.fromarray((m.astype(np.uint8) * 255)).save(
        os.path.join(d, f"{key}_full.png"), optimize=True)

    p = os.path.join(d, "meta.json")
    meta = json.load(open(p, encoding="utf-8"))
    meta.setdefault("모델_원본해상도", {})[key] = {
        "tau": tau, "물대비 판정%": round(float(m[water].mean() * 100), 3),
        "확률 중앙": round(float(np.median(prob[water])), 4),
        "격자": [int(prob.shape[0]), int(prob.shape[1])]}
    json.dump(meta, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return meta["모델_원본해상도"][key]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    ap.add_argument("--arch", default="unet", choices=["unet", "attunet"])
    ap.add_argument("--ckpt", default=None)
    ap.add_argument("--tag", default=None)
    ap.add_argument("--device", default="cuda")
    a_ = ap.parse_args()

    key = a_.tag and f"model_{a_.tag}" or KEY[a_.arch]
    dates = a_.dates or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))
    import time
    t0 = time.time()
    for i, d in enumerate(dates, 1):
        s = time.time()
        try:
            r = run(d, a_.arch, a_.ckpt, key, a_.device)
        except Exception as e:
            print(f"[{i}/{len(dates)}] {d} 실패: {type(e).__name__}: {e}", flush=True)
            continue
        print(f"[{i}/{len(dates)}] {d}  판정 {r['물대비 판정%']:.2f}%  "
              f"격자 {r['격자'][1]}x{r['격자'][0]}  {time.time()-s:.0f}초", flush=True)
    print(f"\n완료 · 총 {(time.time()-t0)/60:.1f}분 → {BASE} ({key})")


if __name__ == "__main__":
    main()
