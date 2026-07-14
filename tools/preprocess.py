# -*- coding: utf-8 -*-
"""전처리: raw 5밴드 TIFF → 라벨링 앱이 읽을 재료 (docs/DESIGN.md §3).

    python tools/preprocess.py 20221011 --out ./dataset --stride 3

    ⓐ 캡처 매칭        ★ **EXIF 촬영시각으로** 묶는다. 파일 번호를 믿지 말 것
    ⓑ 패널 프레임 제외   ★ **GPS 고도로** 거른다. 파일 번호를 믿지 말 것
    ⓒ 방사보정          비네팅 · 행 그래디언트 · 노출 · ISO
    ⓓ 반사율 변환       패널로 교정한 DLS 일사센서 → 촬영일 간 조도 보정
    ⓔ 캡처별 밴드 정합   위상상관 (렌즈 시차. 캡처마다 다르다)
    ⓕ 수식 초안 생성     NDWI 물분리 → 물에만 NDCI      ← 수식은 여기까지다

출력  <out>/<date>/IMG_XXXX_x.npy       float16 (5,H,W)  반사율 [B,G,R,RE,NIR]
                   IMG_XXXX_draft.npy   float32 (H,W)    NDCI. 물 아님 = NaN
                   IMG_XXXX_valid.npy   bool    (H,W)    정합 가장자리 제외
      <out>/<date>/_meta.json           붓 기본값 · 패널 교정계수 · 정합 로그

이 뒤로 수식은 프로젝트에서 사라진다. 사람이 `tools/label_gui.py` 로 초안을 고치면
`greenalgae/` 는 정답 .npy 만 읽는다.
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import coreg, manifest, micasense, panel
from tools.micasense import BAND_ORDER, radiance

NDWI_THR = 0.0          # 물 분리 임계 (K-water 산출물과 동일 — DATA.md 에서 97.4% 재현 확인)


# ────────────────────── ⓑ 패널 프레임 제외 ──────────────────────
def select_flight(rows, drop_below: float = 50.0):
    """비행 중 캡처만 남긴다.

    **파일 번호로는 못 거른다.** 실측: `IMG_0178` 은 번호가 뒤인데 촬영시각은 비행 시작 *전*이다
    (지상 패널 촬영) — DATA.md.

    **고도로 거른다.** 비행 프레임은 순항고도에 몰려 있고, 패널·부팅 프레임은 지상이라 뚝 떨어진다.
    실측(20221011): 비행 485~496m · 패널 92~98m · 부팅 52m.
    """
    alts = np.array([r["alt"] for r in rows], float)
    fin = np.isfinite(alts)
    if fin.sum() < 5:
        return rows, [], float("nan")
    cruise = float(np.median(alts[fin]))
    cutoff = cruise - drop_below
    keep = [r for r in rows if np.isfinite(r["alt"]) and r["alt"] >= cutoff]
    drop = [r for r in rows if not (np.isfinite(r["alt"]) and r["alt"] >= cutoff)]
    return keep, drop, cruise


def check_gps(entries) -> None:
    """★ 안전장치: 매칭이 틀리면 여기서 멈춘다.

    한 캡처의 5밴드는 GPS 가 같아야 한다 (렌즈는 몇 cm 떨어져 있을 뿐이다).
    파일 번호로 묶으면 어긋난 날짜에서 79~167m 벌어진다 (DATA.md ⑤).
    """
    worst, wc = 0.0, None
    for e in entries:
        pts = []
        for b in BAND_ORDER:
            p, _ = manifest._gps_alt(e[b])
            if p:
                pts.append(p)
        if len(pts) == 5:
            s = manifest._spread_m(pts)
            if s > worst:
                worst, wc = s, e["cid"]
    if worst > manifest.GPS_TOL_M:
        raise SystemExit(
            f"🔴 캡처 매칭이 틀렸다. IMG_{wc} 의 5밴드 GPS 가 {worst:.1f}m 벌어져 있다"
            f" (허용 {manifest.GPS_TOL_M}m).\n"
            f"   매니페스트를 다시 만들 것:  python tools/manifest.py")
    return worst


# ────────────────────── ⓒⓓ 반사율 (패널 교정 반영) ──────────────────────
def stack_reflectance(cap, k=None) -> np.ndarray:
    """(5,H,W) float32 반사율.  ρ = π·L / (k_b · E_dls)

    k 는 패널에서 구한 밴드별 DLS 교정계수 (tools/panel.py).
    없으면 DLS 를 그대로 쓴다 — **밴드 스케일이 어긋나 NDCI 가 부정확해진다.**
    """
    out = np.empty((5, *cap.metas[BAND_ORDER[0]].dn.shape), np.float32)
    for i, b in enumerate(BAND_ORDER):
        m = cap.metas[b]
        L = radiance(m)
        if m.irradiance is None:
            out[i] = L                                       # DLS 없음 → radiance 그대로
        else:
            e = m.irradiance * (1.0 if k is None else float(k[i]))
            out[i] = L * math.pi / e
    return out


# ────────────────────── ⓕ 수식 초안 (수식은 여기가 끝) ──────────────────────
def _boxmean(a: np.ndarray, k: int, valid: np.ndarray) -> np.ndarray:
    """valid 화소만 쓰는 k×k 평균 (적분영상)."""
    if k <= 1:
        return a
    m = valid.astype(np.float64)
    x = np.where(valid, a, 0.0).astype(np.float64)
    cs = np.pad(np.cumsum(np.cumsum(x, 0), 1), ((1, 0), (1, 0)))
    cn = np.pad(np.cumsum(np.cumsum(m, 0), 1), ((1, 0), (1, 0)))
    H, W = a.shape
    r = k // 2
    y0 = np.clip(np.arange(H) - r, 0, H); y1 = np.clip(np.arange(H) + r + 1, 0, H)
    x0 = np.clip(np.arange(W) - r, 0, W); x1 = np.clip(np.arange(W) + r + 1, 0, W)

    def win(c):
        return c[np.ix_(y1, x1)] - c[np.ix_(y0, x1)] - c[np.ix_(y1, x0)] + c[np.ix_(y0, x0)]

    s, n = win(cs), win(cn)
    return np.where(n > 0, s / np.maximum(n, 1e-9), np.nan)


def make_draft(x: np.ndarray, valid: np.ndarray, smooth: int = 5) -> np.ndarray:
    """반사율 (5,H,W) → NDCI 초안 (H,W). 물 아님 = NaN.

    NDWI = (Green − NIR)/(Green + NIR) > 0        → 물
    NDCI = (RedEdge − Red)/(RedEdge + Red)        → 클로로필 지수 (물에만)

    ★ **나누기 전에 밴드를 평활한다.** 이게 없으면 NDCI 가 사실상 순수 노이즈다.

      물은 반사율이 3~4% 밖에 안 되고, Red·RedEdge 는 ISO 800 이라 가장 시끄럽다.
      실측(20221011, IMG_0017 물 영역):

          Red 0.0387   RedEdge 0.0368
          분자 |RE−R| = 0.0048   ←  분모 (RE+R) = 0.0756 의 6%

      **작은 차이를 작은 합으로 나누니 노이즈가 증폭된다.** 결과:

          평활 없음:  인접화소 NDCI 차이 0.063  /  물 NDCI 신호 폭 0.251  → SNR ≈ 0.6
          5×5 평활 :  인접화소 NDCI 차이 0.006  /  물 NDCI 신호 폭 0.075

      ⚠️ **지수를 낸 뒤에 평활하면 안 된다.** 이미 증폭된 노이즈를 뭉개는 거라
         덩어리(블록) 아티팩트가 생긴다. **나누기 전에** 밴드를 평활해야 한다.

      GSD 25.9cm 라 5×5 = 약 1.3m. 녹조 덩어리는 그보다 훨씬 크므로 신호는 안 잃는다.

      ※ K-water 산출물(`All.tif`)도 평활 없이 계산해 똑같이 노이지하다
        (인접차이 0.056, 신호폭 0.258 — 우리 raw 와 거의 같다). 그쪽 산출물의 한계다.

    ⚠️ 이 초안은 **정답이 아니다.** 나무·정반사·콘크리트·그림자를 녹조로 오인하고,
       스컴은 NDWI 가 걷어내서 아예 빠져 있다. **사람이 고치라고 깔아주는 밑그림이다.**
    """
    bands = [_boxmean(x[i].astype(np.float64), smooth, valid) for i in range(5)]
    B, G, R, RE, NIR = bands

    d = G + NIR
    ndwi = np.divide(G - NIR, d, out=np.full_like(d, -1.0), where=np.abs(d) > 1e-9)
    water = (ndwi > NDWI_THR) & valid & np.isfinite(ndwi)

    d = RE + R
    ndci = np.divide(RE - R, d, out=np.full_like(d, np.nan), where=np.abs(d) > 1e-9)
    ndci = np.clip(ndci, -1.0, 1.0)

    return np.where(water, ndci, np.nan).astype(np.float32)


# ────────────────────────────── main ──────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", help="촬영일 폴더명 (예: 20221011)")
    ap.add_argument("--raw", default="./data/raw_kwater/daecheong_hoenam_2022")
    ap.add_argument("--out", default="./dataset")
    ap.add_argument("--stride", type=int, default=1,
                    help="N장마다 1장. 프레임 중첩이 70~80%%라 3~4 를 권장한다")
    ap.add_argument("--limit", type=int, default=0, help="테스트용: 앞의 N장만")
    ap.add_argument("--drop-below", type=float, default=50.0,
                    help="순항고도보다 이만큼(m) 낮으면 패널/지상 프레임으로 보고 제외")
    ap.add_argument("--smooth", type=int, default=5,
                    help="초안 생성 전 밴드 평활 커널 (px). ★ 없으면 NDCI 가 노이즈다")
    ap.add_argument("--max-shift", type=int, default=48, help="사전값 탐색 범위 (px)")
    ap.add_argument("--window", type=int, default=10, help="사전값 주변 미세탐색 범위 (px)")
    ap.add_argument("--prior-n", type=int, default=16, help="사전값 추정에 쓸 표본 캡처 수")
    ap.add_argument("--tol", type=float, default=micasense.CAPTURE_TOL,
                    help="같은 캡처로 볼 촬영시각 허용오차 (초)")
    ap.add_argument("--manifests", default="./manifests", help="캡처 매니페스트 폴더")
    a = ap.parse_args()

    date_dir = os.path.join(a.raw, a.date)
    if not os.path.isdir(date_dir):
        raise SystemExit(f"촬영일 폴더가 없다: {date_dir}")
    out_dir = os.path.join(a.out, a.date)
    os.makedirs(out_dir, exist_ok=True)

    # ── ⓐ 매니페스트: "이 5개 파일이 한 캡처다" (촬영시각 매칭 결과) ──────
    print(f"[{a.date}] ⓐ 캡처 매니페스트")
    n_files = len(micasense.list_capture_ids(date_dir))
    mpath = os.path.join(a.manifests, f"{a.date}.csv")
    caps = manifest.ensure(date_dir, mpath, a.tol)
    mism = sum(1 for e in caps if not e["numbering_ok"])
    print(f"  파일 {n_files}장 → 캡처 {len(caps)}장")

    worst = check_gps(caps)          # ★ 매칭이 틀리면 여기서 멈춘다
    print(f"  ✅ GPS 검증 통과 — 5밴드 이격 최대 {worst:.2f}m")

    # ── ⓑ 패널/지상 프레임 제외 ──────────────────────────────────
    print("\nⓑ 패널·지상 프레임 제외 (GPS 고도)")
    rows = [{"cid": e["cid"], "alt": e["alt"], "dt": e["dt"], "entry": e} for e in caps]
    keep, drop, cruise = select_flight(rows, a.drop_below)
    print(f"  순항고도 중앙값 {cruise:.1f}m → cutoff {cruise - a.drop_below:.1f}m")
    print(f"  비행 {len(keep)}장 / 제외 {len(drop)}장")
    for r in drop:
        print(f"    제외  IMG_{r['cid']}  alt={r['alt']:.1f}m  {r['dt']}")

    # ── ⓓ 패널로 DLS 를 밴드별 교정 ────────────────────────────────
    print("\nⓓ 패널 보정 (제외된 지상 프레임에서 패널을 찾는다)")
    pcaps = [micasense.read_matched(r["entry"]) for r in drop]
    k, prep = panel.dls_gain(pcaps) if pcaps else (None, [])
    print(panel.format_report(k, prep))
    if k is None:
        print("  ⚠️  패널 보정 없이 진행. 밴드 스케일이 어긋나 NDCI 가 부정확해진다.")

    if a.stride > 1:
        keep = keep[:: a.stride]
        print(f"\n  stride {a.stride} → {len(keep)}장 처리 (프레임 중첩 70~80%%)")
    if a.limit:
        keep = keep[: a.limit]

    # ── ⓔ-1 밴드 정합 사전값 (표본에서) ────────────────────────────
    # 시차는 렌즈 배치와 비행고도로 정해진다 → **촬영일 안에서는 거의 일정하다.**
    # 반면 개별 프레임의 위상상관은 **텍스처가 없으면 실패한다** (개활 수면·저대비).
    # 실측: 프레임마다 따로 잡았더니 RedEdge 가 −42 ~ +47 로 튀었다.
    # → 표본 중앙값으로 사전값을 잡고, 본 처리에서는 그 근처만 좁게 본다.
    names = ["Blue", "Green", "Red", "RedEdge", "NIR"]
    ns = min(a.prior_n, len(keep))
    samp = keep[:: max(1, len(keep) // ns)][:ns]
    print(f"\nⓔ-1 밴드 정합 사전값 (표본 {len(samp)}장)")
    stacks = [stack_reflectance(micasense.read_matched(r["entry"]), k) for r in samp]
    prior = coreg.estimate_prior(stacks, a.max_shift)
    del stacks
    print("  " + "   ".join(f"{names[b]} {prior[b]}" for b in range(5)))

    # ── ⓒⓔⓕ 본 처리 ──────────────────────────────────────────────
    print(f"\nⓒⓔⓕ 방사보정 → 정합 → 초안   ({len(keep)}장)")
    t0 = time.time()
    shift_log, ndci_pool, no_dls, ok = [], [], 0, 0

    for i, r in enumerate(keep, 1):
        cap = micasense.read_matched(r["entry"])
        if not cap.has_dls:
            no_dls += 1
        cid = r["cid"]

        x = stack_reflectance(cap, k)                                        # ⓒⓓ
        x, valid, shifts = coreg.coregister(x, a.max_shift, prior, a.window)  # ⓔ
        draft = make_draft(x, valid, a.smooth)                               # ⓕ

        np.save(os.path.join(out_dir, f"IMG_{cid}_x.npy"), x.astype(np.float16))
        np.save(os.path.join(out_dir, f"IMG_{cid}_draft.npy"), draft)
        np.save(os.path.join(out_dir, f"IMG_{cid}_valid.npy"), valid)

        shift_log.append(shifts)
        w = np.isfinite(draft)
        if w.any():
            v = draft[w]
            rng = np.random.RandomState(0)
            ndci_pool.append(v[rng.choice(v.size, min(v.size, 20000), replace=False)])
        ok += 1
        if i % 20 == 0 or i == len(keep):
            print(f"  [{i}/{len(keep)}] IMG_{cid}  물 {100*w.mean():5.1f}%  "
                  f"({time.time()-t0:.0f}s)")

    if not ok:
        raise SystemExit("처리된 캡처가 없다")

    print(f"\n밴드 정합 (Red 기준, {ok}캡처)")
    print(coreg.summarize(shift_log))

    pool = np.concatenate(ndci_pool) if ndci_pool else np.array([0.0])
    q = {f"p{p}": float(np.percentile(pool, p)) for p in (5, 25, 50, 75, 90, 95, 99)}
    meta = {
        "date": a.date,
        "captures": ok,
        "captures_in_manifest": len(caps),
        "files": n_files,
        "mismatched_numbering": mism,
        "manifest": mpath.replace("\\", "/"),
        "excluded": [{"cid": r["cid"], "alt": r["alt"], "dt": r["dt"]} for r in drop],
        "cruise_altitude": cruise,
        "stride": a.stride,
        "dls_missing": no_dls,
        "panel_dls_gain": (None if k is None else [float(v) for v in k]),
        "coreg_prior": {names[b]: list(prior[b]) for b in range(5)},
        "draft_smooth": a.smooth,
        "ndci": q,
        # 라벨링 붓 기본값 (docs/DESIGN.md §3). GUI 에서 조정 가능.
        "brush": {
            "offsets": [0.05, 0.10, 0.15],     # +1 / +2 / +3 단계
            "base_level": q["p50"],            # 물 복원 시 기본값
            "scum_level": q["p99"],            # 스컴 = 상한 고정값 (포화라 연속성이 없다)
            # ★ 히트맵 색 범위는 **고정**한다. 날짜 분포에 자동으로 늘리면
            #   맑은 물의 미세한 변동까지 무지개로 펼쳐져 노이즈처럼 보인다.
            #   0 = 클로로필 신호 없음(맑은 물) · 0.20 = 짙은 녹조.
            #   고정이라 촬영일끼리 색을 비교할 수 있다.
            "vmin": 0.0, "vmax": 0.20,
        },
    }
    with open(os.path.join(out_dir, "_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    if no_dls:
        print(f"\n⚠️  DLS 없는 캡처 {no_dls}장 — 촬영일 간 비교가 어긋난다.")

    sz = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    print(f"\n완료  {ok}캡처  {time.time()-t0:.0f}s  {sz/1e9:.2f}GB → {out_dir}")
    print(f"NDCI(물)  p05 {q['p5']:+.3f}  p50 {q['p50']:+.3f}  "
          f"p95 {q['p95']:+.3f}  p99 {q['p99']:+.3f}")
    print(f"\n다음:  python tools/label_gui.py --data {out_dir}")


if __name__ == "__main__":
    main()
