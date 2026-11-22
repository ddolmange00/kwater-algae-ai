# -*- coding: utf-8 -*-
"""학습 모델의 24일치 녹조분포도를 만들고, 검수 도구가 읽는 폴더에 합친다.

    python src/analysis/add_model_layers.py

입력  data/03_derived/official_vs_model/<촬영일>_viz{,_attunet,_new}.npz
        (official_vs_model.py 가 남긴 추론 결과 — prob 확률 · m_model 이진)
출력  data/03_derived/baseline24/<촬영일>/
        view_model.f16      구 UNet 확률 (검수 도구 격자)
        view_model_att.f16  구 AttUNet
        view_model_new.f16  새 파이프라인
        model.png / model_att.png / model_new.png     이진 판정
        map_model.png ...                              분포도 (컬러맵)
        panel_model.png                                RGB·기관·세 모델 한 장

왜 baseline24 에 합치나 — 오탐 검수는 기존식과 모델을 **같은 화면에서** 봐야 한다.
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
SRC = os.path.join(DERIVED, "official_vs_model")
MODELS = [("", "model", "구 UNet"), ("_attunet", "model_att", "구 AttUNet"),
          ("_new", "model_new", "새 파이프라인")]


def resample(a, nh, nw, nearest=False):
    """view 격자에 맞춰 리샘플. 마스크는 nearest."""
    h, w = a.shape
    yi = np.clip((np.arange(nh) * h / nh).astype(int), 0, h - 1)
    xi = np.clip((np.arange(nw) * w / nw).astype(int), 0, w - 1)
    return a[yi][:, xi]


def run(date):
    d = os.path.join(BASE, date)
    meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
    vh, vw = (meta.get("축소본") or {}).get("rgb") or meta["격자"]
    water = np.asarray(Image.open(os.path.join(d, "view_water.png")).convert("L")) > 127
    rgb = np.asarray(Image.open(os.path.join(d, "view_rgb.png")).convert("RGB")).astype(np.float32) / 255

    got = []
    for suf, key, label in MODELS:
        p = os.path.join(SRC, f"{date}_viz{suf}.npz")
        if not os.path.isfile(p):
            continue
        with np.load(p) as z:
            prob = resample(z["prob"].astype(np.float32), vh, vw)
            mm = resample(z["m_model"], vh, vw, nearest=True)
        np.asarray(prob, np.float16).tofile(os.path.join(d, f"view_{key}.f16"))
        Image.fromarray((mm.astype(np.uint8) * 255)).save(os.path.join(d, f"{key}.png"), optimize=True)
        # 분포도 (확률 컬러맵, 물 영역만)
        img = np.full(prob.shape + (3,), 0.13, np.float32)
        img[water] = plt.get_cmap("jet")(np.clip(prob[water], 0, 1))[:, :3]
        Image.fromarray((img * 255).astype(np.uint8)).save(
            os.path.join(d, f"map_{key}.png"), optimize=True)
        got.append((key, label, prob, mm))

    if not got:
        return None

    # 한 장 패널 — RGB · 기관 실물 · 각 모델
    ch = None
    pch = os.path.join(d, "view_chla.f16")
    if os.path.isfile(pch):
        ch = np.memmap(pch, dtype=np.float16, mode="r").reshape(vh, vw)

    panels = [("RGB (자연색)", rgb)]
    if ch is not None:
        im = np.full((vh, vw, 3), 0.13, np.float32)
        cv = np.asarray(ch, np.float32)
        im[water] = plt.get_cmap("jet")(np.clip(cv[water] / 57.0, 0, 1))[:, :3]
        panels.append(("기관 실물 Chl-a (0~57)", im))
    for key, label, prob, mm in got:
        im = np.full((vh, vw, 3), 0.13, np.float32)
        im[water] = plt.get_cmap("jet")(np.clip(prob[water], 0, 1))[:, :3]
        panels.append((f"{label} 확률  ·  판정 {mm[water].mean()*100:.1f}%", im))

    n = len(panels)
    fig, axs = plt.subplots(1, n, figsize=(n * 4.4, 4.9))
    axs = np.atleast_1d(axs)
    for ax, (t, im) in zip(axs, panels):
        ax.imshow(np.clip(im, 0, 1)); ax.set_title(t, size=10.5)
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(f"{date}  ·  물 {meta['물비율%']:.1f}%  ·  학습 모델 녹조분포도 "
                 f"(파랑=낮음 → 빨강=높음)", size=13, weight="bold", y=0.99)
    fig.savefig(os.path.join(d, "panel_model.png"), dpi=115, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    meta.setdefault("모델", {})
    for key, label, prob, mm in got:
        meta["모델"][key] = {"이름": label,
                           "물대비 판정%": round(float(mm[water].mean() * 100), 3),
                           "확률 중앙": round(float(np.median(prob[water])), 4)}
    json.dump(meta, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return meta


def main():
    dates = sorted(x for x in os.listdir(BASE) if x.isdigit())
    ok = 0
    for i, dt in enumerate(dates, 1):
        try:
            m = run(dt)
        except Exception as e:
            print(f"[{i}/{len(dates)}] {dt} 실패: {type(e).__name__}: {e}", flush=True)
            continue
        if m is None:
            print(f"[{i}/{len(dates)}] {dt} — 모델 결과 없음", flush=True)
            continue
        ok += 1
        mm = m.get("모델", {})
        s = " · ".join(f"{v['이름']} {v['물대비 판정%']:.1f}%" for v in mm.values())
        print(f"[{i}/{len(dates)}] {dt}  {s}", flush=True)
    print(f"\n완료 {ok}/{len(dates)}일 → {BASE}")


if __name__ == "__main__":
    main()
