# -*- coding: utf-8 -*-
r"""자체 모자이크를 외주 정사영상(Analysis/All.tif)과 기하 비교한다.

    python v1/tools/mosaic_check.py 20221013

우리 모자이크가 맞게 붙었는지 확인할 독립 기준이 필요하다. 같은 구역의 Metashape 정사영상이
원본 폴더에 있으므로 이걸 기준으로 쓴다.

    비교 대상 = **기하(위치)뿐**이다. 값은 비교하면 안 된다 — All.tif 는 방사보정이 우리
    전처리와 달라서(밴드별 배율 0.29~1.67배) NDCI 자체가 어긋난다. docs/MOSAIC.md §8.

방법: 양쪽에서 물마스크를 뽑아 같은 격자에 올리고 IoU 와 호안선 어긋남을 잰다.
      물마스크는 지형에서 가장 뚜렷하고 큰 구조라 정합 오차가 그대로 드러난다.
"""
import argparse
import math
import os

import numpy as np
import tifffile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # v1/tools/ → 저장소 루트
# raw 이사가 끝나 data/raw_kwater/daecheong_hoenam_2022/<촬영일> 에 있다. 옛 위치도 남겨 둔다.
DEFAULT_RAW = next((c for c in (os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"),
                                os.path.join(ROOT, "data"),
                                os.path.join(ROOT, "(대청회남) 2022년 다중분광영상"))
                    if os.path.isdir(c)), os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"))


def geokeys(page):
    """GeoTIFF 태그 → (x0, y_top, sx, sy). 좌상단 픽셀의 바깥 모서리와 픽셀 크기."""
    sx, sy, _ = page.tags[33550].value
    tp = page.tags[33922].value
    return tp[3], tp[4], sx, sy


def utm52n_np(lat, lon):
    """WGS84 → UTM 52N. 벡터화 (mosaic.utm52n 의 배열판)."""
    a, f = 6378137.0, 1 / 298.257223563
    e2, n = f * (2 - f), f / (2 - f)
    k0, lon0 = 0.9996, math.radians(129.0)
    A = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    al = [n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16,
          13 * n ** 2 / 48 - 3 * n ** 3 / 5,
          61 * n ** 3 / 240]
    ph, la = np.radians(lat), np.radians(lon)
    t = np.sinh(np.arctanh(np.sin(ph)) -
                math.sqrt(e2) * np.arctanh(math.sqrt(e2) * np.sin(ph)))
    xi = np.arctan(t / np.cos(la - lon0))
    eta = np.arctanh(np.sin(la - lon0) / np.sqrt(1 + t * t))
    E = 500000 + k0 * A * (eta + sum(al[j] * np.cos(2 * (j + 1) * xi) *
                                     np.sinh(2 * (j + 1) * eta) for j in range(3)))
    N = k0 * A * (xi + sum(al[j] * np.sin(2 * (j + 1) * xi) *
                           np.cosh(2 * (j + 1) * eta) for j in range(3)))
    return E, N


def local_shifts(ours, theirs, water=None, patch=128, step=64, min_valid=0.6):
    """패치별 위상상관으로 국소 어긋남을 잰다 — 정합 품질의 직접 측정치.

    마스크 IoU 는 임계값 차이에 오염된다(외주는 boundary.tif 로 호수를 잘라내 물이 더 적다).
    영상끼리 직접 상관을 보면 순수하게 '같은 지형이 몇 미터 어긋나 있나'만 남는다.

    반환 열: [x, y, dx, dy, 상관응답, 물비율]
    물비율을 같이 내는 이유 — 우리 모자이크는 호모그래피 평면을 **수면**에 맞춘다. 육상은
    기복 시차 때문에 원래 안 맞는 게 정상이고, 우리가 필요한 건 수면이다. 둘을 섞어 재면
    육상 오차가 결론을 지배한다.
    """
    import cv2
    H, W = ours.shape
    out = []
    win = cv2.createHanningWindow((patch, patch), cv2.CV_64F)
    for y in range(0, H - patch + 1, step):
        for x in range(0, W - patch + 1, step):
            a = ours[y:y + patch, x:x + patch]
            b = theirs[y:y + patch, x:x + patch]
            if np.isfinite(a).mean() < min_valid or np.isfinite(b).mean() < min_valid:
                continue
            a = np.nan_to_num(a, nan=float(np.nanmean(a)))
            b = np.nan_to_num(b, nan=float(np.nanmean(b)))
            if a.std() < 1e-3 or b.std() < 1e-3:      # 질감 없는 균질면 → 상관 무의미
                continue
            a = (a - a.mean()) / a.std()
            b = (b - b.mean()) / b.std()
            (dx, dy), resp = cv2.phaseCorrelate(np.float64(a), np.float64(b), win)
            wf = float(water[y:y + patch, x:x + patch].mean()) if water is not None else np.nan
            out.append((x + patch / 2, y + patch / 2, dx, dy, resp, wf))
    return np.array(out) if out else np.zeros((0, 6))


def shift_search(a, b, rng=40):
    """b 를 정수 화소로 옮겨가며 a 와의 IoU 가 최대인 이동량을 찾는다 (계통 오프셋 측정)."""
    best = (-1.0, 0, 0)
    H, W = a.shape
    for dy in range(-rng, rng + 1, 2):
        for dx in range(-rng, rng + 1, 2):
            bs = np.roll(np.roll(b, dy, 0), dx, 1)
            m = np.zeros_like(a)
            ys, ye = max(0, dy), min(H, H + dy)
            xs, xe = max(0, dx), min(W, W + dx)
            m[ys:ye, xs:xe] = 1
            inter = (a & bs & (m > 0)).sum()
            union = ((a | bs) & (m > 0)).sum()
            iou = inter / max(union, 1)
            if iou > best[0]:
                best = (iou, dx, dy)
    return best


def main():
    ap = argparse.ArgumentParser(description="자체 모자이크 ↔ 외주 정사영상 기하 비교")
    ap.add_argument("date")
    ap.add_argument("--raw", default=DEFAULT_RAW)
    ap.add_argument("--mosaic", default="./mosaic")
    ap.add_argument("--source", default="ndci")
    ap.add_argument("--png", default=None)
    a = ap.parse_args()

    md = os.path.join(a.mosaic, a.date)
    with tifffile.TiffFile(os.path.join(md, f"{a.source}_median.tif")) as t:
        ours = t.pages[0].asarray()
        x0, y_top, cell, _ = geokeys(t.pages[0])
    cnt = tifffile.imread(os.path.join(md, f"{a.source}_median_count.tif"))
    Hg, Wg = cnt.shape
    covered = cnt > 0
    ours_water = covered & np.isfinite(ours)      # NDCI 는 물에서만 값이 있다
    print(f"[우리] {Wg}x{Hg} @ {cell} m  원점 E{x0:.0f} N{y_top:.0f} (UTM52N)")
    print(f"       커버 {covered.sum():,}셀 ({covered.sum()*cell*cell/1e6:.2f} km²)  "
          f"물 {ours_water.sum()*cell*cell/1e6:.2f} km²")

    # ── 외주 물마스크를 우리 격자에 올린다 (전방 변환만 쓴다: lat/lon → UTM) ──
    vp = os.path.join(a.raw, a.date, "Analysis", "ndwi_b.tif")
    with tifffile.TiffFile(vp) as t:
        pg = t.pages[0]
        vx0, vy_top, vsx, vsy = geokeys(pg)
        vw = pg.asarray() > 0
    vH, vW = vw.shape
    print(f"[외주] {vW}x{vH}  원점 {vx0:.6f},{vy_top:.6f} (EPSG:4326)  "
          f"물 {vw.mean()*100:.1f}%")

    step = 2
    r = np.arange(0, vH, step)
    c = np.arange(0, vW, step)
    lon = vx0 + (c + .5) * vsx
    lat = vy_top - (r + .5) * vsy
    LON, LAT = np.meshgrid(lon, lat)
    E, N = utm52n_np(LAT, LON)
    gx = ((E - x0) / cell).astype(np.int32)
    gy = ((y_top - N) / cell).astype(np.int32)
    ok = (gx >= 0) & (gx < Wg) & (gy >= 0) & (gy < Hg)

    acc = np.zeros((Hg, Wg), np.int32)
    tot = np.zeros((Hg, Wg), np.int32)
    sub = vw[::step, ::step]
    np.add.at(acc, (gy[ok], gx[ok]), sub[ok].astype(np.int32))
    np.add.at(tot, (gy[ok], gx[ok]), 1)
    theirs_water = (acc > tot / 2) & (tot > 0)
    both = covered & (tot > 0)
    print(f"[겹치는 영역] {both.sum():,}셀 ({both.sum()*cell*cell/1e6:.2f} km²)")

    A = (ours_water & both)
    B = (theirs_water & both)
    inter, union = (A & B).sum(), (A | B).sum()
    print(f"\n물마스크 IoU (그대로)        {inter/max(union,1):.4f}"
          f"   우리물 {A.sum():,}  외주물 {B.sum():,}")

    iou, dx, dy = shift_search(A, B, rng=40)
    print(f"물마스크 IoU (최적 이동 후)  {iou:.4f}   "
          f"계통 오프셋 dx {dx*cell:+.0f} m  dy {dy*cell:+.0f} m  "
          f"(크기 {math.hypot(dx,dy)*cell:.0f} m)")

    # 호안선 어긋남: 외주 호안선 화소에서 우리 호안선까지의 거리
    try:
        import cv2
        ea = cv2.Canny(A.astype(np.uint8) * 255, 50, 150) > 0
        eb = cv2.Canny(B.astype(np.uint8) * 255, 50, 150) > 0
        if ea.any() and eb.any():
            d = cv2.distanceTransform((~ea).astype(np.uint8), cv2.DIST_L2, 5)
            v = d[eb] * cell
            print(f"호안선 어긋남 (m)  중앙 {np.median(v):.1f}  "
                  f"p75 {np.percentile(v,75):.1f}  p90 {np.percentile(v,90):.1f}")
    except ImportError:
        pass

    # ── 영상 직접 비교: 외주 All.tif 에서 NDWI 를 만들어 우리 격자로 리샘플 → 국소 어긋남 ──
    ndwi_path = os.path.join(md, "ndwi_median.tif")
    ap_ = os.path.join(a.raw, a.date, "Analysis", "All.tif")
    if os.path.exists(ndwi_path) and os.path.exists(ap_):
        print("\n── 영상 직접 비교 (NDWI 국소 위상상관) ──")
        ours_n = tifffile.imread(ndwi_path)
        with tifffile.TiffFile(ap_) as t:
            pg = min((p for p in t.pages if p.imagewidth >= 4000),
                     key=lambda p: p.imagewidth)
            ax0, ay_top, asx, asy = geokeys(t.pages[0])
            fx = t.pages[0].imagewidth / pg.imagewidth
            arr5 = pg.asarray().astype(np.float32)
        arr5[arr5 <= -1000] = np.nan
        G, NIR = arr5[..., 1], arr5[..., 4]        # [B,G,R,RE,NIR] — docs/MOSAIC.md §8
        den = G + NIR
        vn = np.where(np.abs(den) > 1e-9, (G - NIR) / np.where(den == 0, 1, den), np.nan)
        aH, aW = vn.shape
        rr = np.arange(aH)
        cc = np.arange(aW)
        LON, LAT = np.meshgrid(ax0 + (cc + .5) * asx * fx, ay_top - (rr + .5) * asy * fx)
        E, N = utm52n_np(LAT, LON)
        gx = ((E - x0) / cell).astype(np.int32)
        gy = ((y_top - N) / cell).astype(np.int32)
        m = (gx >= 0) & (gx < Wg) & (gy >= 0) & (gy < Hg) & np.isfinite(vn)
        s = np.zeros((Hg, Wg), np.float64)
        w = np.zeros((Hg, Wg), np.float64)
        np.add.at(s, (gy[m], gx[m]), vn[m])
        np.add.at(w, (gy[m], gx[m]), 1.0)
        theirs_n = np.where(w > 0, s / np.maximum(w, 1e-9), np.nan)
        print(f"   외주 NDWI 리샘플 완료 (오버뷰 {aW}x{aH} → 우리 격자)")

        sh = local_shifts(ours_n, theirs_n, water=ours_water.astype(np.float32))
        if len(sh):
            d = np.hypot(sh[:, 2], sh[:, 3]) * cell
            good = sh[:, 4] > 0.05
            print(f"   패치 {len(sh)}개 (상관 신뢰 {good.sum()}개)")
            for lab, sel in (("수면 위주 (물≥70%)", good & (sh[:, 5] >= 0.7)),
                             ("혼합       (30~70%)", good & (sh[:, 5] >= 0.3) & (sh[:, 5] < 0.7)),
                             ("육상 위주 (물<30%)", good & (sh[:, 5] < 0.3)),
                             ("전체", good)):
                if sel.sum() < 3:
                    print(f"   {lab}  패치 {sel.sum()}개 — 표본 부족")
                    continue
                print(f"   {lab}  n={sel.sum():3d}  어긋남 중앙 {np.median(d[sel]):6.1f} m"
                      f"  p90 {np.percentile(d[sel],90):6.1f} m"
                      f"   (계통 dx {np.median(sh[sel,2])*cell:+6.1f}, "
                      f"dy {np.median(sh[sel,3])*cell:+6.1f})")
            print("   ※ 육상은 기복 시차로 원래 어긋난다. 호모그래피 평면을 수면에 맞췄기 때문이고,"
                  "\n      우리가 필요한 건 수면이므로 '수면 위주' 줄이 실질 정합 품질이다.")
        else:
            print("   비교 가능한 패치가 없다 (유효 영역 부족)")
    else:
        print(f"\n[안내] 국소 비교를 하려면 NDWI 모자이크가 필요하다:\n"
              f"       python v1/tools/mosaic.py {a.date} --stage render --source ndwi")

    if a.png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        rgb = np.zeros((Hg, Wg, 3), np.float32)
        rgb[..., 0] = A                      # 빨강 = 우리
        rgb[..., 1] = B                      # 초록 = 외주
        rgb[..., 2] = A & B                  # 겹치면 흰색에 가깝게
        plt.figure(figsize=(11, 11))
        plt.imshow(rgb)
        plt.title(f"{a.date}  red=ours  green=vendor  white=both   IoU={inter/max(union,1):.3f}")
        plt.axis("off")
        plt.tight_layout()
        plt.savefig(a.png, dpi=90)
        print(f"[저장] {a.png}")


if __name__ == "__main__":
    main()
