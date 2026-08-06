# -*- coding: utf-8 -*-
"""정사영상(All.tif) 전체 → 녹조지수 분포도(전체 맵) 생성 파이프라인.

흐름: All.tif(5밴드 반사율) → 학습 U-Net 겹침 타일 추론 → 물마스크 → 녹조지수 맵
    → GeoTIFF(지리참조) + PNG(컬러바·RGB 배경) + 통계(json) 저장 + NDCI 검증.

사용:
  python v1/scripts/map_scene.py --date 20230814 --ckpt runs/unet64/best.pt
  python v1/scripts/map_scene.py --date 20230814 --ckpt runs/hrnet/best.pt --tile 768 --tta
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.mapping import (read_multiband_geotiff, geotags_for_write,
                                tiled_infer, write_geotiff, ndci_direct)
from greenalgae.model import get_model

ROOT = r"D:\수자원공사_프로젝트"
VMIN, VMAX = -0.2, 0.3          # 녹조지수 표출 범위


def find_alltif(date):
    for yr in ("2023", "2022"):
        p = os.path.join(ROOT, f"(대청회남) {yr}년 다중분광영상", date, "Analysis", "All.tif")
        if os.path.exists(p):
            return p
    raise FileNotFoundError(f"All.tif 없음: {date}")


def r2(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 10: return float("nan")
    a, b = a[m], b[m]
    ss_res = np.sum((a - b) ** 2); ss_tot = np.sum((a - a.mean()) ** 2)
    return float(1 - ss_res / ss_tot) if ss_tot > 0 else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20230814")
    ap.add_argument("--ckpt", default="runs/unet64/best.pt")
    ap.add_argument("--out", default=None, help="출력 폴더(기본 maps/<date>_<model>)")
    ap.add_argument("--tile", type=int, default=512)
    ap.add_argument("--overlap", type=int, default=64)
    ap.add_argument("--tta", action="store_true")
    ap.add_argument("--water-thr", type=float, default=0.5)
    ap.add_argument("--max-side", type=int, default=0,
                    help=">0 이면 긴 변을 이 크기로 다운샘플 후 추론(빠른 미리보기)")
    a = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    ck = torch.load(a.ckpt, map_location=dev)
    arch, base = ck.get("arch", "unet"), ck.get("base", 32)
    model = get_model(arch, 5, base).to(dev).eval()
    model.load_state_dict(ck["model"])
    tag = os.path.splitext(os.path.basename(os.path.dirname(a.ckpt) + "_" ))[0] or arch
    label = os.path.basename(os.path.dirname(a.ckpt))
    out = a.out or os.path.join(ROOT, "maps", f"{a.date}_{label}")
    os.makedirs(out, exist_ok=True)

    alltif = find_alltif(a.date)
    print(f"[map] date={a.date} model={label}({arch},base{base}) dev={dev}")
    print(f"[map] All.tif 로딩: {alltif}")
    t0 = time.time()
    bands, valid, geo = read_multiband_geotiff(alltif)
    geotags = geotags_for_write(alltif)          # 지오태그는 지금(저메모리) 읽어둔다
    C, H, W = bands.shape
    print(f"[map] {C}밴드 {H}x{W}  유효(비배경) {100*valid.mean():.1f}%  로딩 {time.time()-t0:.1f}s")

    # 선택: 다운샘플(빠른 미리보기) — 다운샘플 시 GeoTIFF는 생략(지오태그 불일치)
    ds = 1
    if a.max_side and max(H, W) > a.max_side:
        ds = int(np.ceil(max(H, W) / a.max_side))
        bands = np.ascontiguousarray(bands[:, ::ds, ::ds]); valid = np.ascontiguousarray(valid[::ds, ::ds])
        C, H, W = bands.shape
        print(f"[map] 다운샘플 x1/{ds} → {H}x{W}")

    def prog(d, tot):
        print(f"    타일 {d}/{tot}  ({(time.time()-t0):.0f}s)", flush=True)

    print(f"[map] 타일 추론 tile={a.tile} overlap={a.overlap} tta={a.tta} ...")
    ti = time.time()
    index, wprob = tiled_infer(model, bands, valid, tile=a.tile, overlap=a.overlap,
                               device=dev, tta=a.tta, progress=prog)
    print(f"[map] 추론 완료 {time.time()-ti:.1f}s")

    water = (wprob > a.water_thr) & valid
    idx_masked = np.where(water, index, np.nan).astype(np.float32)

    # ★ 비싼 추론 결과를 먼저 저장(이후 단계 실패해도 재추론 불필요)
    np.save(os.path.join(out, "index.npy"), index.astype(np.float32))
    np.save(os.path.join(out, "water_prob.npy"), wprob.astype(np.float32))
    print("[map] 중간 저장: index.npy, water_prob.npy")

    # ── 검증: 모델 지수 vs 직접 NDCI (물 영역) ──
    nd = ndci_direct(bands, valid)
    del bands                                     # 큰 배열 해제(메모리 안전)
    val_r2 = r2(idx_masked[water], nd[water])
    corr = np.corrcoef(idx_masked[water], nd[water])[0, 1] if water.sum() > 10 else float("nan")

    # ── 통계 ──
    wv = idx_masked[water]
    px_area = geo["dlon"] * geo["dlat"] * (ds ** 2)   # 대략 도^2/픽셀
    stats = {
        "date": a.date, "model": label, "arch": arch, "base": base,
        "size": [int(H), int(W)], "downsample": ds,
        "valid_pct": round(100 * float(valid.mean()), 2),
        "water_pct_of_valid": round(100 * float(water.sum() / max(valid.sum(), 1)), 2),
        "water_pixels": int(water.sum()),
        "index_median": round(float(np.nanmedian(wv)), 4),
        "index_mean": round(float(np.nanmean(wv)), 4),
        "index_p90": round(float(np.nanpercentile(wv, 90)), 4),
        "index_max": round(float(np.nanmax(wv)), 4),
        "validate_vs_NDCI_r2": round(val_r2, 4),
        "validate_vs_NDCI_corr": round(float(corr), 4),
        "runtime_sec": round(time.time() - t0, 1),
    }
    with open(os.path.join(out, "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print("[map] 통계:", json.dumps(stats, ensure_ascii=False))

    # ── GeoTIFF(지리참조) — 다운샘플 안 했을 때만 원본 지오태그 유효 ──
    if ds == 1:
        try:
            gtif = os.path.join(out, f"greenalgae_{a.date}_{label}.tif")
            out_band = np.where(water, index, -9999.0).astype(np.float32)
            write_geotiff(gtif, out_band, geotags, nodata=-9999.0)
            print("[map] GeoTIFF:", gtif)
        except Exception as e:
            print("[map] GeoTIFF 저장 실패(무시):", repr(e))

    # ── PNG 표출(컬러맵 + 컬러바) ──
    try:
        save_png(idx_masked, water, out, a.date, label, stats)
    except Exception as e:
        print("[map] PNG 저장 실패(무시):", repr(e))
    print("[map] 완료 →", out)


def save_png(idx_masked, water, out, date, label, stats):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    fp = r"C:\Windows\Fonts\malgun.ttf"
    if os.path.exists(fp):
        fm.fontManager.addfont(fp); plt.rcParams["font.family"] = fm.FontProperties(fname=fp).get_name()
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(11, 12), dpi=130)
    m = np.ma.masked_invalid(idx_masked)
    im = ax.imshow(m, cmap="turbo", vmin=VMIN, vmax=VMAX, interpolation="nearest")
    ax.set_title(f"대청호 회남 녹조지수 분포도 · {date} · {label}", fontsize=15, fontweight="bold", pad=12)
    ax.axis("off")
    cb = fig.colorbar(im, ax=ax, fraction=0.038, pad=0.02)
    cb.set_label("녹조지수 (NDCI)", fontsize=11)
    txt = (f"물 면적 {stats['water_pct_of_valid']}% · 중앙 {stats['index_median']} · "
           f"P90 {stats['index_p90']} · NDCI 검증 r={stats['validate_vs_NDCI_corr']}")
    ax.text(0.5, -0.03, txt, transform=ax.transAxes, ha="center", fontsize=10, color="#444")
    fig.savefig(os.path.join(out, f"greenalgae_{date}_{label}.png"),
                bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
