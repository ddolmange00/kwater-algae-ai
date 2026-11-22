# -*- coding: utf-8 -*-
"""기관 납품 분포도 vs 우리 학습 모델 — 24개 촬영일 전량 대조.

    python src/analysis/official_vs_model.py            # 24일 전부
    python src/analysis/official_vs_model.py 20220831   # 일부만

왜 이 설계인가
--------------
기관 산출물 `greenalgae.tif` 는 **Chl-a 농도 연속값**이고 물 영역 100% 에 값이 있다
(legend.tif 역산 — 기관은 녹조 유무로 자르지 않고 농도를 컬러맵으로 표시한다).
우리 모델은 **0/1 이진**이라 농도를 구분하지 않는다.

그래서 "기관이 녹조라 한 영역" 이라는 경계는 원래 존재하지 않는다. 그 경계를 우리가
임의로 하나 고르면 그 선택이 결론을 만들어버린다(임계에 따라 면적 0.03% ~ 96%).
따라서 임계를 고르지 않거나, 고르더라도 전 구간을 훑는다.

측정 축
-------
A. **농도 구간별 검출률**   기관 Chl-a 를 구간으로 나눠, 각 구간에서 모델이 양성이라 한 비율.
                            농도가 높아질수록 검출률이 올라가면 모델이 심각도를 따라간다는 뜻이다.
                            → 과제 목표 ①(심각 구간 재현율)에 직접 답한다.
B. **AUC**                  이진화 없이 모델 확률과 기관 Chl-a 순위의 대응. 임계 선택에서 자유롭다.
C. **분위수 임계 IoU**      기관 상위 5·10·20% 를 정답으로 놓고 위치 일치도.
                            촬영일마다 기관 계수가 달라 절대값 비교가 불가하므로 분위수를 쓴다.
D. **식② NDCI 동일 잣대**   같은 축으로 NDCI 도 재서, 모델이 단순 지수보다 나은지 확인한다.
"""

import argparse
import json
import os
import sys

import numpy as np

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_three_methods as C  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(C.__file__), "..", "..", "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

# 기관 Chl-a 구간 (mg/m³). 컬러바가 3~57 이므로 그 대역을 촘촘히 나눈다
BINS = [0, 1, 2, 3, 5, 10, 15, 25, 1e9]
BIN_NAMES = ["0~1", "1~2", "2~3", "3~5", "5~10", "10~15", "15~25", "25+"]
QUANTS = [5, 10, 20]          # 기관 상위 q% 를 정답으로 볼 때
MAX_SAMPLE = 2_000_000        # AUC 계산 표본 상한

# 라벨 SSOT §7 — 프레임과 All.tif 가 질적으로 어긋나는 날. 제외하지 않고 표시만 한다
ANOMALY = {"20230814", "20230816"}


def load_new_ckpt(path, device="cuda"):
    """새 파이프라인(train_seg.py) 체크포인트 로드.

    구 모델과 규격이 다르다 —
      · 6채널 (표준화된 5밴드 + 표준화하지 않은 NDCI)
      · 밴드는 **그 영상의 유효화소 기준으로 표준화**한다(고정 mean/std 가 아니다)
        → 촬영일별 밴드 배율 보정이 필요 없다. 표준화가 배율을 흡수한다.
    """
    import torch
    import segmentation_models_pytorch as smp
    ck = torch.load(path, map_location="cpu", weights_only=False)
    a = ck["args"]
    m = smp.Unet(encoder_name=a.get("encoder", "resnet34"), encoder_weights=None,
                 in_channels=a.get("channels", 6), classes=1)
    m.load_state_dict(ck["model"])
    m.eval().to(device)
    return m, a, ck


def _standardize(x, v, channels):
    """밴드만 표준화하고 NDCI 는 원본 반사율로 계산해 덧붙인다 (학습과 동일)."""
    if v.sum() < 1000:
        v = np.ones(x.shape[1:], bool)
    mu = np.array([x[i][v].mean() for i in range(5)], np.float32)[:, None, None]
    sd = np.array([x[i][v].std() for i in range(5)], np.float32)[:, None, None] + 1e-6
    xs = (x - mu) / sd
    if channels >= 6:
        red, re_ = x[2], x[3]
        den = re_ + red
        nd = np.zeros_like(den)
        m_ = np.abs(den) > 1e-9
        nd[m_] = (re_[m_] - red[m_]) / den[m_]
        xs = np.concatenate([xs, np.clip(nd, -1, 1)[None]], 0)
    return xs


def new_model_prob(refl, valid, model, channels, device="cuda", block=0):
    """(5,H,W) 절대반사율 → 녹조 확률 (H,W).

    block=0  : 영상 전체를 하나의 통계로 표준화
    block=N  : N×N 블록마다 따로 표준화 — **학습은 프레임(880×1200) 단위 통계**였으므로
               정사영상 전체(프레임의 ~44배 면적)로 재면 통계 범위가 어긋난다.
               어느 쪽이 맞는지는 실측으로 고른다.
    """
    import torch
    x = np.nan_to_num(refl.astype(np.float32), nan=0.0)
    v = valid & np.all(np.isfinite(refl), axis=0)

    if block and block > 0:
        H, W = x.shape[1:]
        xs = np.empty((channels,) + x.shape[1:], np.float32)
        for y in range(0, H, block):
            for xx in range(0, W, block):
                y1, x1 = min(y + block, H), min(xx + block, W)
                xs[:, y:y1, xx:x1] = _standardize(x[:, y:y1, xx:x1], v[y:y1, xx:x1], channels)
    else:
        xs = _standardize(x, v, channels)

    _, H, W = xs.shape
    out = np.zeros((H, W), np.float32)
    cnt = np.zeros((H, W), np.float32)
    T, O = C.TILE, C.OVERLAP
    step = T - O
    for y in range(0, max(H - O, 1), step):
        for xx in range(0, max(W - O, 1), step):
            y1, x1 = min(y + T, H), min(xx + T, W)
            y0, x0 = max(0, y1 - T), max(0, x1 - T)
            t = xs[:, y0:y1, x0:x1]
            ph, pw = T - t.shape[1], T - t.shape[2]
            if ph or pw:
                t = np.pad(t, ((0, 0), (0, ph), (0, pw)), mode="reflect")
            with torch.no_grad():
                pr = torch.sigmoid(model(torch.from_numpy(
                    np.ascontiguousarray(t))[None].to(device)))[0, 0].float().cpu().numpy()
            out[y0:y1, x0:x1] += pr[:y1 - y0, :x1 - x0]
            cnt[y0:y1, x0:x1] += 1.0
    return out / np.maximum(cnt, 1e-6)


def auc_of(score, label, rng):
    """ROC AUC — sklearn 없이 순위합(Mann-Whitney U)으로 계산."""
    n = score.size
    if n > MAX_SAMPLE:
        idx = rng.choice(n, MAX_SAMPLE, replace=False)
        score, label = score[idx], label[idx]
    pos = label.sum()
    neg = label.size - pos
    if pos == 0 or neg == 0:
        return None
    order = np.argsort(score, kind="mergesort")
    ranks = np.empty(score.size, dtype=np.float64)
    ranks[order] = np.arange(1, score.size + 1)
    # 동점 처리 — 같은 값끼리 평균 순위
    s = score[order]
    i = 0
    while i < s.size:
        j = i
        while j + 1 < s.size and s[j + 1] == s[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    return float((ranks[label].sum() - pos * (pos + 1) / 2.0) / (pos * neg))


def run_date(date, device="cuda", rng=None, arch="unet", ckpt=None):
    from models import load_model
    rng = rng or np.random.default_rng(0)

    a, gsd = C.load_alltif(date)
    ga, off_water = C.load_official(date, a.shape[1:])
    if ga is None:
        raise RuntimeError("greenalgae.tif 없음")
    finite = np.all(np.isfinite(a), axis=0) & np.isfinite(ga)
    water = (off_water & finite) if off_water is not None else ((C.ndwi_of(a) > 0) & finite)
    if water.sum() < 10_000:
        raise RuntimeError(f"물 화소 부족 {int(water.sum())}")

    if ckpt:
        # 새 파이프라인 — 프레임별(영상별) 표준화라 배율 보정이 필요 없다
        model, targs, ck = load_new_ckpt(ckpt, device)
        prob = new_model_prob(a, finite, model, targs.get("channels", 6), device)
        tau, gain, n_fr = 0.5, np.ones(5), 0
        meta = {"체크포인트": os.path.basename(os.path.dirname(ckpt)) + "/" + os.path.basename(ckpt),
                "에폭": ck.get("epoch"), "val IoU": round(float(ck.get("best", float("nan"))), 4),
                "인코더": targs.get("encoder"), "채널": targs.get("channels"),
                "학습 split": ck.get("split")}
    else:
        lm = load_model(arch, "best", device=device)
        fmed, n_fr = C.frame_band_median(date)
        amed = np.array([np.nanmedian(a[i][water]) for i in range(5)])
        gain = amed / fmed if fmed is not None else np.ones(5)
        prob = C.model_prob(a / gain[:, None, None], lm, device=device)
        tau, meta = lm.tau, None
    nd = np.nan_to_num(C.ndci_of(a), nan=-1.0)

    m_model = algae_rule.clean(prob > tau, water)             # 모델 운영 이진
    m_ndci = algae_rule.algae_mask(nd, water, C.NDCI_THR)     # 식② 운영 이진

    gw = ga[water].astype(np.float64)
    pw = prob[water].astype(np.float64)
    nw = nd[water].astype(np.float64)
    mw = m_model[water]
    nmw = m_ndci[water]

    res = {
        "촬영일": date, "모델": arch, "GSD_cm": round(gsd, 2), "격자": list(a.shape[1:]),
        "메타이상일": date in ANOMALY,
        "물 화소": int(water.sum()),
        "물 비율%": round(float(water[finite].mean() * 100), 3),
        "밴드배율(All÷프레임)": {b: round(float(g), 4) for b, g in zip(C.BANDS, gain)},
        "배율 표본 프레임": n_fr,
        "모델 tau": tau,
        "기관 Chl-a": {
            "중앙": round(float(np.median(gw)), 3),
            "p90": round(float(np.percentile(gw, 90)), 3),
            "p99": round(float(np.percentile(gw, 99)), 3),
            "최대": round(float(gw.max()), 3),
        },
        "운영 면적%": {
            "모델": round(float(mw.mean() * 100), 3),
            "식② NDCI": round(float(nmw.mean() * 100), 3),
        },
    }
    if meta:
        res["새 모델"] = meta
        # 이 촬영일이 새 모델의 학습에 쓰였는지 — 공정 비교를 위해 표시한다
        sp = ck.get("split") or {}
        res["split 역할"] = next((k for k in ("train", "val", "test") if date in (sp.get(k) or [])), "?")

    # ── A. 농도 구간별 검출률 ──
    binidx = np.digitize(gw, BINS[1:-1], right=False)
    A = {}
    for k, name in enumerate(BIN_NAMES):
        sel = binidx == k
        cnt = int(sel.sum())
        A[name] = {
            "화소수": cnt,
            "물 대비 면적%": round(cnt / gw.size * 100, 3),
            "모델 검출률%": round(float(mw[sel].mean() * 100), 2) if cnt else None,
            "식② 검출률%": round(float(nmw[sel].mean() * 100), 2) if cnt else None,
        }
    res["A. 농도 구간별 검출률"] = A

    # ── B. AUC (기관 상위 q% 를 정답으로) ──
    B = {}
    for q in QUANTS:
        t = np.percentile(gw, 100 - q)
        lab = gw >= t
        B[f"상위 {q}%"] = {
            "임계 Chl-a": round(float(t), 3),
            "모델 AUC": (lambda v: round(v, 4) if v is not None else None)(auc_of(pw, lab, rng)),
            "식② AUC": (lambda v: round(v, 4) if v is not None else None)(auc_of(nw, lab, rng)),
        }
    res["B. AUC(이진화 없음)"] = B

    # ── C. 분위수 임계 IoU / Recall / Precision ──
    Cc = {}
    for q in QUANTS:
        t = np.percentile(gw, 100 - q)
        lab = gw >= t
        out = {}
        for nm, pred in (("모델(운영 τ)", mw), ("식②(운영 0.10)", nmw)):
            inter = float((pred & lab).sum())
            u = float((pred | lab).sum())
            out[nm] = {
                "IoU": round(inter / u, 4) if u else None,
                "Recall%": round(inter / max(lab.sum(), 1) * 100, 2),
                "Precision%": round(inter / max(pred.sum(), 1) * 100, 2),
            }
        # 면적을 기관 q% 에 맞춘 뒤 위치만 비교
        for nm, sc in (("모델(면적정합)", pw), ("식②(면적정합)", nw)):
            tt = np.percentile(sc, 100 - q)
            pred = sc >= tt
            inter = float((pred & lab).sum())
            u = float((pred | lab).sum())
            out[nm] = {"IoU": round(inter / u, 4) if u else None,
                       "Recall%": round(inter / max(lab.sum(), 1) * 100, 2),
                       "Precision%": round(inter / max(pred.sum(), 1) * 100, 2)}
        Cc[f"상위 {q}%"] = out
    res["C. 분위수 임계 대조"] = Cc

    # 시각화용 축소본
    st = max(1, int(np.ceil(max(water.shape) / 1600)))
    viz = {"water": water[::st, ::st], "m_model": m_model[::st, ::st],
           "m_ndci": m_ndci[::st, ::st], "prob": prob[::st, ::st].astype(np.float32),
           "ga": np.nan_to_num(ga, nan=0.0)[::st, ::st].astype(np.float32),
           "rgb": np.stack([a[2, ::st, ::st], a[1, ::st, ::st], a[0, ::st, ::st]]).astype(np.float32)}
    return res, viz


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--arch", default="unet", choices=["unet", "attunet"],
                    help="1차 학습결과의 두 모델. 결과 파일이 아키텍처별로 분리된다")
    ap.add_argument("--ckpt", default=None,
                    help="새 파이프라인(train_seg.py) 체크포인트. 주면 --arch 대신 이것을 쓴다")
    ap.add_argument("--tag", default=None, help="결과 파일 접미사(기본: --arch 값)")
    ap.add_argument("--out", default=os.path.join(DERIVED, "official_vs_model"))
    args = ap.parse_args()

    dates = args.dates or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))
    os.makedirs(args.out, exist_ok=True)
    rng = np.random.default_rng(0)

    # unet 은 기존 파일명을 유지한다(이미 산출된 결과와 하위 호환)
    if args.tag:
        suf = f"_{args.tag}"
    elif args.ckpt:
        suf = "_new"
    else:
        suf = "" if args.arch == "unet" else f"_{args.arch}"
    allres = []
    jp = os.path.join(args.out, f"결과{suf}.json")
    if os.path.isfile(jp):                       # 중단 후 이어붙이기
        allres = json.load(open(jp, encoding="utf-8"))
    done = {r["촬영일"] for r in allres}

    for i, d in enumerate(dates, 1):
        if d in done:
            print(f"[{i}/{len(dates)}] {d} — 이미 완료, 건너뜀", flush=True)
            continue
        print(f"[{i}/{len(dates)}] {d} 처리 중 …", flush=True)
        try:
            res, viz = run_date(d, args.device, rng, args.arch, args.ckpt)
        except Exception as e:
            print(f"   실패: {type(e).__name__}: {e}", flush=True)
            continue
        allres.append(res)
        np.savez_compressed(os.path.join(args.out, f"{d}_viz{suf}.npz"), **viz)
        a = res["A. 농도 구간별 검출률"]
        line = "  ".join(f"{n}:{a[n]['모델 검출률%']}" for n in BIN_NAMES if a[n]["화소수"])
        print(f"   모델 운영면적 {res['운영 면적%']['모델']:.2f}% · 구간별 검출률 → {line}", flush=True)
        allres.sort(key=lambda r: r["촬영일"])
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(allres, f, ensure_ascii=False, indent=1)

    print(f"\n완료 {len(allres)}/{len(dates)}일 → {jp}")


if __name__ == "__main__":
    main()
