# -*- coding: utf-8 -*-
"""ODM 정사영상 vs 기관 All.tif — 위치·반사율·NDCI 를 같은 격자에서 비교한다.

    python src/analysis/odm_vs_official.py 20231006

무엇을 보나
-----------
① 위치 정확도  격자별 SIFT 매칭으로 국소 어긋남(m). 팀 SfM 은 ~30 m 였다.
② 밴드 반사율  물 화소 중앙값 비교. ODM 은 자체 스케일이라 기관과 배율이 다를 수 있다.
③ NDCI        밴드 비율이라 배율에 불변 → **이게 일치해야 뒷단(등급 지도)이 성립**한다.

ODM 밴드 순서는 실행 로그의 `-bands Red,Green,Blue,NIR,Rededge` 를 따른다
(기관 All.tif 는 Blue,Green,Red,RedEdge,NIR 이라 순서가 다르다 — 반드시 맞춰야 한다).
"""

import json
import os
import sys

import numpy as np
import cv2
import rasterio
from rasterio.warp import reproject, Resampling, transform_bounds

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for _c in ("Malgun Gothic", "NanumGothic", "Gulim"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False

from _paths import DERIVED, RAW  # noqa: E402

WORK = os.path.join(DERIVED, "_odm_work")
OUT = os.path.join(DERIVED, "odm_compare")
GSD = 0.5                       # 공통 격자 (m)

# ODM 출력 밴드 순서 (실행 로그 -bands) → 기관 순서(B,G,R,RE,N) 로 옮기는 인덱스
ODM_BANDS = ["Red", "Green", "Blue", "NIR", "Rededge"]
OFF_BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
ODM_TO_OFF = [ODM_BANDS.index({"Blue": "Blue", "Green": "Green", "Red": "Red",
                               "RedEdge": "Rededge", "NIR": "NIR"}[b]) + 1
              for b in OFF_BANDS]          # rasterio 는 1-base


def grid_read(path, band, dst_crs, dst_tr, W, H):
    with rasterio.open(path) as s:
        out = np.full((H, W), np.nan, np.float32)
        reproject(source=rasterio.band(s, band), destination=out,
                  src_transform=s.transform, src_crs=s.crs,
                  dst_transform=dst_tr, dst_crs=dst_crs,
                  resampling=Resampling.bilinear, dst_nodata=np.nan)
    return out


def s8(v):
    f = np.isfinite(v)
    if f.sum() < 100:
        return None
    lo, hi = np.percentile(v[f], [2, 98])
    return np.nan_to_num(np.clip((v - lo) / (hi - lo + 1e-9) * 255, 0, 255)).astype(np.uint8)


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else "20231006"
    odm = os.path.join(DERIVED, "ortho_odm", f"{date}_odm.tif")
    off = os.path.join(RAW, date, "Analysis", "All.tif")
    if not os.path.isfile(odm):
        sys.exit(f"ODM 정사영상이 아직 없습니다: {odm}")
    if not os.path.isfile(off):
        sys.exit(f"기관 All.tif 없음: {off}")
    os.makedirs(OUT, exist_ok=True)

    with rasterio.open(odm) as s:
        crs, b, nb = s.crs, s.bounds, s.count
        print(f"ODM  {s.width}x{s.height} 밴드{nb} {s.crs} · GSD {abs(s.transform.a)*100:.1f}cm")
    with rasterio.open(off) as s:
        print(f"기관 {s.width}x{s.height} 밴드{s.count} {s.crs}")
        off_b = transform_bounds(s.crs, crs, *s.bounds)

    # 공통 격자 = 두 영상 교집합
    L, B = max(b.left, off_b[0]), max(b.bottom, off_b[1])
    R, T = min(b.right, off_b[2]), min(b.top, off_b[3])
    if R <= L or T <= B:
        sys.exit("두 영상이 겹치지 않습니다.")
    W, H = int((R - L) / GSD), int((T - B) / GSD)
    tr = rasterio.transform.from_origin(L, T, GSD, GSD)
    print(f"공통 격자 {W}x{H} @ {GSD}m ({(R-L)/1000:.2f}x{(T-B)/1000:.2f} km)")

    res = {"촬영일": date, "격자": [H, W], "GSD_m": GSD}

    # ── ① 위치 정확도 ──
    A = grid_read(odm, 2, crs, tr, W, H)          # ODM Green
    Bn = grid_read(off, 2, crs, tr, W, H)         # 기관 Green
    print(f"유효 — ODM {np.isfinite(A).mean()*100:.1f}% · 기관 {np.isfinite(Bn).mean()*100:.1f}%")
    sift = cv2.SIFT_create(nfeatures=4000)
    bf = cv2.BFMatcher()
    TILE, STEP = 300, 200
    rows = []
    for y in range(0, H - TILE, STEP):
        for x in range(0, W - TILE, STEP):
            a, bb = A[y:y+TILE, x:x+TILE], Bn[y:y+TILE, x:x+TILE]
            if np.isfinite(a).mean() < 0.6 or np.isfinite(bb).mean() < 0.6:
                continue
            a8, b8 = s8(a), s8(bb)
            if a8 is None or b8 is None:
                continue
            ka, da = sift.detectAndCompute(a8, np.isfinite(a).astype(np.uint8))
            kb, db = sift.detectAndCompute(b8, np.isfinite(bb).astype(np.uint8))
            if da is None or db is None or len(ka) < 12 or len(kb) < 12:
                continue
            m = bf.knnMatch(da, db, k=2)
            good = [p for p, q in m if p.distance < 0.75 * q.distance]
            if len(good) < 8:
                continue
            src = np.float32([ka[g.queryIdx].pt for g in good])
            dst = np.float32([kb[g.trainIdx].pt for g in good])
            M, mask = cv2.estimateAffinePartial2D(src, dst, cv2.RANSAC, ransacReprojThreshold=4.0)
            if M is None or mask.sum() < 6:
                continue
            rows.append((x + TILE//2, y + TILE//2, M[0, 2]*GSD, M[1, 2]*GSD,
                         float(np.hypot(M[0, 2], M[1, 2])*GSD), int(mask.sum())))
    if rows:
        Rr = np.array(rows, float)
        d = Rr[:, 4]
        res["위치어긋남_m"] = {"격자수": len(rows), "중앙": round(float(np.median(d)), 2),
                          "p25": round(float(np.percentile(d, 25)), 2),
                          "p75": round(float(np.percentile(d, 75)), 2),
                          "p90": round(float(np.percentile(d, 90)), 2),
                          "최대": round(float(d.max()), 2)}
        print(f"\n① 위치 어긋남 — 격자 {len(rows)}개 · 중앙 {np.median(d):.2f}m "
              f"(p90 {np.percentile(d,90):.2f}m, 최대 {d.max():.2f}m)")
    else:
        Rr = None
        res["위치어긋남_m"] = None
        print("\n① 위치: 매칭 격자 없음")

    # ── ② 밴드 반사율 · ③ NDCI ──
    o = np.stack([grid_read(odm, ODM_TO_OFF[i], crs, tr, W, H) for i in range(5)]) if nb >= 5 else None
    f = np.stack([grid_read(off, i + 1, crs, tr, W, H) for i in range(5)])
    if o is not None:
        fin = np.all(np.isfinite(o), 0) & np.all(np.isfinite(f), 0)
        with np.errstate(all="ignore"):
            wt = fin & ((f[1] - f[4]) / (f[1] + f[4]) > 0)          # 기관 기준 물
            nd_o = (o[3] - o[2]) / (o[3] + o[2])                    # 주의: 인덱스는 기관 순서
            nd_f = (f[3] - f[2]) / (f[3] + f[2])
        print(f"\n② 물 화소 {int(wt.sum()):,} 기준 밴드 중앙값")
        print(f"{'밴드':>8}{'ODM':>12}{'기관':>12}{'배율':>10}")
        band_rows = []
        for i, nm in enumerate(OFF_BANDS):
            a_, b_ = float(np.nanmedian(o[i][wt])), float(np.nanmedian(f[i][wt]))
            band_rows.append({"밴드": nm, "ODM": round(a_, 5), "기관": round(b_, 5),
                              "배율": round(a_ / b_, 3) if b_ else None})
            print(f"{nm:>8}{a_:12.5f}{b_:12.5f}{(a_/b_ if b_ else float('nan')):10.3f}")
        res["밴드"] = band_rows

        ok = wt & np.isfinite(nd_o) & np.isfinite(nd_f)
        if ok.sum() > 1000:
            r = float(np.corrcoef(nd_o[ok], nd_f[ok])[0, 1])
            from scipy.stats import spearmanr
            rs = float(spearmanr(nd_o[ok], nd_f[ok]).statistic)
            res["NDCI"] = {"n": int(ok.sum()), "Pearson": round(r, 4), "Spearman": round(rs, 4),
                           "ODM중앙": round(float(np.median(nd_o[ok])), 4),
                           "기관중앙": round(float(np.median(nd_f[ok])), 4)}
            print(f"\n③ NDCI 일치 — Pearson {r:.4f} · Spearman {rs:.4f}  "
                  f"(중앙 ODM {np.median(nd_o[ok]):.4f} vs 기관 {np.median(nd_f[ok]):.4f})")
            print("   ★ Spearman 이 높으면 순위가 같다 → 등급 지도가 그대로 성립한다")

        # 그림
        fig, axs = plt.subplots(2, 2, figsize=(14, 12))
        axs[0, 0].imshow(s8(A), cmap="gray")
        if Rr is not None:
            q = axs[0, 0].quiver(Rr[:, 0], Rr[:, 1], Rr[:, 2], -Rr[:, 3], Rr[:, 4],
                                 cmap="jet", scale_units="xy", angles="xy", scale=0.3, width=0.004)
            plt.colorbar(q, ax=axs[0, 0], label="어긋남 (m)")
        axs[0, 0].set_title(f"① 위치 어긋남 (ODM→기관)"
                            + (f"  중앙 {np.median(Rr[:,4]):.2f}m" if Rr is not None else ""), size=12)
        axs[0, 1].scatter(nd_f[ok][::200], nd_o[ok][::200], s=2, alpha=.25, color="#7570b3")
        lim = [np.nanpercentile(nd_f[ok], 1), np.nanpercentile(nd_f[ok], 99)]
        axs[0, 1].plot(lim, lim, "r--", lw=1.4)
        axs[0, 1].set_xlabel("기관 NDCI"); axs[0, 1].set_ylabel("ODM NDCI")
        axs[0, 1].set_title(f"③ NDCI 산점도 · Spearman {rs:.3f}", size=12)
        for ax, v, t in ((axs[1, 0], nd_o, "ODM NDCI"), (axs[1, 1], nd_f, "기관 NDCI")):
            vv = np.where(wt, v, np.nan)
            ax.imshow(vv, cmap="jet", vmin=-0.1, vmax=0.3)
            ax.set_title(t, size=12); ax.set_xticks([]); ax.set_yticks([])
        axs[0, 0].set_xticks([]); axs[0, 0].set_yticks([])
        fig.suptitle(f"ODM vs 기관 정사영상 — {date}", size=15, weight="bold")
        fig.savefig(os.path.join(OUT, f"{date}_비교.png"), dpi=110,
                    bbox_inches="tight", facecolor="white")
        plt.close(fig)

    json.dump(res, open(os.path.join(OUT, f"{date}_비교.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n→ {OUT}/{date}_비교.png · .json")


if __name__ == "__main__":
    main()
