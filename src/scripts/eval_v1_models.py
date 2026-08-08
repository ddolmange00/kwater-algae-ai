# -*- coding: utf-8 -*-
"""1차 학습모델 실전 평가 — 실제 원본 프레임에 모델을 돌려 성능·성향을 측정한다.

    python src/scripts/eval_v1_models.py 20220831 20230919

전제
----
학습 입력은 All.tif(절대반사율)가 아니라 `apps/algae_labeler/tools/preprocess.py`
산출물(상대반사율)이다. 실측으로 확인했다 — 밴드간 배율 편차가 전처리 산출은 0.11,
All.tif 는 0.67. 따라서 먼저 preprocess.py 로 `_x.npy` 를 만들어 두고 이 스크립트를 돌린다.

무엇을 재는가
-------------
학습에 쓴 사람 라벨(`_label.npy`)이 이 PC 에 없다. 그래서 두 가지를 대신 잰다.
  ① **규칙 라벨과의 일치도** — 학습 라벨은 `algae_rule.algae_mask`(NDCI 평활 후 임계)
     초안을 사람이 수정한 것이다. 모델이 규칙과 거의 같으면 "NDCI 임계값을 학습했을 뿐"
     이라는 뜻이고, 적당히 다르면 사람 수정분을 학습했다는 뜻이다. 상한이 아니라 **성향 진단**이다.
  ② **두 모델 간 불일치** — 둘 다 틀리는 곳은 데이터 문제, 갈리는 곳은 모델 문제다.
그리고 τ 를 바꿔가며 예측 면적이 얼마나 흔들리는지(민감도) 잰다 — 운영 안정성 지표.
"""

import argparse
import glob
import json
import os
import sys
import warnings

import numpy as np
import torch

warnings.filterwarnings("ignore")

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJ, "src"))
sys.path.insert(0, os.path.join(PROJ, "apps", "algae_labeler", "tools"))

from models import load_model            # noqa: E402
import algae_rule                        # noqa: E402

INTERIM = os.path.join(PROJ, "data", "02_interim")
OUT = os.path.join(PROJ, "data", "05_models", "1차_학습결과", "평가")
RULE_THRESH = 0.10                       # _meta.json brush.threshold (팀 기본값)
MIN_WATER = 0.05                         # 물이 이보다 적은 캡처는 녹조 평가 대상 아님


def iou_dice(a, b):
    """이진 마스크 두 장의 IoU·Dice. 둘 다 비었으면 완전 일치(1.0)로 본다."""
    inter = np.count_nonzero(a & b)
    sa, sb = np.count_nonzero(a), np.count_nonzero(b)
    union = sa + sb - inter
    if union == 0:
        return 1.0, 1.0
    return inter / union, (2 * inter / (sa + sb)) if (sa + sb) else 1.0


def pad16(x):
    """깊이 4 U-Net 은 크기가 16 의 배수여야 업/다운샘플이 어긋나지 않는다."""
    _, h, w = x.shape
    ph, pw = (-h) % 16, (-w) % 16
    if ph or pw:
        x = np.pad(x, ((0, 0), (0, ph), (0, pw)), mode="reflect")
    return x, h, w


@torch.no_grad()
def infer(lm, x_raw, device):
    xn = lm.normalize(x_raw)
    xp, h, w = pad16(xn)
    prob = lm.predict_prob(xp, device=device)
    return prob[:h, :w]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="+")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    a = ap.parse_args()

    models = {n: load_model(n, "best", device=a.device) for n in ("unet", "attunet")}
    for n, m in models.items():
        print(f"[{n}] epoch {m.epoch} · 학습기록 val IoU {m.val_iou:.4f} · tau {m.tau}")
    print(f"장치: {a.device}\n")

    taus = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    rows = []

    for date in a.dates:
        fs = sorted(glob.glob(os.path.join(INTERIM, date, "*_x.npy")))
        print(f"=== {date} · 캡처 {len(fs)}개 ===")
        for f in fs:
            base = f[:-6]
            draft = np.load(base + "_draft.npy")          # NDCI (물&유효만, 나머지 NaN)
            valid = np.load(base + "_valid.npy")
            region = np.isfinite(draft)                    # 자동 판정 영역 = 물 & 유효
            water_frac = region.mean()
            if water_frac < MIN_WATER:
                continue

            ndci = np.nan_to_num(draft, nan=-1.0)
            rule = algae_rule.algae_mask(ndci, region, RULE_THRESH)

            x = np.load(f).astype(np.float32)
            r = {"date": date, "capture": os.path.basename(base),
                 "water_frac": float(water_frac),
                 "rule_frac": float(rule.mean())}

            probs = {}
            for n, lm in models.items():
                p = infer(lm, x, a.device)
                probs[n] = p
                pred = (p > lm.tau) & region            # 판정영역 안에서만 비교
                i, d = iou_dice(pred, rule)
                r[f"{n}_frac"] = float(pred.mean())
                r[f"{n}_iou_rule"] = float(i)
                r[f"{n}_dice_rule"] = float(d)
                # τ 민감도 — 면적이 얼마나 흔들리나
                for t in taus:
                    r[f"{n}_frac_t{t}"] = float((((p > t) & region)).mean())

            pu = (probs["unet"] > models["unet"].tau) & region
            pa = (probs["attunet"] > models["attunet"].tau) & region
            i, d = iou_dice(pu, pa)
            r["model_agreement_iou"] = float(i)
            rows.append(r)

        print(f"  평가 대상 {sum(1 for x in rows if x['date']==date)}개 (물 {MIN_WATER:.0%} 이상)")

    os.makedirs(OUT, exist_ok=True)
    import pandas as pd
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "capture_metrics.csv"), index=False, encoding="utf-8-sig")

    print("\n" + "=" * 74)
    print("촬영일별 요약")
    print("=" * 74)
    summary = {}
    for date, g in df.groupby("date"):
        s = {
            "captures": int(len(g)),
            "water_frac_mean": round(float(g.water_frac.mean()), 4),
            "rule_algae_frac_mean": round(float(g.rule_frac.mean()), 4),
        }
        for n in models:
            s[f"{n}_algae_frac_mean"] = round(float(g[f"{n}_frac"].mean()), 4)
            s[f"{n}_iou_vs_rule"] = round(float(g[f"{n}_iou_rule"].mean()), 4)
            s[f"{n}_dice_vs_rule"] = round(float(g[f"{n}_dice_rule"].mean()), 4)
        s["model_agreement_iou"] = round(float(g.model_agreement_iou.mean()), 4)
        summary[date] = s
        print(f"\n[{date}]  캡처 {s['captures']}개 · 물 비율 평균 {s['water_frac_mean']:.1%}")
        print(f"  규칙(NDCI>{RULE_THRESH}) 녹조 면적    {s['rule_algae_frac_mean']:.2%}")
        for n in models:
            print(f"  {n:8s} 녹조 면적 {s[f'{n}_algae_frac_mean']:.2%}   "
                  f"규칙 대비 IoU {s[f'{n}_iou_vs_rule']:.4f}  Dice {s[f'{n}_dice_vs_rule']:.4f}")
        print(f"  두 모델 간 일치 IoU  {s['model_agreement_iou']:.4f}")

    print("\n" + "=" * 74)
    print("τ 민감도 — 임계값에 따른 녹조 면적 (전 캡처 평균)")
    print("=" * 74)
    print(f"{'tau':>6}" + "".join(f"{n:>12}" for n in models))
    sens = {}
    for t in taus:
        vals = [float(df[f"{n}_frac_t{t}"].mean()) for n in models]
        sens[t] = {n: round(v, 5) for n, v in zip(models, vals)}
        print(f"{t:>6}" + "".join(f"{v:>11.2%}" for v in vals))

    json.dump({"summary": summary, "tau_sensitivity": sens,
               "rule_thresh": RULE_THRESH, "min_water": MIN_WATER},
              open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"\n저장: {OUT}")


if __name__ == "__main__":
    main()
