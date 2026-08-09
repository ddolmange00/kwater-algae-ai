# -*- coding: utf-8 -*-
"""임계 4벌 생성 — 상위 5·10·15·20% 각각의 y.u8 을 만든다.

    python src/scripts/make_threshold_variants.py --dry          # 계획만
    python src/scripts/make_threshold_variants.py --calib        # 촬영일별 임계만 계산 (재사용됨)
    python src/scripts/make_threshold_variants.py                # 전부 생성

왜 4벌인가
----------
임계를 하나 고르는 순간 **"그 숫자 근거가 뭐냐"** 를 답해야 한다.
NDCI·greenalgae 두 번 다 그 질문에서 무너졌다(각각 20220831 하루에 의존).
**4벌을 각각 학습시켜 비교하면 그 질문이 사라진다** — 답이 "비교했고 결과는 이렇다"가 된다.

무엇을 만드나
------------
    y_p95.u8   상위  5%   (현행)
    y_p90.u8   상위 10%
    y_p85.u8   상위 15%
    y_p80.u8   상위 20%

**`x.f16`(55GB)은 4벌이 공유한다.** y 만 4개이므로 추가 용량은 5.5GB×4,
gzip 하면 전송은 105MB×4 뿐이다. x/y 를 분리해 둔 설계가 여기서 회수된다.

**`label.npy` 는 건드리지 않는다.** 라벨을 메모리에서 계산해 바로 y 에 쓴다 —
현행 라벨(라벨러가 보는 것)과 실험용 4벌이 섞이지 않게.

주의
----
`NDCI_MIN = 0.0` 하한은 4벌 모두에 그대로 적용된다(물리적 하한이라 실험 변수가 아니다).
따라서 녹조가 적은 날은 p_hi 를 낮춰도 면적이 목표만큼 안 늘어난다 — 그게 정상이다.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

#  src/scripts/*.py 는 dirname 3번 (CLAUDE.md 경로 규약)
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = os.path.join(PROJ, "apps", "algae_labeler", "tools")
sys.path.insert(0, TOOLS)

import algae_rule                                    # noqa: E402
from preprocess import calibrate_threshold, _ndci_full   # noqa: E402

SRC = os.path.join(PROJ, "data", "02_interim")
OUT = os.path.join(PROJ, "data", "06_dataset", "algae_v1")
CALIB = os.path.join(OUT, "threshold_variants.json")

# (이름, p_hi) — p_hi 95 = 상위 5%
VARIANTS = [("p95", 95), ("p90", 90), ("p85", 85), ("p80", 80)]

H, W = 880, 1200


def frames_of(date):
    p = os.path.join(SRC, date)
    return sorted(f for f in os.listdir(p) if f.endswith("_draft.npy"))


def load_index():
    p = os.path.join(OUT, "index.json")
    if not os.path.exists(p):
        print(f"[중단] index.json 이 없다: {p}\n       make_dataset.py 를 먼저 돌릴 것.")
        sys.exit(1)
    return json.load(open(p, encoding="utf-8"))


def do_calib(dates):
    """촬영일 × 변형별 임계를 이분탐색으로 구해 저장한다 (비싸므로 한 번만)."""
    out = json.load(open(CALIB, encoding="utf-8")) if os.path.exists(CALIB) else {}
    t0 = time.time()
    for i, d in enumerate(dates, 1):
        drafts = frames_of(d)
        out.setdefault(d, {})
        for name, p_hi in VARIANTS:
            if name in out[d]:
                continue
            target = 100 - p_hi                       # p_hi=95 → 상위 5%
            r = calibrate_threshold(os.path.join(SRC, d), drafts, target)
            if r is None:
                print(f"  {d} {name}: 표본 부족 — 건너뜀")
                continue
            t, got, n = r
            eff = max(t, algae_rule.NDCI_MIN)         # 물리적 하한
            out[d][name] = {"thresh": t, "effective": eff, "achieved_pct": round(got, 3),
                            "target_pct": target, "n_samples": n}
            flag = "  ← 하한에 걸림" if t < algae_rule.NDCI_MIN else ""
            print(f"  {d} {name}(상위{target}%): 임계 {t:+.4f} → 실효 {eff:+.4f} "
                  f"· 달성 {got:5.2f}%{flag}", flush=True)
        json.dump(out, open(CALIB, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        el = time.time() - t0
        print(f"  [{i}/{len(dates)}] {el:.0f}s (남은 약 {el/i*(len(dates)-i):.0f}s)", flush=True)
    return out


def build(name, calib, idx):
    """변형 하나의 y_<name>.u8 을 만든다. index.json 의 프레임 순서를 그대로 따른다."""
    rows = idx["frames"]
    n = len(rows)
    p = os.path.join(OUT, f"y_{name}.u8")
    ym = np.lib.format.open_memmap(p, mode="w+", dtype=np.uint8, shape=(n, H, W))
    t0 = time.time()
    cnt = np.zeros(256, np.int64)
    for k, r in enumerate(rows):
        d, base = r["date"], r["frame"]
        st = os.path.join(SRC, d, base)
        c = (calib.get(d) or {}).get(name)
        if c is None:                                  # 임계가 없으면 현행 라벨을 그대로
            ym[k] = np.load(st + "_label.npy")
        else:
            x = np.load(st + "_x.npy").astype(np.float32)
            valid = np.load(st + "_valid.npy").astype(bool)
            ep = st + "_edit.npy"
            edit = (np.load(ep).astype(np.uint8) if os.path.exists(ep)
                    else np.zeros(valid.shape, np.uint8))
            ym[k] = algae_rule.compute_label(_ndci_full(x), valid, edit, c["thresh"])
        cnt += np.bincount(np.asarray(ym[k]).ravel(), minlength=256)
        if (k + 1) % 500 == 0 or k + 1 == n:
            el = time.time() - t0
            print(f"    [{k+1:>5}/{n}] {el:5.0f}s (남은 약 {el/(k+1)*(n-k-1):.0f}s)", flush=True)
    ym.flush(); del ym
    tot = cnt.sum(); val = cnt[0] + cnt[1]
    print(f"  → y_{name}.u8  {os.path.getsize(p)/1e9:.2f} GB · "
          f"0 {cnt[0]/tot*100:.2f}% · 1 {cnt[1]/tot*100:.2f}% · 255 {cnt[255]/tot*100:.2f}%"
          f"  (유효화소 중 녹조 {cnt[1]/max(val,1)*100:.3f}%)")
    return {"file": f"y_{name}.u8", "algae_pct_of_valid": round(cnt[1] / max(val, 1) * 100, 4),
            "counts": {"0": int(cnt[0]), "1": int(cnt[1]), "255": int(cnt[255])}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--calib", action="store_true", help="임계 계산만 하고 끝낸다")
    ap.add_argument("--only", help="변형 하나만 (p95/p90/p85/p80)")
    a = ap.parse_args()

    idx = load_index()
    dates = sorted({r["date"] for r in idx["frames"]})
    n = len(idx["frames"])

    print(f"프레임 {n:,}장 · 촬영일 {len(dates)}일")
    print(f"변형 {len(VARIANTS)}벌: " + " · ".join(f"{nm}(상위{100-p}%)" for nm, p in VARIANTS))
    print(f"산출 {OUT}")
    print(f"  y_*.u8 각 {n*H*W/1e9:.2f} GB × {len(VARIANTS)} = {n*H*W*len(VARIANTS)/1e9:.1f} GB")
    print(f"  x.f16 은 4벌이 공유한다 (재생성·재전송 없음)")
    if a.dry:
        done = json.load(open(CALIB, encoding="utf-8")) if os.path.exists(CALIB) else {}
        have = sum(1 for d in dates for nm, _ in VARIANTS if (done.get(d) or {}).get(nm))
        print(f"\n임계 캘리브레이션 {have}/{len(dates)*len(VARIANTS)} 완료")
        print("\n(--dry — 아무것도 쓰지 않았다)")
        return

    print("\n[1] 촬영일별 임계 캘리브레이션")
    calib = do_calib(dates)
    if a.calib:
        print(f"\n임계만 저장했다: {CALIB}")
        return

    print("\n[2] y_*.u8 생성")
    meta = {}
    for name, p_hi in VARIANTS:
        if a.only and name != a.only:
            continue
        print(f"  · {name} (상위 {100-p_hi}%)")
        meta[name] = build(name, calib, idx)
    mp = os.path.join(OUT, "variants.json")
    json.dump({"variants": meta, "calib": CALIB}, open(mp, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n[완료] {mp}")
    print("  학습:  python src/scripts/train_seg.py --data <경로> --labels y_p90.u8 --name p90")


if __name__ == "__main__":
    main()
