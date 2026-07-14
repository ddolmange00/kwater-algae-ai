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
import tifffile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import coreg, micasense, panel
from tools.micasense import BAND_ORDER, radiance

NDWI_THR = 0.0          # 물 분리 임계 (K-water 산출물과 동일 — DATA.md 에서 97.4% 재현 확인)


# ────────────────────── ⓑ 패널 프레임 제외 ──────────────────────
def scan_altitudes(caps):
    """캡처별 GPS 고도 (픽셀은 안 읽는다)."""
    rows = []
    for e in caps:
        with tifffile.TiffFile(e["Red"]) as t:
            tags = t.pages[0].tags
            ex = dict(tags["ExifTag"].value) if "ExifTag" in tags else {}
            alt = float("nan")
            if "GPSTag" in tags:
                g = dict(tags["GPSTag"].value)
                if "GPSAltitude" in g:
                    alt = micasense._ratio(g["GPSAltitude"])
        rows.append({"cid": e["cid"], "alt": alt,
                     "dt": str(ex.get("DateTimeOriginal", "")), "entry": e})
    return rows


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
def make_draft(x: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """반사율 (5,H,W) → NDCI 초안 (H,W). 물 아님 = NaN.

    NDWI = (Green − NIR)/(Green + NIR) > 0        → 물
    NDCI = (RedEdge − Red)/(RedEdge + Red)        → 클로로필 지수 (물에만)

    ⚠️ 이 초안은 **정답이 아니다.** 나무·정반사·콘크리트·그림자를 녹조로 오인하고,
       스컴은 NDWI 가 걷어내서 아예 빠져 있다. **사람이 고치라고 깔아주는 밑그림이다.**
    """
    B, G, R, RE, NIR = [x[i].astype(np.float64) for i in range(5)]

    d = G + NIR
    ndwi = np.divide(G - NIR, d, out=np.full_like(d, -1.0), where=np.abs(d) > 1e-9)
    water = (ndwi > NDWI_THR) & valid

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
    ap.add_argument("--max-shift", type=int, default=48, help="밴드 정합 탐색 범위 (px)")
    ap.add_argument("--tol", type=float, default=micasense.CAPTURE_TOL,
                    help="같은 캡처로 볼 촬영시각 허용오차 (초)")
    a = ap.parse_args()

    date_dir = os.path.join(a.raw, a.date)
    if not os.path.isdir(date_dir):
        raise SystemExit(f"촬영일 폴더가 없다: {date_dir}")
    out_dir = os.path.join(a.out, a.date)
    os.makedirs(out_dir, exist_ok=True)

    # ── ⓐ 촬영시각으로 5밴드를 묶는다 ──────────────────────────────
    print(f"[{a.date}] ⓐ 캡처 매칭 (EXIF 촬영시각)")
    n_files = len(micasense.list_capture_ids(date_dir))
    caps = micasense.match_captures(date_dir, a.tol)
    print(f"  파일번호 기준 {n_files}장 → 시각 매칭 {len(caps)}장")
    mism = sum(1 for e in caps
               if any(os.path.basename(e[b]).split("_")[1] != e["cid"] for b in BAND_ORDER))
    if mism:
        print(f"  🔴 파일번호가 어긋난 캡처 {mism}장 "
              f"— 번호로 묶었으면 밴드가 다른 지점이 됐다 (DATA.md)")
    if not caps:
        raise SystemExit("매칭된 캡처가 없다")

    # ── ⓑ 패널/지상 프레임 제외 ──────────────────────────────────
    print("\nⓑ 패널·지상 프레임 제외 (GPS 고도)")
    rows = scan_altitudes(caps)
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

    # ── ⓒⓔⓕ 본 처리 ──────────────────────────────────────────────
    print(f"\nⓒⓔⓕ 방사보정 → 정합 → 초안   ({len(keep)}장)")
    t0 = time.time()
    shift_log, ndci_pool, no_dls, ok = [], [], 0, 0

    for i, r in enumerate(keep, 1):
        cap = micasense.read_matched(r["entry"])
        if not cap.has_dls:
            no_dls += 1
        cid = r["cid"]

        x = stack_reflectance(cap, k)                                   # ⓒⓓ
        x, valid, shifts = coreg.coregister(x, a.max_shift)             # ⓔ
        draft = make_draft(x, valid)                                    # ⓕ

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
        "matched": len(caps),
        "files": n_files,
        "mismatched_numbering": mism,
        "excluded": [{"cid": r["cid"], "alt": r["alt"], "dt": r["dt"]} for r in drop],
        "cruise_altitude": cruise,
        "stride": a.stride,
        "dls_missing": no_dls,
        "panel_dls_gain": (None if k is None else [float(v) for v in k]),
        "ndci": q,
        # 라벨링 붓 기본값 (docs/DESIGN.md §3). GUI 에서 조정 가능.
        "brush": {
            "offsets": [0.05, 0.10, 0.15],     # +1 / +2 / +3 단계
            "base_level": q["p50"],            # 물 복원 시 기본값
            "scum_level": q["p99"],            # 스컴 = 상한 고정값 (포화라 연속성이 없다)
            "vmin": q["p5"], "vmax": q["p95"],  # 히트맵 색 범위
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
