# -*- coding: utf-8 -*-
"""검증 — 겹침 평균이 수면의 무늬를 얼마나 지우나.

    python greenalgae/sharpness.py 20230831
    python greenalgae/sharpness.py 20230831 --time            # 프레임 촬영 시각까지 (EXIF 를 읽어 느리다)

"지도의 수면이 뭉개진다" 는 말을 숫자로 옮긴다. 뭉개짐은 버그가 아니라
`compose/blend.py` 가 택한 **겹침 규칙의 대가**이므로, 그 크기를 알아야 대가를 치를지
말지 정할 수 있다.

## 무엇을 재나 — 국소 대비

    hi    = G − (9×9 평균)          국소 고주파 (무늬)
    대비  = |hi| / (9×9 |G| 평균)   밝기로 나눠 정규화한다

밝기가 다른 두 곳을 비교해야 하므로 국소 평균으로 나눈다. 안 나누면 밝은 육지가
무조건 커진다. 값이 클수록 무늬가 남아 있다는 뜻이다.

## 대조군이 그림 안에 있다

같은 촬영일·같은 PNG·같은 반사율인데 **평균한 장수만** 다른 화소들이 있다
(`count` 밴드). 그래서 "겹침이 늘수록 뭉개진다" 를 다른 조건 없이 확인할 수 있다.
육지는 애초에 평균을 안 하므로(최선 뷰 한 장) 겹침과 무관해야 한다 — 그것도 같이 잰다.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from greenalgae.paths import OUT_DIR, RAW_ROOT   # noqa: E402

from greenalgae.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


WIN = 9            # 국소 창 (m). 1 m 격자라 화소 수와 같다.
BINS = ((1, 2), (3, 4), (5, 8), (9, 12), (13, 20), (21, 999))


def local_contrast(g, ok):
    """국소 고주파 / 국소 밝기. 값이 클수록 무늬가 남아 있다."""
    from scipy import ndimage
    g = np.where(ok & np.isfinite(g), g, 0.0).astype(np.float32)
    hi = g - ndimage.uniform_filter(g, WIN)
    den = ndimage.uniform_filter(np.abs(g), WIN) + 1e-9
    return np.abs(hi) / den


def _read(path):
    import rasterio
    with rasterio.open(path) as s:
        return s.read().astype(np.float32), s.transform


def measure(date, out_dir=OUT_DIR, log=print):
    od = os.path.join(out_dir, date)
    rgb_p, sc_p = os.path.join(od, "map_rgb.tif"), os.path.join(od, "score.tif")
    for p in (rgb_p, sc_p):
        if not os.path.exists(p):
            raise SystemExit("%s 가 없습니다 — 먼저 구우십시오." % p)
    (R, G, B, cov), T = _read(rgb_p)
    (ndci, std, cnt, water, alpha), _ = _read(sc_p)

    ok = (cov > 0.5) & np.isfinite(G)
    wet = ok & (water > 0.5)
    land = ok & (water <= 0.5)
    sharp = local_contrast(G, ok)
    med = lambda m: 100.0 * float(np.median(sharp[m])) if m.sum() else float("nan")

    log("\n[%s]  %s  (%d x %d · %.1f m)" % (date, od, G.shape[1], G.shape[0], abs(T.a)))
    log("\n① 육지와 수면 — 합성 규칙이 다르다 (compose/run.py ④)")
    log("   육지  국소대비 %5.2f%%   겹쳐도 **한 장**만 쓴다 (w 최대 최선 뷰)" % med(land))
    log("   수면  국소대비 %5.2f%%   겹친 것을 **전부 평균**한다 (w 가중평균)" % med(wet))
    log("   수면이 육지의 1/%.0f" % (np.median(sharp[land]) / max(np.median(sharp[wet]), 1e-12)))

    log("\n② 수면만 · 겹친 장수별 — 같은 그림 안의 대조군")
    log("   %-10s %10s %10s" % ("겹친 장수", "화소수", "국소대비"))
    for a, b in BINS:
        m = wet & (cnt >= a) & (cnt <= b)
        if m.sum() > 2000:
            log("   %-10s %10d %9.2f%%" % ("%d~%d장" % (a, min(b, int(cnt.max()))), m.sum(), med(m)))
    log("   (육지 대조 — 평균을 안 하므로 겹침과 무관해야 한다)")
    for a, b in ((1, 4), (5, 12), (13, 999)):
        m = land & (cnt >= a) & (cnt <= b)
        if m.sum() > 2000:
            log("   %-10s %10d %9.2f%%" % ("육지 %d~%d장" % (a, b), m.sum(), med(m)))

    bp = os.path.join(od, "map_rgb_best.tif")
    if os.path.exists(bp):
        (Rb, Gb, Bb, covb), _ = _read(bp)
        okb = (covb > 0.5) & np.isfinite(Gb)
        sb = local_contrast(Gb, okb)
        mb = lambda m: 100.0 * float(np.median(sb[m])) if m.sum() else float("nan")
        log("\n③ 두 판 대조 — 물을 평균하나, 최선 뷰 한 장을 쓰나 (compose/rgbbest.py)")
        log("   %-26s %8s %8s" % ("", "수면", "육지"))
        log("   %-26s %7.2f%% %7.2f%%" % ("map_rgb.tif (평균)", med(wet), med(land)))
        log("   %-26s %7.2f%% %7.2f%%" % ("map_rgb_best.tif (최선뷰)",
                                          mb(okb & (water > 0.5)), mb(okb & (water <= 0.5))))
        log("   수면 무늬가 %.1f배 살아난다 (육지는 두 판이 같은 그림이라 안 변한다)"
            % (np.median(sb[okb & (water > 0.5)]) / max(np.median(sharp[wet]), 1e-12)))
    else:
        log("\n③ map_rgb_best.tif 가 없습니다 — greenalgae/build.py 로 다시 구우면 생깁니다.")

    log("\n④ 평균이 지우는 값의 크기")
    m = wet
    log("   한 화소를 두고 관측끼리 갈리는 폭(score_std) 중앙 %.4f · p90 %.4f"
        % (np.median(std[m]), np.percentile(std[m], 90)))
    log("   그 화소들의 NDCI 자체가 퍼진 폭(p10~p90)        %.4f"
        % (np.percentile(ndci[m], 90) - np.percentile(ndci[m], 10)))
    log("   겹침 중앙 %.0f장 · p90 %.0f장" % (np.median(cnt[wet]), np.percentile(cnt[wet], 90)))
    return {"land": med(land), "water": med(wet)}


# ── 한 화소를 덮는 프레임들이 몇 분에 걸쳐 찍혔나 ────────────────────
def timespan(date, out_dir=OUT_DIR, n=3, sfm_dir=None, log=print):
    """수면 화소 몇 곳을 골라, 그 화소를 덮는 프레임의 촬영 시각 폭을 잰다.

    평균이 무늬를 지우는 **이유**가 여기 있다. 물결은 초 단위로, 스컴·부유물은 분 단위로
    움직이므로, 겹친 장들이 몇 분에 걸쳐 찍혔다면 그 무늬는 평균에서 남을 수가 없다.
    """
    from greenalgae.capture import read_frame_meta
    from greenalgae.compose import select
    from greenalgae.pose import load as pose
    from greenalgae.compose.maptool.ortho import project
    import json

    from greenalgae.paths import SFM_DIR
    sfm_dir = sfm_dir or SFM_DIR
    with open(os.path.join(out_dir, date, "meta.json"), encoding="utf-8") as f:
        z = float(json.load(f)["plane_z"])
    shots, cam, X, intr = pose.load(date, sfm_dir=sfm_dir)
    shots, _ = select.select(shots, cam, z)
    W, H = intr["width"], intr["height"]

    (ndci, std, cnt, water, alpha), T = _read(os.path.join(out_dir, date, "score.tif"))
    wet = (water > 0.5) & (alpha > 0)
    rows, cols = np.nonzero(wet & (cnt >= max(int(np.median(cnt[wet])), 2)))
    if not rows.size:
        return
    pick = np.linspace(0, rows.size - 1, n).astype(int)

    tc = {}

    def ts_of(name):
        k = name.rsplit("_", 1)[0]
        if k not in tc:
            f = glob.glob(os.path.join(RAW_ROOT, date, "Green", k + "*.tif"))
            tc[k] = read_frame_meta(f[0])["ts"] if f else None
        return tc[k]

    def sec(t):
        h, m, s = (int(x) for x in t.split(" ")[1][:8].split(":"))
        return h * 3600 + m * 60 + s

    log("\n⑤ 한 수면 화소를 덮는 프레임들이 **몇 분에 걸쳐** 찍혔나")
    for k in pick:
        r, c = int(rows[k]), int(cols[k])
        EE = np.array([[T.c + (c + .5) * T.a]])
        NN = np.array([[T.f + (r + .5) * T.e]])
        hit = []
        for name, s in shots.items():
            u, v, okp, _ = project(EE, NN, z, s["R"], s["C"], cam)
            if okp[0, 0] and 0 <= u[0, 0] < W and 0 <= v[0, 0] < H:
                hit.append(name)
        t = sorted(x for x in (ts_of(n_) for n_ in hit) if x)
        if len(t) < 2:
            continue
        gaps = np.diff([sec(x) for x in t])
        log("   화소(%4d,%4d) 겹침 %2d장 · 덮는 프레임 %2d장 · %s~%s = **%.1f분** "
            "(연속 간격 중앙 %.0f초 · 최대 틈 %.1f분)"
            % (r, c, cnt[r, c], len(t), t[0].split(" ")[1][:8], t[-1].split(" ")[1][:8],
               (sec(t[-1]) - sec(t[0])) / 60.0, np.median(gaps), gaps.max() / 60.0))


def main():
    ap = argparse.ArgumentParser(description="겹침 평균이 수면의 무늬를 얼마나 지우나")
    ap.add_argument("date", nargs="?", default="20230831")
    ap.add_argument("--out", default=None, help="굽기 폴더 (기본 greenalgae/out)")
    ap.add_argument("--time", action="store_true", help="덮는 프레임의 촬영 시각까지 잰다")
    a = ap.parse_args()

    out = a.out or OUT_DIR
    measure(a.date, out_dir=out)
    if a.time:
        timespan(a.date, out_dir=out)
    print("\n  판단과 근거는 greenalgae/compose/blend.py 머리말에 있습니다.")


if __name__ == "__main__":
    main()
