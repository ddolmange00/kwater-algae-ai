# -*- coding: utf-8 -*-
"""모델 채점 — 프레임 라벨을 정답으로 놓고 전부 같은 잣대로 잰다.

    python src/analysis/score_models.py --sample 30

정사영상도 정합도 필요 없다. 라벨(y)·모델·NDCI 가 전부 같은 프레임 격자에 있다.

정답 = data/02_interim/<촬영일>/*_label.npy  (0=녹조없음 1=녹조 255=제외)
평가 = 구 UNet · 구 AttUNet · 새 파이프라인 · 식② NDCI(>0.10)
지표 = 녹조 IoU · Recall · Precision  (255 는 전부 제외)
"""

import argparse
import glob
import json
import os
import sys

import numpy as np

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, ROOT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

I = os.path.join(ROOT, "data", "02_interim")
OUT = os.path.join(DERIVED, "model_scores")

# 새 파이프라인 split — 24일 전량 학습이라 나머지는 전부 train
NEW_SPLIT = {"val": ["20220819", "20221019", "20230910", "20231012"],
             "test": ["20220920", "20221013", "20230904", "20231009"]}

# 구 1차 모델 split (12일 · 2,673캡처)
#   val·test 출처 = data/05_models/판정/*/best.pt 의 val_dates·test_dates + dataset.json (1차 출처)
#   train 8일은 기록이 없어 역산 — 팀원A 전량 1,339 + 팀원B 전량 1,334 = 2,673 = dataset.json captures
#   나머지 12일은 구 모델이 본 적 없다(unseen).
OLD_SPLIT = {"val": ["20220920", "20230910"],
             "test": ["20220831", "20230919"],
             "train": ["20220916", "20221005", "20221017", "20221019",
                       "20230904", "20230907", "20230914", "20230922"]}


def role_old(date):
    return next((k for k, v in OLD_SPLIT.items() if date in v), "unseen")


def role_new(date):
    return next((k for k, v in NEW_SPLIT.items() if date in v), "train")


def ndci_of(x):
    with np.errstate(all="ignore"):
        return np.nan_to_num((x[3] - x[2]) / (x[3] + x[2] + 1e-9), nan=-1.0)


def load_old(arch, device):
    from models import load_model
    return load_model(arch, "best", device=device)


def load_new(ckpt, device):
    import torch
    import segmentation_models_pytorch as smp
    ck = torch.load(ckpt, map_location="cpu", weights_only=False)
    a = ck["args"]
    m = smp.Unet(encoder_name=a.get("encoder", "resnet34"), encoder_weights=None,
                 in_channels=a.get("channels", 6), classes=1)
    m.load_state_dict(ck["model"]); m.eval().to(device)
    return m, a.get("channels", 6)


def prob_old(lm, x, device):
    import torch
    with torch.no_grad():
        return lm.predict_prob(lm.normalize(np.nan_to_num(x)), device=device)


def prob_new(model, ch, x, valid, device):
    """학습과 동일 — 밴드는 프레임 유효화소로 표준화, NDCI 는 원본으로 덧붙임."""
    import torch
    xf = np.nan_to_num(x.astype(np.float32))
    v = valid if valid.any() else np.ones(xf.shape[1:], bool)
    mu = np.array([xf[i][v].mean() for i in range(5)], np.float32)[:, None, None]
    sd = np.array([xf[i][v].std() for i in range(5)], np.float32)[:, None, None] + 1e-6
    xs = (xf - mu) / sd
    if ch >= 6:
        red, re_ = xf[2], xf[3]
        den = re_ + red
        nd = np.zeros_like(den)
        m = np.abs(den) > 1e-9
        nd[m] = (re_[m] - red[m]) / den[m]
        xs = np.concatenate([xs, np.clip(nd, -1, 1)[None]], 0)
    with torch.no_grad():
        t = torch.from_numpy(np.ascontiguousarray(xs))[None].to(device)
        return torch.sigmoid(model(t))[0, 0].float().cpu().numpy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=30, help="촬영일당 프레임 수(0=전량)")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--new-ckpt", default=os.path.join(ROOT, "runs", "base_6ch", "best.pt"))
    ap.add_argument("--only", default="all",
                    choices=["all", "unseen", "both"],
                    help="all=24일 전량 · unseen=구 모델 미학습 12일 · both=구·새 둘 다 미학습")
    ap.add_argument("--out-tag", default="", help="산출 파일명 꼬리표 (scores<태그>.json)")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    lm_u = load_old("unet", a.device)
    lm_a = load_old("attunet", a.device)
    m_new, ch_new = load_new(a.new_ckpt, a.device)
    print(f"모델 로드 — 구 UNet(τ={lm_u.tau}) · 구 AttUNet(τ={lm_a.tau}) · 새 파이프라인(6ch, τ=0.5)")

    dates = sorted(d for d in os.listdir(I) if d.isdigit())
    if a.only == "unseen":
        dates = [d for d in dates if role_old(d) == "unseen"]
    elif a.only == "both":
        dates = [d for d in dates if role_old(d) == "unseen" and role_new(d) != "train"]
    print(f"채점 대상 {len(dates)}일 ({a.only}) — {' '.join(dates)}")

    METHODS = ["구 UNet", "구 AttUNet", "새 파이프라인", "식② NDCI"]
    acc = {m: {"tp": 0, "fp": 0, "fn": 0} for m in METHODS}
    GROUPS = ["train", "val", "test", "unseen"]          # 구 모델 기준
    gacc = {g: {m: {"tp": 0, "fp": 0, "fn": 0} for m in METHODS} for g in GROUPS}
    per_date = []

    for di, date in enumerate(dates, 1):
        xs = sorted(glob.glob(os.path.join(I, date, "*_x.npy")))
        if a.sample and len(xs) > a.sample:
            st = len(xs) / a.sample
            xs = [xs[int(i * st)] for i in range(a.sample)]
        d_acc = {m: {"tp": 0, "fp": 0, "fn": 0} for m in METHODS}
        n = 0
        for p in xs:
            yp = p.replace("_x.npy", "_label.npy")
            if not os.path.isfile(yp):
                continue
            y = np.load(yp)
            x = np.load(p).astype(np.float32)
            if x.shape[0] != 5:
                x = np.moveaxis(x, -1, 0)
            vp = p.replace("_x.npy", "_valid.npy")
            valid = np.load(vp).astype(bool) if os.path.isfile(vp) else np.ones(y.shape, bool)
            ev = (y != 255) & valid          # 255 는 손실에서도 평가에서도 제외
            if ev.sum() < 1000:
                continue
            gt = (y == 1) & ev
            with np.errstate(all="ignore"):
                water = ((x[1] - x[4]) / (x[1] + x[4] + 1e-9) > 0) & valid

            preds = {
                "구 UNet": algae_rule.clean(prob_old(lm_u, x, a.device) > lm_u.tau, water),
                "구 AttUNet": algae_rule.clean(prob_old(lm_a, x, a.device) > lm_a.tau, water),
                "새 파이프라인": algae_rule.clean(
                    prob_new(m_new, ch_new, x, valid, a.device) > 0.5, water),
                "식② NDCI": algae_rule.algae_mask(ndci_of(x), water, 0.10),
            }
            for k, pr in preds.items():
                pr = pr & ev
                for acc_ in (acc[k], d_acc[k], gacc[role_old(date)][k]):
                    acc_["tp"] += int((pr & gt).sum())
                    acc_["fp"] += int((pr & ~gt).sum())
                    acc_["fn"] += int((~pr & gt).sum())
            n += 1

        def met(c):
            tp, fp, fn = c["tp"], c["fp"], c["fn"]
            return {"IoU": round(tp / max(tp + fp + fn, 1), 4),
                    "Recall": round(tp / max(tp + fn, 1), 4),
                    "Precision": round(tp / max(tp + fp, 1), 4)}
        ro, rn = role_old(date), role_new(date)
        rec = {"촬영일": date, "프레임": n, "구모델 split": ro, "새모델 split": rn,
               **{k: met(v) for k, v in d_acc.items()}}
        per_date.append(rec)
        s = "  ".join(f"{k.split()[-1]} {rec[k]['IoU']:.3f}" for k in METHODS)
        print(f"[{di}/{len(dates)}] {date} (구 {ro:6s}/ 새 {rn:5s}) n={n:3d}  IoU — {s}", flush=True)

    def met(c):
        tp, fp, fn = c["tp"], c["fp"], c["fn"]
        return {"IoU": round(tp / max(tp + fp + fn, 1), 4),
                "Recall": round(tp / max(tp + fn, 1), 4),
                "Precision": round(tp / max(tp + fp, 1), 4),
                "tp": tp, "fp": fp, "fn": fn}
    total = {k: met(v) for k, v in acc.items()}
    print("\n" + "=" * 68)
    print(f"{'방법':<14} {'IoU':>8} {'Recall':>9} {'Precision':>10}")
    for k in METHODS:
        t = total[k]
        print(f"{k:<14} {t['IoU']:8.4f} {t['Recall']:9.4f} {t['Precision']:10.4f}")

    # 구 모델 split 그룹별 — 학습에 쓴 날과 안 쓴 날을 섞지 않고 본다
    그룹 = {g: {k: met(v) for k, v in gacc[g].items()} for g in GROUPS
            if any(gacc[g][k]["tp"] + gacc[g][k]["fn"] for k in METHODS)}
    if len(그룹) > 1:
        print("\n" + "-" * 68)
        print("구 모델 split 그룹별 IoU")
        print(f"{'그룹':<10} " + " ".join(f"{k:>12}" for k in METHODS))
        for g, t in 그룹.items():
            nd = sum(1 for r in per_date if r["구모델 split"] == g)
            print(f"{g + f'({nd}일)':<10} " + " ".join(f"{t[k]['IoU']:12.4f}" for k in METHODS))

    tag = a.out_tag or ("" if a.only == "all" else f"_{a.only}")
    fp_out = os.path.join(OUT, f"scores{tag}.json")
    json.dump({"대상": {"only": a.only, "촬영일수": len(dates), "촬영일": dates,
                        "촬영일당 프레임": a.sample or "전량"},
               "전체": total, "구모델 split 그룹별": 그룹, "촬영일별": per_date,
               "정답": "data/02_interim/<촬영일>/*_label.npy (NDCI>0 ∧ 촬영일 상위5%)",
               "주의": ["정답 라벨이 NDCI 기반이라 식② NDCI 에 구조적으로 유리하다",
                        "구 모델 unseen 12일 중 8일은 새 파이프라인의 train 이다 — "
                        "새 파이프라인 숫자는 --only both(4일)에서만 공정하다"]},
              open(fp_out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n→ {fp_out}")


if __name__ == "__main__":
    main()
