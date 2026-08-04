# -*- coding: utf-8 -*-
r"""전처리 비교 이미지 만들기 (한 캡처 → 낱장 5개).

    python v1/tools/make_compare_fig.py 20220812 0098
    python v1/tools/make_compare_fig.py 20220812 0098 --out "C:\Users\UserK\Desktop\chla_전처리비교"

만들어지는 것 (낱장 PNG):
    1_raw_RGB        방사보정 X · 정합 O   — 정합만 맞춘 센서 원신호
    2_전처리_RGB      방사보정 O + 밴드정합 O — 실제 파이프라인 산출
    3_전처리_NDCI     chl-a 지수 (물마스크 없음, 전체)
    4_전처리_NDWI     물 지수 (파랑=물, 빨강=육지)
    5_전처리_NDCI+NDWI  NDCI ∩ 물(NDWI>0)  — 실제로 쓰는 형태

방사보정·정합·지수는 팀 검증 모듈(v1/tools/make_algae_labels.py)을 그대로 호출한다.
"""
import argparse
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import rcParams

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

rcParams["font.family"] = "Malgun Gothic"
rcParams["axes.unicode_minus"] = False

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_algae_labels as m

DEFAULT_RAW = os.path.join(os.path.dirname(HERE), "(대청회남) 2022년 다중분광영상")
NDCI_RANGE = (-0.05, 0.30)
NDWI_RANGE = (-0.6, 0.6)


def _keep_modal_date(index, groups, nums):
    """팀 drop_panels 대체 — 최빈 촬영일만 남긴다 (다른 날짜 잔여 프레임 제거)."""
    from collections import Counter
    dates = {}
    for key in groups:
        num = nums[key]
        name = num.get(m.ALIGN_REF) or sorted(num.values())[0]
        if name in index:
            dates[name] = key.split(" ")[0].split(".")[0] if ":" in key else None
    known = [d for d in dates.values() if d]
    if not known:
        return index
    modal = Counter(known).most_common(1)[0][0]
    for n, d in list(dates.items()):
        if d != modal:
            index.pop(n, None)
    return index


def naive_rgb(d):
    """보정 없는 날것 합성 — 화이트밸런스 없이 세 밴드 공통 스트레치만.
    밴드 감도차가 그대로 남아 색이 쏠린다 (방사보정이 왜 필요한지 드러난다)."""
    ch = [d["Red"], d["Green"], d["Blue"]]
    pool = np.concatenate([np.asarray(x, np.float32).ravel()[::7] for x in ch])
    lo, hi = np.percentile(pool, (1, 99.5))
    out = np.dstack([np.clip((np.asarray(x, np.float32) - lo) / max(hi - lo, 1e-9), 0, 1)
                     for x in ch])
    return (out * 255).astype(np.uint8)


def save_panel(out_path, title, note, rgb=None, data=None, mask=None,
               cmap=None, vmin=None, vmax=None, cbar_label=None, alpha=0.82):
    """낱장 PNG 한 장. rgb 만 주면 사진, data 를 주면 지수(배경 rgb 위에 얹음)."""
    h, w = (rgb.shape[:2] if rgb is not None else data.shape)
    fw = 11.5
    fh = fw * h / w
    fig, ax = plt.subplots(figsize=(fw + (1.5 if cbar_label else 0.0), fh + 1.25))

    im = None
    if rgb is not None:
        ax.imshow(rgb)
    if data is not None:
        show = np.where(mask, data, np.nan) if mask is not None else data
        im = ax.imshow(show, cmap=cmap, vmin=vmin, vmax=vmax,
                       alpha=(alpha if rgb is not None else 1.0))

    ax.set_title(title, fontsize=15, fontweight="bold", pad=12)
    ax.set_xticks([]); ax.set_yticks([])
    ax.text(0.014, 0.977, note, transform=ax.transAxes, va="top", ha="left",
            fontsize=11.5, color="white", fontweight="bold", linespacing=1.55,
            bbox=dict(boxstyle="round,pad=0.5", fc="black", ec="none", alpha=0.66))

    if im is not None and cbar_label:
        cb = fig.colorbar(im, ax=ax, fraction=0.043, pad=0.018)
        cb.set_label(cbar_label, fontsize=11)

    fig.tight_layout()
    fig.savefig(out_path, dpi=125, facecolor="white")
    plt.close(fig)
    print(f"  저장  {os.path.basename(out_path)}   ({os.path.getsize(out_path)/1e6:.1f}MB)")


def build(date, cid, raw, out_dir):
    date_dir = os.path.join(raw, date)
    m.FOLDERS = {n: os.path.join(date_dir, f) for n, f in
                 {"Blue": "Blue", "Green": "Green", "Red": "Red",
                  "RedEdge": "Rededge", "NIR": "Nir"}.items()}
    m.ALIGN = True
    m.drop_panels = _keep_modal_date

    print("[1/3] 캡처 인덱싱 …")
    index = m.build_index()
    captures = sorted(k for k, v in index.items() if len(v) == 5)
    img = f"IMG_{cid}"
    if img not in index:
        raise SystemExit(f"!! {img} 를 찾지 못했다. (5밴드 완전 캡처 {len(captures)}개)")

    print("[2/3] 밴드 정합(렌즈 오프셋) 추정 …")
    warps = m.estimate_warps(index, captures)
    off = {b: (float(W[0, 2]), float(W[1, 2])) for b, W in warps.items() if b != m.ALIGN_REF}
    off_txt = " · ".join(f"{b} ({dx:+.0f},{dy:+.0f})" for b, (dx, dy) in
                         sorted(off.items(), key=lambda x: abs(x[1][0]), reverse=True))

    print(f"[3/3] {img} 방사보정 · 지수 계산 · 이미지 저장 …")
    band = {}
    for fb, p in index[img].items():
        b = m.read_band(p)
        k, _ = m.resolve_band(p, fb, b["name"])
        band[k] = b

    dn = {k: band[k]["dn"].astype(np.float32) for k in m.BANDS}
    refl = {k: m.to_reflectance(band[k]) for k in m.BANDS}
    if any(v is None for v in refl.values()):
        raise SystemExit("!! 보정 메타(BandSensitivity·DLS)가 없다.")

    c = m.ALIGN_CROP
    refl_al = m.apply_warps(refl)     # 방사보정 O + 정합 O
    dn_al = m.apply_warps(dn)         # 방사보정 X + 정합 O
    # ★ raw 에도 같은 정합을 적용한다. 정합을 빼면 ①↔② 가 '방사보정'과 '정합'
    #   두 가지가 동시에 달라져 무엇 때문에 좋아졌는지 알 수 없다.

    ndwi, water, ndci = m.indices(refl_al)
    ndci = np.clip(ndci, *NDCI_RANGE)
    ndwi_c = np.clip(ndwi, *NDWI_RANGE)

    rgb_raw = naive_rgb(dn_al)
    rgb_pre = m.make_rgb(refl_al)

    wfrac = 100 * float(water.mean())
    med_all = float(np.median(ndci))
    med_wat = float(np.median(ndci[water])) if water.any() else float("nan")

    os.makedirs(out_dir, exist_ok=True)
    stem = f"{date}_IMG{cid}"
    base = f"{date}  IMG_{cid}"

    save_panel(os.path.join(out_dir, f"{stem}_1_raw_RGB.png"),
               f"{base}  —  ① raw RGB  ·  방사보정 X  (밴드정합 O)",
               "센서 원신호(DN) 그대로 합성\n"
               "정합은 ②와 동일하게 적용 → 차이는 방사보정 유무뿐\n"
               "· 밴드 감도차가 남아 색이 쏠린다",
               rgb=rgb_raw)

    save_panel(os.path.join(out_dir, f"{stem}_2_전처리_RGB.png"),
               f"{base}  —  ② 전처리 RGB  ·  방사보정 O  (밴드정합 O)",
               "DN → 반사율 (BandSensitivity·블랙레벨·노출·ISO·DLS)\n"
               f"Green 기준 위상상관+ECC 정합 후 {c}px crop\n"
               f"밴드 오프셋(px)  {off_txt}",
               rgb=rgb_pre)

    save_panel(os.path.join(out_dir, f"{stem}_3_전처리_NDCI.png"),
               f"{base}  —  ③ NDCI (chl-a 지수)  ·  물마스크 없음",
               f"NDCI = (RedEdge - Red) / (RedEdge + Red)\n"
               f"전체 NDCI 중앙값  {med_all:+.3f}\n"
               "· 육지·나무도 높게 나온다 → 물마스크 필요",
               rgb=rgb_pre, data=ndci, cmap="turbo",
               vmin=NDCI_RANGE[0], vmax=NDCI_RANGE[1],
               cbar_label="NDCI = (RedEdge - Red) / (RedEdge + Red)")

    save_panel(os.path.join(out_dir, f"{stem}_4_전처리_NDWI.png"),
               f"{base}  —  ④ NDWI (물 지수)  ·  파랑=물, 빨강=육지",
               f"NDWI = (Green - NIR) / (Green + NIR)\n"
               f"물(NDWI>0) 비율  {wfrac:.1f}%\n"
               "· 이 마스크로 물만 남긴다",
               rgb=rgb_pre, data=ndwi_c, cmap="RdBu",
               vmin=NDWI_RANGE[0], vmax=NDWI_RANGE[1],
               cbar_label="NDWI = (Green - NIR) / (Green + NIR)")

    save_panel(os.path.join(out_dir, f"{stem}_5_전처리_NDCI+NDWI.png"),
               f"{base}  —  ⑤ NDCI ∩ 물(NDWI>0)  ·  실제 산출",
               f"물영역에서만 NDCI 를 남긴 결과\n"
               f"물 비율 {wfrac:.1f}%  ·  물영역 NDCI 중앙값 {med_wat:+.3f}\n"
               "· 육지는 배경 RGB 그대로 (지수 계산에서 제외)",
               rgb=rgb_pre, data=ndci, mask=water, cmap="turbo",
               vmin=NDCI_RANGE[0], vmax=NDCI_RANGE[1], alpha=1.0,
               cbar_label="NDCI = (RedEdge - Red) / (RedEdge + Red)")

    print(f"\n[완료] {out_dir}")
    print(f"  물 비율 {wfrac:.1f}%  ·  전체 NDCI 중앙 {med_all:+.3f}  ·  물영역 NDCI 중앙 {med_wat:+.3f}")
    print(f"  밴드 오프셋(px)  {off_txt}")


def main():
    ap = argparse.ArgumentParser(description="전처리 비교 낱장 이미지")
    ap.add_argument("date")
    ap.add_argument("cid", help="캡처 번호 (예: 0098)")
    ap.add_argument("--raw", default=DEFAULT_RAW)
    ap.add_argument("--out", default=os.path.join(
        os.path.expanduser("~"), "Desktop", "chla_전처리비교"))
    a = ap.parse_args()
    build(a.date, a.cid, a.raw, a.out)


if __name__ == "__main__":
    main()
