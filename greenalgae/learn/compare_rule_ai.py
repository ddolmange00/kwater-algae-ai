# -*- coding: utf-8 -*-
"""기존 수식(NDWI+NDCI) vs AI 4클래스 — 사람 라벨 기준 화소 단위 비교 (촬영일 전수).

    python greenalgae/learn/compare_rule_ai.py --labels <라벨 폴더> --out <출력 폴더>
    python greenalgae/learn/compare_rule_ai.py --labels ... --out ... --runs unet-s42 --dates 20220831 20230919

발표 슬라이드(28~38쪽)가 한 장(IMG_0099 등)에서 낸 "스컴 구역 녹조 미탐지 · 그림자 오탐 ·
육지 오탐" 수치를 **촬영일 전체·전 촬영일 합계**로 다시 낸다.

## 무엇을 재나 (전부 사람 라벨 `IMG_XXXX_label.npy` 기준 · greenalgae/learn/codes.py)

    라벨    0 물 · 1 녹조 · 2 육지 · 3 그림자 · 255 제외
    채점 화소 = valid ∧ label ≠ 255

    방법                      "녹조" 판정
    ─────────────────────────────────────────────────────────────────
    rule@T   기존 수식        NDWI > 0 (물) ∧ NDCI > T        T = −0.03(옅음 경계) · 0.03 · 0.10(짙음)
    <run>    AI 4클래스       softmax argmax == 녹조
    <run>@τ  AI 게이트        p(녹조) > τ (체크포인트 τ · 서비스 판정과 같다)

    지표 (화소 수 그대로 CSV 에 남기고, 비율은 거기서 계산)
    ─────────────────────────────────────────────────────────────────
    녹조 재현율        label=1 중 녹조로 판정된 비율           (미탐 = 1 − 재현율)
    녹조 정밀도·IoU    판정 녹조 중 label=1 인 비율
    스컴 구역 미탐지   label=1 ∧ RedEdge/Green ≥ 0.15 (슬라이드 8쪽 · scum/detect.py SCUM_REG)
                       중 녹조로 판정 못 한 비율
    스컴(NDWI≤0) 미탐  label=1 ∧ NDWI ≤ 0 — 기존식이 "물"에서 먼저 떨어뜨리는 짙은 스컴
    그림자 오탐        label=3 중 녹조로 판정된 비율
    육지 오탐          label=2 중 녹조로 판정된 비율
    물 오탐            label=0 중 녹조로 판정된 비율

## 주의 — 라벨의 "자동" 부분은 NDCI 임계다

라벨은 `NDCI > −0.03` 자동 밑칠 위에 사람이 물·녹조·육지·그림자·제외를 덮은 것이다
(webapp.py save_capture). 사람이 붓을 안 댄 화소는 규칙식 그 자체이므로 **rule@−0.03 의
녹조 재현율·물 오탐은 구조적으로 유리하다.** 사람이 직접 칠한 스컴·그림자·육지 구역의
수치가 두 방법을 가르는 근거다 (memory: evaluation-ground-truth-flip).

반사율은 라벨을 만든 전처리(`learn/preprocess.py` = make_algae_labels v1 방식)를 그대로
불러 즉석에서 계산한다 — x.npy 를 디스크에 남기지 않는다 (24일 5,300컷 ≈ 60 GB).
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from greenalgae.learn import make_algae_labels as m          # noqa: E402
from greenalgae.learn import codes                            # noqa: E402
from greenalgae.detect.model import get_model, out_ch_of      # noqa: E402
from greenalgae.detect.tiling import TILE, OVERLAP, _window, _starts, ALGAE_CH   # noqa: E402
from greenalgae.scum.detect import SCUM_REG                   # noqa: E402

RAW = os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022")
RUNS = os.path.join(ROOT, "runs")
RULE_T = (-0.03, 0.03, 0.10)
CLASSES = {"water": codes.LABEL_WATER, "algae": codes.LABEL_ALGAE,
           "land": codes.LABEL_LAND, "shadow": codes.LABEL_SHADOW}
REGIONS = ("water", "algae", "land", "shadow", "scum_reg", "scum_ndwi")

# 촬영일 묶음 — 집계용. 4클래스 모델(runs/unet-s42 등)은 train.log 기준 20일 학습·val 2·test 2.
SPLITS = {
    # 4클래스 모델(runs/unet-s42 등 · train.log)이 못 본 날짜 = val 2 + test 2
    "unseen4_val_test": ["20220920", "20230910", "20220831", "20230919"],
    "test2": ["20220831", "20230919"],
    # 1차(unet2 · 2클래스) 학습에 안 들어간 12일 — 4클래스 모델은 이 날짜들도 학습했다
    "heldout12": ["20220812", "20220819", "20221011", "20221013", "20221015", "20221021",
                              "20230814", "20230816", "20230831", "20231006", "20231009", "20231012"],
    "all24": None,
}


# ── 모델 ──────────────────────────────────────────────────────────────────

class Net:
    def __init__(self, run, dev):
        import torch
        ck = torch.load(os.path.join(RUNS, run, "best.pt"), map_location=dev, weights_only=False)
        self.out_ch = out_ch_of(ck)
        if self.out_ch < 4:
            raise SystemExit(f"{run}: 4클래스 모델이 아니다 (out_ch={self.out_ch})")
        self.net = get_model(ck["arch"], 5, ck["base"], out_ch=self.out_ch).to(dev).eval()
        self.net.load_state_dict(ck["model"])
        self.mean = np.asarray(ck["mean"], np.float32).reshape(5, 1, 1)
        self.std = np.maximum(np.asarray(ck["std"], np.float32), 1e-6).reshape(5, 1, 1)
        self.tau = float(ck["tau"])
        self.run, self.arch = run, ck["arch"]
        self.train_dates = list(ck.get("train_dates", []))
        self.val_dates, self.test_dates = list(ck.get("val_dates", [])), list(ck.get("test_dates", []))

    def softmax(self, x, dev):
        """(5,H,W) 반사율 → (C,H,W) softmax. 타일 512·겹침 128·hann 창 = detect/tiling.py 와 동일."""
        import torch
        xt = torch.from_numpy((x - self.mean) / self.std)[None].to(dev)
        _, _, H, W = xt.shape
        ph, pw = max(0, TILE - H), max(0, TILE - W)
        if ph or pw:
            xt = torch.nn.functional.pad(xt, (0, pw, 0, ph), mode="reflect")
        Hp, Wp = H + ph, W + pw
        step = TILE - OVERLAP
        win = _window(TILE, dev)
        boxes = [(y, xx) for y in _starts(Hp, TILE, step) for xx in _starts(Wp, TILE, step)]
        tiles = torch.cat([xt[:, :, y:y + TILE, xx:xx + TILE] for y, xx in boxes], 0)
        amp = torch.bfloat16 if (dev == "cuda" and torch.cuda.is_bf16_supported()) else torch.float32
        with torch.no_grad(), torch.autocast(dev, dtype=amp, enabled=(dev == "cuda")):
            out = self.net(tiles)
        p = torch.softmax(out.float(), 1)
        acc = torch.zeros(self.out_ch, Hp, Wp, device=dev)
        accw = torch.zeros(Hp, Wp, device=dev)
        for i, (y, xx) in enumerate(boxes):
            acc[:, y:y + TILE, xx:xx + TILE] += p[i] * win
            accw[y:y + TILE, xx:xx + TILE] += win
        return (acc / accw.clamp_min(1e-6))[:, :H, :W].cpu().numpy()


# ── 채점 ──────────────────────────────────────────────────────────────────

def regions_of(label, mask, x):
    """정답 구역 마스크 6종. 전부 채점 화소(mask) 안."""
    g, re, nir = x[1], x[3], x[4]
    algae = mask & (label == codes.LABEL_ALGAE)
    with np.errstate(divide="ignore", invalid="ignore"):
        reg = re / g
    ndwi = m.norm_diff(g, nir)
    return {
        "water": mask & (label == codes.LABEL_WATER),
        "algae": algae,
        "land": mask & (label == codes.LABEL_LAND),
        "shadow": mask & (label == codes.LABEL_SHADOW),
        "scum_reg": algae & np.isfinite(reg) & (reg >= SCUM_REG),
        "scum_ndwi": algae & (ndwi <= 0.0),
    }


def count(pred, regs):
    """방법 하나의 판정(bool) → 구역별 (화소 수, 그중 녹조 판정 수)."""
    return {r: (int(regs[r].sum()), int((pred & regs[r]).sum())) for r in REGIONS}


def rates(row):
    """카운트 행 → 비율. 분모 0 이면 NaN."""
    def r(num, den):
        return float(num) / den if den else float("nan")
    n_alg, tp = row["algae_n"], row["algae_hit"]
    fp = sum(row[f"{c}_hit"] for c in ("water", "land", "shadow"))
    return {
        "algae_recall": r(tp, n_alg),
        "algae_miss": r(n_alg - tp, n_alg),
        "algae_precision": r(tp, tp + fp),
        "algae_iou": r(tp, n_alg + fp),
        "scum_reg_miss": r(row["scum_reg_n"] - row["scum_reg_hit"], row["scum_reg_n"]),
        "scum_ndwi_miss": r(row["scum_ndwi_n"] - row["scum_ndwi_hit"], row["scum_ndwi_n"]),
        "shadow_fp": r(row["shadow_hit"], row["shadow_n"]),
        "land_fp": r(row["land_hit"], row["land_n"]),
        "water_fp": r(row["water_hit"], row["water_n"]),
    }


def sum_rows(rows):
    keys = [k for k in rows[0] if k.endswith("_n") or k.endswith("_hit")]
    return {k: int(sum(r[k] for r in rows)) for k in keys}


# ── 한 촬영일 ───────────────────────────────────────────────────────────────

def run_date(date, labels_dir, nets, dev, stride, log):
    date_dir = os.path.join(RAW, date)
    if not os.path.isdir(date_dir):
        log(f"!! raw 없음: {date_dir}")
        return []
    lab_files = sorted(glob.glob(os.path.join(labels_dir, date, "IMG_*_label.npy")))[::stride]
    if not lab_files:
        log(f"!! 라벨 없음: {os.path.join(labels_dir, date)}")
        return []

    m.FOLDERS = {name: os.path.join(date_dir, folder)
                 for name, folder in {"Blue": "Blue", "Green": "Green", "Red": "Red",
                                      "RedEdge": "Rededge", "NIR": "Nir"}.items()}
    m.ALIGN = True
    index = m.build_index()
    caps = sorted(k for k, v in index.items() if len(v) == 5)
    m.estimate_warps(index, caps)

    rows, t0, skipped = [], time.time(), []
    for i, lf in enumerate(lab_files, 1):
        cid = os.path.basename(lf)[len("IMG_"):-len("_label.npy")]
        img = f"IMG_{cid}"
        if img not in index or len(index[img]) != 5:
            skipped.append((cid, "raw 에 5밴드 캡처 없음"))
            continue
        refl = m.load_capture(index, img)
        if refl is None:
            skipped.append((cid, "반사율 변환 실패"))
            continue
        x = np.stack([refl[b] for b in m.BANDS]).astype(np.float32)
        label = np.load(lf)
        if label.shape != x.shape[1:]:
            skipped.append((cid, f"라벨 {label.shape} ≠ 반사율 {x.shape[1:]}"))
            continue
        valid = (x.min(0) > 0) & np.all(np.isfinite(x), 0)
        mask = valid & (label != codes.IGNORE)
        if not mask.any():
            skipped.append((cid, "채점 화소 0"))
            continue
        regs = regions_of(label, mask, x)

        ndwi = m.norm_diff(x[1], x[4])
        ndci = np.clip(m.norm_diff(x[3], x[2]), -1.0, 1.0)
        water = ndwi > m.NDWI_THRESH
        preds = {f"rule@{t:+.2f}": water & (ndci > t) for t in RULE_T}
        for net in nets:
            p = net.softmax(x, dev)
            preds[net.run] = p.argmax(0) == ALGAE_CH
            preds[f"{net.run}@tau"] = p[ALGAE_CH] > net.tau
        for name, pred in preds.items():
            c = count(pred & mask, regs)
            row = {"date": date, "capture": cid, "method": name, "scored_px": int(mask.sum())}
            for r in REGIONS:
                row[f"{r}_n"], row[f"{r}_hit"] = c[r]
            rows.append(row)
        if i % 25 == 0 or i == len(lab_files):
            log(f"  [{date}] {i}/{len(lab_files)}  {time.time() - t0:.0f}s")
    for cid, why in skipped:
        log(f"  [{date}] 건너뜀 IMG_{cid}: {why}")
    return rows


# ── 집계·출력 ───────────────────────────────────────────────────────────────

RATE_COLS = ["algae_recall", "algae_miss", "algae_precision", "algae_iou",
             "scum_reg_miss", "scum_ndwi_miss", "shadow_fp", "land_fp", "water_fp"]


def write_csv(path, rows):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def aggregate(rows):
    """캡처 행 → 촬영일×방법 합계 행 + 묶음×방법 합계 행 (화소 합산 = micro)."""
    by = {}
    for r in rows:
        by.setdefault((r["date"], r["method"]), []).append(r)
    per_date = []
    for (d, meth), rs in sorted(by.items()):
        row = {"date": d, "method": meth, "captures": len(rs)}
        row.update(sum_rows(rs))
        row.update(rates(row))
        per_date.append(row)

    methods = sorted({r["method"] for r in rows}, key=lambda s: (not s.startswith("rule"), s))
    dates = sorted({r["date"] for r in rows})
    summary = []
    for split, want in SPLITS.items():
        use = dates if want is None else [d for d in want if d in dates]
        if not use:
            continue
        for meth in methods:
            rs = [r for r in rows if r["method"] == meth and r["date"] in use]
            if not rs:
                continue
            row = {"split": split, "dates": len(use), "method": meth, "captures": len(rs)}
            row.update(sum_rows(rs))
            row.update(rates(row))
            # 촬영일 평균(macro) — 날마다 면적이 달라 micro 와 같이 둔다
            pd_rows = [p for p in per_date if p["method"] == meth and p["date"] in use]
            for k in RATE_COLS:
                v = [p[k] for p in pd_rows if np.isfinite(p[k])]
                row[f"{k}_date_mean"] = float(np.mean(v)) if v else float("nan")
            summary.append(row)
    return per_date, summary


def fmt_pct(v):
    return "—" if not np.isfinite(v) else f"{100 * v:.1f}"


def markdown(summary, per_date, nets, n_caps):
    out = ["# 기존 수식 vs AI 4클래스 — 사람 라벨 기준 화소 비교", ""]
    out.append(f"채점 캡처 {n_caps} · 방법별 화소 합산(micro) 비율 · 단위 %")
    out.append("")
    for net in nets:
        out.append(f"- `{net.run}` ({net.arch}) τ={net.tau:.2f} · val {net.val_dates} · test {net.test_dates}")
    out.append("")
    cols = [("녹조 재현율", "algae_recall"), ("녹조 정밀도", "algae_precision"), ("녹조 IoU", "algae_iou"),
            ("스컴(RE/G≥0.15) 미탐", "scum_reg_miss"), ("스컴(NDWI≤0) 미탐", "scum_ndwi_miss"),
            ("그림자→녹조 오탐", "shadow_fp"), ("육지→녹조 오탐", "land_fp"), ("물→녹조 오탐", "water_fp")]
    for split in dict.fromkeys(r["split"] for r in summary):
        rs = [r for r in summary if r["split"] == split]
        out.append(f"## {split} — {rs[0]['dates']}일 · {rs[0]['captures']}컷")
        out.append("")
        out.append("| 방법 | " + " | ".join(c for c, _ in cols) + " |")
        out.append("|---|" + "---:|" * len(cols))
        for r in rs:
            out.append(f"| {r['method']} | " + " | ".join(fmt_pct(r[k]) for _, k in cols) + " |")
        out.append("")
        n = rs[0]
        out.append(f"구역 화소: 녹조 {n['algae_n']:,} · 스컴(RE/G) {n['scum_reg_n']:,} · 스컴(NDWI) {n['scum_ndwi_n']:,}"
                   f" · 그림자 {n['shadow_n']:,} · 육지 {n['land_n']:,} · 물 {n['water_n']:,}")
        out.append("")
    out.append("## 촬영일별 — 스컴(RE/G≥0.15) 미탐 · 그림자 오탐 · 육지 오탐 (%)")
    out.append("")
    methods = list(dict.fromkeys(r["method"] for r in per_date))
    out.append("| 촬영일 | 컷 | " + " | ".join(f"{mth} 스컴미탐 / 그림자오탐 / 육지오탐" for mth in methods) + " |")
    out.append("|---|---:|" + "---|" * len(methods))
    all_dates = {r["date"] for r in per_date}
    shown = all_dates if any(w is None for w in SPLITS.values()) else \
        {d for want in SPLITS.values() for d in want}
    for d in sorted({r["date"] for r in per_date} & shown):
        cells = []
        for mth in methods:
            r = next((p for p in per_date if p["date"] == d and p["method"] == mth), None)
            cells.append("—" if r is None else
                         f"{fmt_pct(r['scum_reg_miss'])} / {fmt_pct(r['shadow_fp'])} / {fmt_pct(r['land_fp'])}")
        cap = next(p["captures"] for p in per_date if p["date"] == d)
        out.append(f"| {d} | {cap} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True, help="<날짜>/IMG_XXXX_label.npy 가 있는 폴더")
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", nargs="+", default=["unet-s42", "attunet-s31", "unet-s0", "unetse-s17"])
    ap.add_argument("--dates", nargs="*", default=None)
    ap.add_argument("--stride", type=int, default=1, help="캡처 간격 (빠른 확인용)")
    ap.add_argument("--aggregate-only", action="store_true",
                    help="추론을 다시 하지 않고 <out>/per_capture.csv 만 다시 집계한다")
    a = ap.parse_args()

    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    os.makedirs(a.out, exist_ok=True)
    logf = open(os.path.join(a.out, "log.txt"), "a", encoding="utf-8")

    def log(s):
        print(s, flush=True)
        logf.write(s + "\n"); logf.flush()

    nets = [Net(r, dev) for r in a.runs]
    for n in nets:
        log(f"model {n.run}: {n.arch} τ={n.tau:.2f} val={n.val_dates} test={n.test_dates}")

    if a.aggregate_only:
        with open(os.path.join(a.out, "per_capture.csv"), encoding="utf-8-sig") as f:
            all_rows = [{k: (int(v) if k.endswith(("_n", "_hit", "_px")) else v) for k, v in r.items()}
                        for r in csv.DictReader(f)]
        log(f"재집계 · per_capture.csv {len(all_rows)}행")
    else:
        dates = a.dates or sorted(d for d in os.listdir(a.labels) if d.isdigit() and len(d) == 8)
        log(f"촬영일 {len(dates)}개 · 라벨 {a.labels} · {dev}")
        all_rows = []
        for d in dates:
            t0 = time.time()
            rows = run_date(d, a.labels, nets, dev, a.stride, log)
            all_rows += rows
            write_csv(os.path.join(a.out, "per_capture.csv"), all_rows)      # 중간에 죽어도 남는다
            log(f"[{d}] 완료 {len(rows) // max(1, len(nets) * 2 + len(RULE_T))}컷 · {time.time() - t0:.0f}s")

    per_date, summary = aggregate(all_rows)
    write_csv(os.path.join(a.out, "per_date.csv"), per_date)
    write_csv(os.path.join(a.out, "summary.csv"), summary)
    n_caps = len({(r["date"], r["capture"]) for r in all_rows})
    md = markdown(summary, per_date, nets, n_caps)
    with open(os.path.join(a.out, "summary.md"), "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({"splits": SPLITS, "rule_thresholds": RULE_T, "scum_reg": SCUM_REG,
                   "models": [{"run": n.run, "arch": n.arch, "tau": n.tau,
                               "val": n.val_dates, "test": n.test_dates} for n in nets],
                   "summary": summary}, f, ensure_ascii=False, indent=1)
    print(md)


if __name__ == "__main__":
    main()
