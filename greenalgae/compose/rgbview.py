# -*- coding: utf-8 -*-
"""보기용 RGB 정사영상 — Metashape 「mosaic」 모드를 화면용으로 흉내낸 것.

    python greenalgae/compose/rgbview.py <날짜> [--res 0.5] [--feather 6]
    →  greenalgae/out/<날짜>/map_rgb_view.tif     uint8 R·G·B·alpha · UTM · 0.5 m · 오버뷰 포함

## 왜 따로 있나 — 판정용 그림은 수면이 뭉개진다

`map_rgb.tif` 는 판정과 같은 규칙(수면 = 겹침 가중평균)으로 합친 그림이다. 한 화소를 덮는
11~18장이 4~5분에 걸쳐 찍힌 것이라 물결·스컴이 평균되어 지워지고, 자세가 2 m 만 틀려도
11장이 2 m 씩 어긋난 채 겹쳐 **고스트**가 된다. 판정에는 그 거래가 맞다(태양반사 제거 ·
잡음 1/√n). 그림에는 아니다. 외주 All.tif(Metashape) 와 20220831 수면 250 m 창을 대조한 실측:

    All.tif 0.25 m            국소대비 1.71 %     스컴 줄무늬가 선명
    All.tif 를 1 m 로 줄임       1.29 %          여전히 살아 있다  ← 해상도만의 문제가 아니다
    우리 map_rgb 1 m (11장 평균)   0.94 %          번지고 겹쳐 보인다

Metashape 가 다른 점은 셋이다 — 화소마다 **한 장**만 쓰고 이음새(seam)에서만 섞는다 ·
프레임 밝기를 서로 맞춘다 · 격자가 0.25 m 다. 이 파일은 그 셋을 화면용으로만 한다.
**판정은 손대지 않는다** — `map_rgb.tif`·`score.tif`·`ai.tif` 는 그대로고, 이 파일은
`greenalgae/service/index/raster.py:rgb_png` 와 `web/api/rgbtiles.py` 만 읽는다.

## 어떻게

① **선택** — 격자 화소마다 가중치(가장자리 페더 × cos⁴ 시선각 · `ortho.weight`)가 가장 큰
   프레임 하나를 고른다 (`LBL`). 물·육지 구분 없이 같은 규칙이다.
② **밝기 맞춤** — 프레임마다 밴드별 이득 하나 = median(평균 정사영상 / 이 프레임) 를 겹치는
   화소에서 잰다. 기준이 `map_rgb.tif`(판정용 평균)라 프레임 간 DLS 조도 계단이 사라지고,
   전체 밝기는 판정 그림과 같은 자리에 놓인다. 이득은 [0.25, 4] 로 자른다.
③ **태양반사 제거** — 이득을 맞춘 뒤에도 Green 이 평균의 1.6 배를 넘는 화소는 그 프레임에서
   못 쓰게 한다 (가중치 0). 평균은 glint 를 통계적으로 지운 값이라 기준으로 삼을 수 있다.
   그 화소는 다음으로 정면인 프레임이 채운다.
④ **이음새 페더** — 프레임 k 의 선택 영역(LBL==k)을 σ=feather px 가우시안으로 흐려 소프트
   마스크로 쓰고, 그 프레임이 유효한 곳에서만 값을 섞는다. 이음새 ±3σ 안에서만 두세 장이
   섞이고 그 밖은 한 장 그대로다 — 무늬가 지워지지 않는다.
⑤ **8비트** — 밴드별 2~98 % 스트레치 + γ 1.6 (`rgb_png` 와 같은 규칙)을 여기서 미리 굽는다.
   타일 서버가 화소를 그대로 잘라 내면 되고, 타일마다 스트레치가 달라 번쩍이는 일이 없다.

## 한계 — 남는 것

    시각      화소마다 다른 순간이다. 이음새에서 스컴 줄무늬가 끊길 수 있다 (All.tif 도 같다).
    기하      프레임당 평면 하나라 육지·호안은 국소 ~30 m 휨이 그대로다 (docs/MOSAIC.md §9).
    색        밴드 이득이 원래 안 맞는 v1 반사율이라 색상비는 참고용이다 (rgb_png 머리말).

두 번 읽는다(선택 → 합성). 프레임을 전부 메모리에 두면 250장 × 5밴드 = 6 GB 라 그럴 수 없고,
읽기는 장당 0.1 s(워프 캐시 뒤)라 두 번 읽는 쪽이 싸다. 20220831 실측은 파일 끝 `__main__` 로그.
"""
from __future__ import annotations

import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae.paths import OUT_DIR, SFM_DIR          # noqa: E402

NAME = "map_rgb_view.tif"
RES = 0.5              # m — 원본 지상 해상도(약 8 cm@120 m)보다 훨씬 성기지만 판정 격자(1 m)의 4배 화소
FEATHER = 6.0          # px — 0.5 m 격자에서 3 m. ±3σ = 9 m 띠에서만 섞인다
GLINT = 1.6            # 이득 맞춘 Green 이 평균의 이만큼을 넘으면 태양반사로 본다
GAIN_LO, GAIN_HI = 0.25, 4.0
GAMMA = 1.6            # raster.rgb_png 와 같다
MIN_GAIN_PX = 300


def _log(msg):
    print(msg, flush=True)


def build(date, res=RES, feather=FEATHER, glint=GLINT, out_dir=OUT_DIR, sfm_dir=SFM_DIR,
          frames=None, shots=None, cam=None, z=None, log=_log):
    """`<out_dir>/<date>/map_rgb_view.tif` 를 만든다. 굽기(`compose/run.py`)가 이미 연 것을
    넘기면 자세·프레임을 다시 열지 않는다. 돌려주는 것은 (경로, 통계)."""
    import rasterio
    from rasterio.transform import Affine
    from scipy import ndimage

    from greenalgae.compose.maptool.ortho import bilinear, footprint, project, weight

    t_all = time.time()
    od = os.path.join(out_dir, date)
    ref_p = os.path.join(od, "map_rgb.tif")
    meta_p = os.path.join(od, "meta.json")
    if not os.path.exists(ref_p):
        raise SystemExit(f"{date} — 먼저 합성(greenalgae/build.py)이 있어야 한다: {ref_p}")
    meta = {}
    if z is None or shots is None or frames is None or cam is None:
        # 굽기 안에서 부르면 자세·프레임·z 를 넘겨받으므로 meta.json 이 아직 없어도 된다
        if not os.path.exists(meta_p):
            raise SystemExit(f"{date} — 굽기 meta 가 없다: {meta_p}")
        with open(meta_p, encoding="utf-8") as f:
            meta = json.load(f)
    if z is None:
        z = float(meta["plane_z"])

    if shots is None or frames is None or cam is None:
        import greenalgae.reflect.adapter  # noqa: F401  — "v1" 소스 등록
        from greenalgae.compose import select, source
        from greenalgae.pose import load as pose
        shots, cam, _X, intr = pose.load(date, sfm_dir=sfm_dir)
        shots, sel = select.select(shots, cam, z)
        frames = source.open_frames(date, intr, source=meta.get("frames_source", "v1"))
        log(f"      자세 {len(shots)}장 (선별 {sel['kept']}/{sel['total']}) · z = {z:+.2f} m")

    # ── 기준: 판정용 평균 정사영상 ────────────────────────────────────
    with rasterio.open(ref_p) as s:
        ref = s.read().astype(np.float32)
        T = s.transform
        crs = s.crs
    base = float(T.a)
    e0, n1 = float(T.c), float(T.f)
    H, W = ref.shape[1:]
    refcov = (ref[3] > 0.5) & (ref[:3] > 0).all(0)
    ratio = base / res
    H2, W2 = int(round(H * ratio)), int(round(W * ratio))
    ge = e0 + (np.arange(W2) + .5) * res
    gn = n1 - (np.arange(H2) + .5) * res
    log(f"      격자 {W2}x{H2} @ {res} m (판정 격자 {W}x{H} @ {base} m) · 페더 σ {feather} px")

    names = sorted(shots)
    crop = getattr(frames, "crop", 0)

    def window(name, pad):
        cs = footprint(shots[name], cam, z)
        if cs is None:
            return None
        i0 = max(int((n1 - cs[:, 1].max()) / res) - pad, 0)
        i1 = min(int((n1 - cs[:, 1].min()) / res) + pad, H2)
        j0 = max(int((cs[:, 0].min() - e0) / res) - pad, 0)
        j1 = min(int((cs[:, 0].max() - e0) / res) + pad, W2)
        if i1 - i0 < 2 or j1 - j0 < 2:
            return None
        return i0, i1, j0, j1

    def sample(arr, i0, i1, j0, j1):
        """창 안 격자 → 이 프레임의 (R,G,B) 표본 · 유효 · 가중치."""
        rgb = np.asarray(frames.rgb(arr), np.float32)
        validf = (np.isfinite(rgb).all(0) & (rgb > 0).all(0)).astype(np.float32)
        EE, NN = np.meshgrid(ge[j0:j1], gn[i0:i1])
        u, v, okp, cosang = project(EE, NN, z, shots[name]["R"], shots[name]["C"], cam)
        uc, vc = u - crop, v - crop
        vv, okv = bilinear(validf, uc, vc)
        ok = okp & okv & (vv > 0.99)
        vals = np.empty((3,) + EE.shape, np.float32)
        for b in range(3):
            bv, _ = bilinear(np.nan_to_num(rgb[b], nan=0.0), uc, vc)
            vals[b] = bv
        w = np.where(ok, weight(uc, vc, rgb.shape[2], rgb.shape[1], cosang), 0.0).astype(np.float32)
        return vals, ok, w

    def ref_at(i0, i1, j0, j1):
        ri = np.clip((np.arange(i0, i1) / ratio).astype(int), 0, H - 1)
        rj = np.clip((np.arange(j0, j1) / ratio).astype(int), 0, W - 1)
        return ref[:3][:, ri[:, None], rj[None, :]], refcov[ri[:, None], rj[None, :]]

    # ── ① 선택 · ② 이득 · ③ 태양반사 ────────────────────────────────
    BW = np.zeros((H2, W2), np.float32)
    LBL = np.full((H2, W2), -1, np.int16)
    gains, glint_px, ok_px = {}, 0, 0
    t = time.time()
    for k, name in enumerate(names):
        win = window(name, 2)
        if win is None:
            continue
        arr = frames.read(name)
        if arr is None:
            continue
        i0, i1, j0, j1 = win
        vals, ok, w = sample(arr, i0, i1, j0, j1)
        rr, rc = ref_at(i0, i1, j0, j1)
        rok = ok & rc & (vals > 0).all(0)
        if rok.sum() >= MIN_GAIN_PX:
            g = np.array([np.median(rr[b][rok] / vals[b][rok]) for b in range(3)], np.float32)
            g = np.clip(g, GAIN_LO, GAIN_HI)
        else:
            g = np.ones(3, np.float32)
        gains[name] = g
        gl = rok & (vals[1] * g[1] > glint * rr[1])
        glint_px += int(gl.sum()); ok_px += int(ok.sum())
        w = np.where(gl, 0.0, w).astype(np.float32)
        sl = (slice(i0, i1), slice(j0, j1))
        better = w > BW[sl]
        BW[sl] = np.where(better, w, BW[sl])
        LBL[sl] = np.where(better, np.int16(k), LBL[sl])
        if k % 50 == 0 or k == len(names) - 1:
            log(f"      선택 {k+1}/{len(names)}  {time.time()-t:.0f}s")
    del BW

    # ── ④ 이음새 페더 합성 ────────────────────────────────────────────
    ACC = np.zeros((3, H2, W2), np.float32)
    WS = np.zeros((H2, W2), np.float32)
    pad = int(3 * feather) + 2
    used = 0
    t = time.time()
    for k, name in enumerate(names):
        if name not in gains:
            continue
        win = window(name, pad)
        if win is None:
            continue
        i0, i1, j0, j1 = win
        sl = (slice(i0, i1), slice(j0, j1))
        m = (LBL[sl] == k)
        if not m.any():
            continue
        arr = frames.read(name)
        if arr is None:
            continue
        vals, ok, _w = sample(arr, i0, i1, j0, j1)
        soft = ndimage.gaussian_filter(m.astype(np.float32), feather, truncate=3.0)
        soft = np.where(ok, soft, 0.0).astype(np.float32)
        g = gains[name]
        for b in range(3):
            ACC[b][sl] += soft * vals[b] * g[b]
        WS[sl] += soft
        used += 1
        if k % 50 == 0 or k == len(names) - 1:
            log(f"      합성 {k+1}/{len(names)}  {time.time()-t:.0f}s")

    cov = WS > 0
    out = np.divide(ACC, WS[None], out=np.zeros_like(ACC), where=WS[None] > 0)
    del ACC, WS

    # ── ⑤ 8비트 ─────────────────────────────────────────────────────
    lo_hi = []
    img = np.zeros((4, H2, W2), np.uint8)
    for b in range(3):
        v = out[b][cov]
        lo, hi = (np.percentile(v, [2, 98]) if v.size > 50 else (0.0, 1.0))
        lo_hi.append((float(lo), float(hi)))
        s = np.clip((out[b] - lo) / max(hi - lo, 1e-9), 0, 1) ** (1.0 / GAMMA)
        img[b] = np.where(cov, s * 255 + 0.5, 0).astype(np.uint8)
    img[3] = np.where(cov, 255, 0).astype(np.uint8)
    del out

    path = os.path.join(od, NAME)
    with rasterio.open(path, "w", driver="GTiff", height=H2, width=W2, count=4, dtype="uint8",
                       crs=crs, transform=Affine(res, 0.0, e0, 0.0, -res, n1),
                       compress="deflate", tiled=True, blockxsize=512, blockysize=512,
                       BIGTIFF="IF_SAFER", photometric="RGB") as d:
        d.write(img)
        for i, nm in enumerate(("R", "G", "B", "alpha"), 1):
            d.set_band_description(i, nm)
        d.update_tags(RGBVIEW="best-view + seam feather + per-frame gain (ref = map_rgb avg)",
                      RES=str(res), FEATHER=str(feather), GLINT=str(glint), GAMMA=str(GAMMA),
                      STRETCH=json.dumps(lo_hi), FRAMES=str(used), PLANE_Z=str(z))
        d.build_overviews([2, 4, 8, 16, 32], rasterio.enums.Resampling.average)
        d.update_tags(ns="rio_overview", resampling="average")

    gv = np.array(list(gains.values())) if gains else np.ones((1, 3))
    stat = {"file": NAME, "res": res, "feather": feather, "glint": glint, "frames": used,
            "grid": [W2, H2], "cov_frac": float(cov.mean()),
            "glint_frac": (glint_px / ok_px) if ok_px else 0.0,
            "gain_median": [round(float(x), 3) for x in np.median(gv, 0)],
            "gain_range": [round(float(gv.min()), 3), round(float(gv.max()), 3)],
            "stretch": lo_hi, "seconds": round(time.time() - t_all, 1),
            "bytes": os.path.getsize(path)}
    log(f"      {NAME}  {W2}x{H2} · {used}장 · 태양반사 제외 {100*stat['glint_frac']:.2f}% 관측 "
        f"· 이득 중앙 {stat['gain_median']} · {stat['bytes']//2**20} MB · {stat['seconds']:.0f}s")
    return path, stat


def main():
    import argparse

    from greenalgae.console import use_stdout_utf8
    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="보기용 RGB 정사영상 (best-view · 이음새 페더 · 밝기 맞춤)")
    ap.add_argument("date")
    ap.add_argument("--res", type=float, default=RES)
    ap.add_argument("--feather", type=float, default=FEATHER)
    ap.add_argument("--glint", type=float, default=GLINT)
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--sfm-dir", default=SFM_DIR)
    a = ap.parse_args()
    _log(f"[보기용 RGB] {a.date}")
    path, stat = build(a.date, res=a.res, feather=a.feather, glint=a.glint,
                       out_dir=a.out, sfm_dir=a.sfm_dir)
    _log(f"  {path}")
    _log("  " + json.dumps({k: v for k, v in stat.items() if k != "stretch"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
