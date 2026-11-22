# -*- coding: utf-8 -*-
"""기존 K-water 방식 녹조분포도를 24일 전부 그림으로 뽑는다.

    python src/analysis/render_maps24.py

입력  data/03_derived/baseline24/<촬영일>/   (build_baseline24.py 산출)
출력  같은 폴더에
        map_ndci.png    식② NDCI 분포도 (컬러맵, 물 영역만)
        map_honam.png   회귀식(회남 14항) 분포도
        map_official.png 기관 실물 greenalgae.tif 분포도
        map_binary.png  식② NDCI>0.10 판정을 RGB 위에 얹은 것
        panel.png       위 4개를 한 장에 나란히
      그리고 최상위에 `분포도_목록.md`

컬러맵은 기관 legend 와 같은 계열(jet)을 쓰고, Chl-a 범위는 기관 컬러바(3~57)에 맞춘다.
"""

import json
import os
import sys

import numpy as np
from PIL import Image

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for _c in ("Malgun Gothic", "NanumGothic", "Gulim"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False

from _paths import DERIVED  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
VIEW = 2400              # 그림 긴 변
CHLA_MAX = 57.0          # 기관 컬러바 상한
NDCI_LO, NDCI_HI = -0.10, 0.30


def load_f16(d, name, shape):
    p = os.path.join(d, name)
    if not os.path.isfile(p):
        return None
    return np.memmap(p, dtype=np.float16, mode="r", shape=shape)


def shrink(a, st):
    return a[::st, ::st]


def colorize(v, water, lo, hi, cmap="jet"):
    """물 영역만 컬러맵. 나머지는 회색."""
    out = np.full(v.shape + (3,), 0.13, np.float32)
    m = water & np.isfinite(v)
    if m.any():
        t = np.clip((v[m] - lo) / (hi - lo + 1e-9), 0, 1)
        out[m] = plt.get_cmap(cmap)(t)[:, :3]
    return out


def save(arr, path):
    Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8)).save(path, optimize=True)


def run(date):
    d = os.path.join(BASE, date)
    meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
    H, W = meta["격자"]
    st = max(1, int(np.ceil(max(H, W) / VIEW)))

    water = np.asarray(Image.open(os.path.join(d, "water.png")).convert("L")) > 127
    m2 = np.asarray(Image.open(os.path.join(d, "m2.png")).convert("L")) > 127
    rgb = np.asarray(Image.open(os.path.join(d, "rgb.png")).convert("RGB")).astype(np.float32) / 255

    nd = load_f16(d, "ndci.f16", (H, W))
    hn = load_f16(d, "honam.f16", (H, W))
    ch = load_f16(d, "chla.f16", (H, W))

    wS, m2S, rgbS = shrink(water, st), shrink(m2, st), rgb[::st, ::st]
    out = {}

    ndS = np.asarray(shrink(nd, st), np.float32) if nd is not None else None
    if ndS is not None:
        save(colorize(ndS, wS, NDCI_LO, NDCI_HI), os.path.join(d, "map_ndci.png"))
        out["ndci"] = True

    if ch is not None:
        chS = np.asarray(shrink(ch, st), np.float32)
        save(colorize(chS, wS, 0, CHLA_MAX), os.path.join(d, "map_official.png"))
        out["official"] = True

    if hn is not None:
        hnS = np.asarray(shrink(hn, st), np.float32)
        # 회남 산출은 촬영일마다 스케일이 크게 달라 물 화소 5~95 분위수로 정규화한다
        v = hnS[wS]
        v = v[np.isfinite(v)]
        lo, hi = (np.percentile(v, [5, 95]) if v.size else (0, 1))
        save(colorize(hnS, wS, lo, hi), os.path.join(d, "map_honam.png"))
        out["honam"] = (round(float(lo), 3), round(float(hi), 3))

    # 판정(이진)을 RGB 위에
    ov = rgbS.copy()
    ov[m2S] = 0.35 * ov[m2S] + 0.65 * np.array([1.0, 0.15, 0.15], np.float32)
    ov[~wS] = 0.55 * ov[~wS] + 0.45 * np.array([0.07, 0.08, 0.16], np.float32)
    save(ov, os.path.join(d, "map_binary.png"))

    # 한 장 패널
    ch_lbl = ""
    if ch is not None:
        gw = np.asarray(ch, np.float32)[water]
        gw = gw[np.isfinite(gw)]
        if gw.size:
            ch_lbl = f"  중앙 {np.median(gw):.1f} · p99 {np.percentile(gw,99):.1f} mg/m³"
    panels = [("RGB (자연색)", rgbS, None)]
    if ndS is not None:
        panels.append((f"식② NDCI  ({NDCI_LO}~{NDCI_HI})", colorize(ndS, wS, NDCI_LO, NDCI_HI), None))
    if "honam" in out:
        panels.append((f"회귀식(회남) — 그날 5~95%", colorize(
            np.asarray(shrink(hn, st), np.float32), wS, out["honam"][0], out["honam"][1]), None))
    if ch is not None:
        panels.append((f"기관 실물 Chl-a (0~{CHLA_MAX:.0f}){ch_lbl}",
                       colorize(np.asarray(shrink(ch, st), np.float32), wS, 0, CHLA_MAX), None))
    panels.append((f"식② 판정 NDCI>0.10 — 물 대비 {meta['식② NDCI']['물대비면적%']:.2f}%", ov, None))

    n = len(panels)
    fig, axs = plt.subplots(1, n, figsize=(n * 4.6, 5.0))
    axs = np.atleast_1d(axs)
    for ax, (t, im, _) in zip(axs, panels):
        ax.imshow(np.clip(im, 0, 1)); ax.set_title(t, size=10.5)
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(f"{date}  ·  물 {meta['물비율%']:.1f}%  ·  {meta['GSD_cm']}cm/px  ·  "
                 f"기존 K-water 방식 산출", size=13.5, weight="bold", y=0.99)
    fig.savefig(os.path.join(d, "panel.png"), dpi=115, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return meta


def main():
    dates = sorted(d for d in os.listdir(BASE) if d.isdigit())
    if not dates:
        sys.exit(f"기준 산출물이 없다: {BASE}")
    rows = []
    for i, d in enumerate(dates, 1):
        print(f"[{i}/{len(dates)}] {d} …", flush=True)
        try:
            m = run(d)
        except Exception as e:
            print(f"   실패: {type(e).__name__}: {e}", flush=True)
            continue
        ch = m.get("기관 Chl-a") or {}
        rows.append((d, m["물비율%"], m["식② NDCI"]["물대비면적%"],
                     ch.get("중앙"), ch.get("p99"), ch.get("≥15 면적%")))

    md = ["# 기존 K-water 방식 녹조분포도 — 24개 촬영일", "",
          f"위치 `data/03_derived/baseline24/<촬영일>/`", "",
          "| 파일 | 내용 |", "|---|---|",
          "| `panel.png` | **한 장 요약** — RGB·NDCI·회귀식·기관실물·판정 |",
          "| `map_ndci.png` | 식② NDCI 분포도 (−0.10~0.30) |",
          "| `map_honam.png` | 회귀식(회남 14항) 분포도 (그날 5~95 분위수) |",
          "| `map_official.png` | 기관 실물 `greenalgae.tif` 분포도 (0~57 mg/m³) |",
          "| `map_binary.png` | 식② NDCI>0.10 판정을 RGB 위에 |",
          "| `rgb.png` `water.png` `m2.png` | 원본 해상도 원자료 |",
          "| `ndci.f16` `honam.f16` `chla.f16` | 연속값 (float16, 원본 격자) |", "",
          "## 촬영일별", "",
          "| 촬영일 | 물% | 식② 면적% | 기관 Chl-a 중앙 | p99 | ≥15 면적% |",
          "|---|---|---|---|---|---|"]
    for r in rows:
        f = lambda v: ("-" if v is None else f"{v}")
        md.append(f"| {r[0]} | {r[1]:.1f} | {r[2]:.2f} | {f(r[3])} | {f(r[4])} | {f(r[5])} |")
    md += ["", "> 회귀식 분포도는 촬영일마다 계수가 달라 **날짜 간 절대 비교가 불가**하다.",
           "> 그래서 그날 물 화소의 5~95 분위수로 정규화해 그렸다 — 위치만 비교할 것.",
           "> 식①(회귀식·기관실물)의 **운영 임계는 확인된 바 없다** (기관은 물 100%를 연속 컬러맵으로 표시). `미확인`"]
    with open(os.path.join(BASE, "분포도_목록.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print(f"\n완료 {len(rows)}/{len(dates)}일 → {BASE}")


if __name__ == "__main__":
    main()
