# -*- coding: utf-8 -*-
"""K 불확실성 → 판정 민감도. 변환본 프레임을 서비스 리더(v1)로 읽고, RedEdge 이득과 전체 규모를
바꿔 가며 서비스 판정 함수(Model.prob / Model.wet, 규칙식 NDCI>−0.03)의 녹조 비율을 잰다.

물에서 K 를 맞추지 않는다 — 여기서는 K 가 틀렸을 때 결과가 얼마나 움직이는지만 본다.

    python src/sequoia/sweep_k.py <변환 루트> <YYYYMMDD> --out <json> [--every 6]
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TEAM = os.environ.get("ALGAE_TEAM_ROOT", os.path.join(ROOT, ".worktrees", "team-final"))
sys.path.insert(0, TEAM)

RE_GAINS = [0.90, 0.95, 1.00, 1.05, 1.10]
SCALES = [0.5, 0.7, 1.0, 1.4, 2.0]


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("date")
    ap.add_argument("--out", required=True)
    ap.add_argument("--every", type=int, default=6)
    ap.add_argument("--ckpt", default=os.path.join(TEAM, "runs", "unet-s42", "best.pt"))
    a = ap.parse_args()
    from greenalgae.reflect.v1 import Reflectance
    from greenalgae.detect.infer import Model
    m = Model(ckpt=a.ckpt, cache=False)
    R = Reflectance(a.date, a.raw, cache_dir=os.path.join(os.path.dirname(a.out), "_v1cache"))
    keys = list(R.index)[:: a.every]
    acc = {}
    for i, k in enumerate(keys):
        x = R.read(k)
        x = np.stack([x[b] for b in ["Blue", "Green", "Red", "RedEdge", "NIR"]]) if isinstance(x, dict) \
            else np.asarray(x, np.float32)
        v = np.isfinite(x).all(0) & (x.min(0) > 0)
        if v.sum() < 1000:
            continue
        for g in RE_GAINS:
            for s in SCALES:
                if g != 1.0 and s != 1.0:
                    continue                                  # 한 축씩만 흔든다
                y = x.copy()
                y[3] *= g
                y *= s
                # Blue 는 변환기가 다른 밴드로 예측한 것이다 — 규모를 바꾸면 같이 바뀐다(위에서 함께 곱함).
                # RedEdge 이득만 바꿀 때 Blue 재예측은 생략한다(회귀에서 RE 계수 영향은 작다).
                p, w = m.prob(y), m.wet(y)
                nd = (y[3] - y[2]) / (y[3] + y[2])
                ndwi = (y[1] - y[4]) / (y[1] + y[4])
                wm, wr = v & (w >= 0.5), v & (ndwi > 0)
                c = acc.setdefault("%.2f|%.2f" % (g, s), dict(ai=0, aiw=0, rule=0, rulew=0))
                c["ai"] += int((wm & (p >= m.tau)).sum()); c["aiw"] += int(wm.sum())
                c["rule"] += int((wr & (nd > -0.03)).sum()); c["rulew"] += int(wr.sum())
        if (i + 1) % 10 == 0:
            print("  %d/%d" % (i + 1, len(keys)), flush=True)
    rows = []
    for key, c in acc.items():
        g, s = map(float, key.split("|"))
        rows.append(dict(re_gain=g, scale=s, frames=len(keys),
                         ai_algae_frac=c["ai"] / max(c["aiw"], 1), ai_water_px=c["aiw"],
                         rule_algae_frac=c["rule"] / max(c["rulew"], 1), rule_water_px=c["rulew"]))
    rows.sort(key=lambda r: (r["re_gain"], r["scale"]))
    for r in rows:
        print("RE×%.2f 규모×%.1f  AI 녹조 %.1f%% (수면 %d)  규칙식 %.1f%% (수면 %d)"
              % (r["re_gain"], r["scale"], 100 * r["ai_algae_frac"], r["ai_water_px"],
                 100 * r["rule_algae_frac"], r["rule_water_px"]))
    json.dump(dict(raw=a.raw, date=a.date, ckpt=a.ckpt, rows=rows), open(a.out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
