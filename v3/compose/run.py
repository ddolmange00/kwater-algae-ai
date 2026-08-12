# -*- coding: utf-8 -*-
"""단계 조립 — 여기는 순서만 정한다. 판단은 각 단계 파일에 있다.

    ① 자세      pose.load            sfm/<날짜>/poses.npz          ← 갈아끼운 곳
      프레임    source.open_frames   반사율(map-tool) + 왜곡보정
      선별      select.select        v1 규칙 (map-tool 에는 없는 단계)
    ② 수면평면  plane.solve          map-tool 물화소 NCC
    ③ 판정      Frames.ndci          map-tool 기본 엔진
    ④ 합성      ortho.mosaic         map-tool — **겹침 처리가 여기**

④ 의 겹침 처리
    가중치 w = 가장자리 페더(바깥 12%) × cos⁴(시선 천정각)
    물   = w 가중 평균         겹침이 자산 — 7장이면 잡음 1/√7
    육지 = w 최대 프레임 하나    평면 가정이 깨져 평균하면 이중상
"""
from __future__ import annotations

import json
import os
import time

import numpy as np

from .. import raster
from ..paths import OUT_DIR, SFM_DIR
from . import blend, plane, pose, select, source

OVERLAP_RULE = "map-tool: 물=w가중평균 · 육지=w최대 최선뷰 · w=페더12% x cos^4"
REPLANE_IF_MOVED = 3.0     # 평면이 이만큼 옮겨졌으면 발자국이 달라지므로 다시 선별


def run(date, res=1.0, water_z=None, out_dir=OUT_DIR,
        frames_source=source.DEFAULT_SOURCE, sfm_dir=SFM_DIR,
        blend_rule=blend.DEFAULT_RULE, log=print):
    """굽는다.

    갈아끼울 수 있는 것 — 비교하려면 `out_dir` 를 달리해 나란히 굽고
    `overlay/layers.py` 에 출처를 한 줄 더하면 화면에서 겹쳐 볼 수 있다.

        frames_source   전처리 (`compose/source.py` 에 등록된 이름)
        sfm_dir         자세 (`<sfm_dir>/<날짜>/poses.npz`) — 정합 방식 비교용
        blend_rule      겹치는 값을 합치는 규칙 (`compose/blend.py`)
    """
    t_all = time.time()

    log(f"[1/5] 자세 — {os.path.join(sfm_dir, date, 'poses.npz')}")
    shots, cam, X, intr = pose.load(date, sfm_dir=sfm_dir)
    n_pose = len(shots)
    log(f"      비행 프레임 {intr['n_flight']}장 중 자세 {n_pose}장 "
        f"· focal {cam['focal']*max(intr['width'], intr['height']):.1f}px "
        f"· {intr['width']}x{intr['height']}")

    log(f"[2/5] 프레임 — {frames_source} + 왜곡보정")
    frames = source.open_frames(date, intr, source=frames_source)
    log(f"      {frames.describe()}")

    log("[3/5] 프레임 선별 (v1 규칙)")
    z_guess = water_z if water_z is not None else pose.water_plane_guess(X)
    shots, sel = select.select(shots, cam, z_guess)
    log("      " + select.describe(sel))
    if not shots:
        raise SystemExit("쓸 수 있는 프레임이 없다")

    log("[4/5] 수면 평면")
    if water_z is not None:
        z = float(water_z)
        log(f"      z = {z:+.2f} m (지정)")
    else:
        t = time.time()
        z = plane.solve(frames, shots, cam, z_guess)
        if z is None:
            raise SystemExit("수면 평면을 못 찾았다 — --water-z 로 직접 줄 것")
        log(f"      v1 점고도 p5 = {z_guess:+.2f} m")
        log(f"      map-tool 물화소 NCC → z = {z:+.2f} m  ({time.time()-t:.0f}s)")
        if abs(z - z_guess) > REPLANE_IF_MOVED:
            shots, sel = select.select(shots, cam, z)
            log("      " + select.describe(sel))

    log(f"[5/5] 합성 — {OVERLAP_RULE} · {res} m 격자 · 값 조정 '{blend_rule}'")
    mo = blend.combine(frames, shots, cam, z, res, rule=blend_rule, log=log)
    e0, n1, GW, GH = mo["bounds"]

    od = os.path.join(out_dir, date)
    cov, rgb = mo["cov"], mo["rgb"]
    raster.write(os.path.join(od, "map_rgb.tif"),
                 [rgb[0], rgb[1], rgb[2], cov.astype(np.float32)],
                 ["R", "G", "B", "alpha"], e0, n1, res)
    raster.write(os.path.join(od, "score.tif"),
                 [np.where(cov, mo["score"], np.nan), mo["score_std"], mo["count"],
                  mo["water"].astype(np.float32), cov.astype(np.float32)],
                 ["ndci", "score_std", "count", "water", "alpha"],
                 e0, n1, res, nodata=float("nan"))

    meta = {"date": date, "res": res, "plane_z": z, "used": int(mo["used"]),
            # 무엇을 갈아끼웠는지 — 나중에 두 산출을 비교할 때 이게 없으면 못 가린다
            "frames_source": frames_source, "sfm_dir": os.path.abspath(sfm_dir),
            "blend": mo.get("blend"), "clip": mo.get("clip"),
            "shots_pose": n_pose, "shots_kept": sel["kept"], "select": sel,
            "grid": [int(GW), int(GH)], "origin_utm": [float(e0), float(n1)],
            "crs": raster.UTM, "overlap": OVERLAP_RULE,
            "cov_frac": float(cov.mean()), "water_frac": float(mo["water"].mean()),
            "count_median_on_cov": (float(np.median(mo["count"][cov]))
                                    if cov.any() else 0.0)}
    with open(os.path.join(od, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    log("")
    log(f"  피복 {100*meta['cov_frac']:.1f}% · 물 {100*meta['water_frac']:.1f}% "
        f"· 화소당 기여 프레임 중앙 {meta['count_median_on_cov']:.0f}장")
    log(f"  {od}")
    log(f"  전체 {time.time()-t_all:.0f}s")
    return meta
