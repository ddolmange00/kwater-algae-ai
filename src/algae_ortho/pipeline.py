# -*- coding: utf-8 -*-
"""파이프라인 — raw 촬영일 폴더 → 녹조 심각 구역 지도.

    python -m algae_ortho --date 20230914
    python -m algae_ortho --date 20230914 --engine model --ckpt runs/base_6ch/best.pt

대표님 구상 4단계와 1:1
    1. 폴더에 raw 사진      →  ① 자세 (raw 에 카메라 자세가 없어 SfM 으로 푼다)
    2. 모델이 녹조 판단      →  ③ 프레임별 판정 (엔진 = rule | model)
    3. 합쳐서 2D 지도        →  ④ 지상 합성 @1m  +  ⑤ 9.2m 격자·등급·폴리곤
    4. 클릭 → 위성 + RGB     →  ⑥ 지도 배경 RGB @1m (고해상도는 클릭 시 crop_rgb)

효율 원칙 — 정교함이 아니라 심각 구역의 위치
    · 판정 합성은 **1m** 로 한다. 격자가 9.2m 라 셀당 9×9 화소면 충분하고,
      0.25m 로 하면 화소가 16배인데 얻는 게 없다.
    · 전체 고해상도 RGB(613MB·204초)를 **미리 만들지 않는다.** 지도 배경은 1m 한 장이면
      되고, 확대는 클릭한 구역만 그때 만든다(`crop_rgb`, 1~2초).

산출 (data/03_derived/algae/<촬영일>/)
    bands.tif    ★ 5밴드 반사도·관측수·물·alpha       (EPSG:32652 · 1m)  ← 1차 산출물
                   판정을 바꿔도 이 파일은 그대로다. 모델 학습 입력도 이것.
    score.tif    판정값·신뢰도·관측수·물·alpha        (EPSG:32652 · 1m)
    grid.tif     9.2m 셀값·등급                      (EPSG:32652)
    zones.geojson 등급 폴리곤 — 클릭 대상             (EPSG:4326)
    map_rgb.tif  지도 배경 RGB                       (EPSG:32652 · 1m)
    meta.json    수면높이·등급 통계·소요·품질
"""
from __future__ import annotations

import sys as _sys      # cp949 콘솔에서 유니코드 출력에 죽지 않게 (실측: ✅ 하나로 12일치 처리가 실패)
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import argparse
import json
import os
import sys
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, os.path.dirname(_HERE))

from algae_ortho import ortho, severity                        # noqa: E402
from algae_ortho.frames import INTERIM as INTERIM_DIR, Frames  # noqa: E402
from algae_ortho.pose import PROJ, check, drop_outliers, ensure_pose   # noqa: E402

OUT_ROOT = os.path.join(PROJ, "data", "03_derived", "algae")
SCORE_RES = 1.0          # 판정 합성 해상도 (격자 9.2m 에 9×9 화소)
MAP_RES = 1.0            # 지도 배경 RGB


EPS = 1e-6


def _nd(a, b):
    d = a + b
    return np.where(np.abs(d) > EPS, (a - b) / np.where(d == 0, 1, d), 0.0)


def chla_base(arr):
    """Chl-a 원래식 — K-water 회남 지점 운영 알고리즘 (로그반사율 5 + 밴드비 8, 13항).

    ★ NDCI 와 **독립**이다. 밴드 5개를 전부 쓰므로 NDCI 가 못 보는 것을 볼 수 있고,
      반대로 반사율 절대 눈금이 틀리면 통째로 흔들린다(로그 항이라 민감하다).
      비교의 진짜 상대는 이 식과 U-Net 이다.
    원문 = src/analysis/녹조_알고리즘.py `chla_baseline`
    """
    B, G, R, RE, N = (np.clip(arr[i], EPS, None) for i in range(5))
    tot = B + R + G + N
    x = (102.948
         - 24.4753 * np.log(B) - 90.6903 * np.log(G) + 57.8104 * np.log(R)
         + 2.722 * np.log(RE) + 54.183 * np.log(N)
         + 49.9631 * _nd(N, R) + 4.8174 * _nd(N, RE)
         - 116.6939 * _nd(N, G) - 4.8862 * (N / G) - 76.5456 * _nd(N, B)
         - 139.2102 * B / tot - 299.3518 * R / tot + 28.6047 * G / tot)
    return np.clip(np.exp(np.clip(x, -30, 20)), 0, 200)


# 비교할 판정 넷. **Chl-a 우리식(95·NDCI+3)은 뺐다** — NDCI 의 단조 변환이라
# 공간 패턴이 NDCI 와 같고(실측 IoU 0.967) 비교에 정보를 더하지 않는다.
# 1차 학습 결과 (팀 산출물) — `src/models/algae_unet.py` 구조, 입력 **5채널**
V1_MODELS = {"model": "unet", "attn": "attunet"}


def make_engine(kind, ckpt=None, device=None):
    """프레임 배열 → (판정값, None). 연속값을 낸다 — 이진화는 표출 직전에만."""
    if kind == "rule":
        return None, "mean", 0.0                # None = frames.ndci 를 쓴다

    import torch
    import segmentation_models_pytorch as smp
    dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
    ck = torch.load(ckpt, map_location=dev, weights_only=False)
    ch = ck.get("args", {}).get("channels", 6)
    enc = ck.get("args", {}).get("encoder", "resnet34")
    # 학습 때 쓴 구조를 그대로 세운다 — Attention U-Net 이면 attention 설정이 들어 있다.
    # 안 맞으면 state_dict 로드가 실패하므로 조용히 틀린 결과가 나오지는 않는다.
    att = ck.get("args", {}).get("attention") or None
    model = smp.Unet(enc, encoder_weights=None, decoder_attention_type=att,
                     in_channels=ch, classes=1).to(dev)
    model.load_state_dict(ck["model"]); model.eval()

    def engine(arr, name=None):
        # 학습과 동일한 규약: 밴드는 프레임별 표준화, NDCI 는 원본에서 계산해 표준화 없이
        x = np.asarray(arr, np.float32)
        v = np.isfinite(x).all(0)
        mu = x[:, v].mean(1)[:, None, None]
        sd = x[:, v].std(1)[:, None, None] + 1e-6
        xs = (x - mu) / sd
        if ch > 5:
            r, re = x[2], x[3]
            d = re + r
            nc = np.zeros_like(d)
            m = np.abs(d) > 1e-9
            nc[m] = (re[m] - r[m]) / d[m]
            xs = np.concatenate([xs, np.clip(nc, -1, 1)[None]], 0)
        xs = np.nan_to_num(xs[:ch], nan=0.0, posinf=0.0, neginf=0.0)
        c, h, w = xs.shape
        ph, pw = (-h) % 32, (-w) % 32
        if ph or pw:
            xs = np.pad(xs, ((0, 0), (0, ph), (0, pw)), mode="reflect")
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16,
                                             enabled=dev.type == "cuda"):
            p = torch.sigmoid(model(torch.from_numpy(xs[None]).to(dev))
                              ).squeeze().float().cpu().numpy()
        return p[:h, :w], None

    return engine, "frac", 0.05


def make_registry_engine(date, primary="ndci", device=None, verbose=True):
    """`data/05_models/판정/` 에 등록된 판정을 **전부** 한 번의 합성으로 낸다.

    새 알고리즘·새 모델을 붙이려면 그 폴더에 넣기만 하면 된다 (registry.py 규약).
    판정마다 입력 소스(raw / interim)가 다를 수 있어 여기서 갈라 읽는다.
    """
    from algae_ortho.registry import discover

    entries, names, fns, notes = [], [], [], []
    src_cache = {}
    for e in discover():
        try:
            fn = e.build(device)
        except Exception as ex:
            notes.append(f"{e.id} 제외 — {type(ex).__name__}: {ex}")
            continue
        if e.source not in src_cache:
            f = Frames(date, "frames" if e.source == "interim" else "raw")
            if e.source == "interim" and not os.path.isdir(
                    os.path.join(INTERIM_DIR, date)):
                notes.append(f"{e.id} 제외 — 보정 이전 프레임 없음 "
                             f"(data/02_interim/{date})")
                continue
            src_cache[e.source] = f
        entries.append(e)
        names.append(e.id)
        fns.append((e, fn, src_cache[e.source]))
    if not names:
        raise RuntimeError("등록된 판정이 없다 — data/05_models/판정/ 확인")
    if notes and verbose:
        for n in notes:
            print(f"  ⚠ {n}", flush=True)
    if verbose:
        print("  판정 " + " · ".join(f"{e.id}({e.source})" for e in entries), flush=True)

    # interim 은 밴드정합 뒤 40px 잘려 있다 — raw 좌표계에 맞춰 되돌린다
    def engine(arr, name=None):
        out = []
        for e, fn, fr in fns:
            if fr.source == "raw":
                out.append(fn(arr))
                continue
            xi = fr.read(name) if name else None
            H, W = arr.shape[1:]
            if xi is None:
                out.append(np.full((H, W), np.nan, np.float32))
                continue
            p = np.asarray(fn(xi), np.float32)
            if p.shape == (H, W):
                out.append(p)
            else:
                full = np.full((H, W), np.nan, np.float32)
                h, w = p.shape
                full[fr.crop:fr.crop + h, fr.crop:fr.crop + w] = p
                out.append(full)
        return np.stack([np.asarray(o, np.float32) for o in out]), None

    engine.n_out = len(names)
    engine.out_names = names
    engine.entries = entries
    engine.primary = primary if primary in names else names[0]
    engine.note = " · ".join(notes) or None
    return engine


def make_compare_engine(date, primary="ndci", device=None, verbose=True):
    """규칙 둘과 1차 학습 모델 둘을 **한 번의 합성으로** 같이 낸다 — 겹쳐 보고 비교하려고.

        ndci   (RE−R)/(RE+R)                  분광지수      · raw 보정 반사율
        chlab  K-water 회남 13항 로그회귀        기존 운영식   · raw 보정 반사율
        model  U-Net          (1차 학습)                    · **보정 이전 프레임**
        attn   Attention U-Net (1차 학습)                   · **보정 이전 프레임**

    ⚠ 판정마다 **입력 소스가 다르다** (2026-08-11 실측으로 확정)
      1차 모델은 `mean`/`std` 가 고정 절대값이라(mean = [0.33, 0.82, 0.08, 0.16, 1.25])
      학습 때와 같은 스케일을 넣어야 한다. raw 보정 반사율(약 0.0005)을 넣으면
      표준화 후 전 화소가 −1.35 ~ −0.70 에 갇혀 **양성이 0% 나온다**
      (보정 이전 프레임을 넣으면 −1.08 ~ +3.36, 물에서 양성 1.0~1.5%).
      규칙식은 반대로 밴드 비율이 맞아야 하므로 raw 를 써야 한다
      (보정 이전 프레임을 넣으면 K-water 원래식이 0 µg/L 로 붕괴한다).
      → 그래서 규칙은 raw, 모델은 interim 을 각각 읽는다. 재학습 전까지의 사실이다.

    체크포인트가 없거나 못 읽으면 **그 레이어만** 빠지고 나머지는 그대로 나온다.
    조용히 실패하지 않는다 — 사유를 남기고 화면이 그대로 보여준다.
    """
    import torch

    names, models, notes = ["ndci", "chlab"], [], []
    dev = device or ("cuda" if torch.cuda.is_available() else "cpu")

    interim = Frames(date, "frames")
    has_interim = os.path.isdir(os.path.join(INTERIM_DIR, date))
    if not has_interim:
        notes.append(f"1차 모델 제외 — 보정 이전 프레임 없음 (data/02_interim/{date})")
    else:
        from models.load import load_model
        for key, folder in V1_MODELS.items():
            try:
                models.append((key, load_model(folder, "best", dev)))
                names.append(key)
            except Exception as ex:
                notes.append(f"{key} 제외 — {type(ex).__name__}: {ex}")
    if notes and verbose:
        for n in notes:
            print(f"  ⚠ {n}", flush=True)

    # ⚠ 좌표를 맞춰야 한다 — interim 은 밴드정합 뒤 **40px 잘려** 있다
    #   raw (960,1280) 의 (40,40) = interim (880,1200) 의 (0,0).
    #   같은 화소 격자에 올리지 않으면 모델 판정이 규칙 판정과 40px 어긋난 채 합성된다.
    #   테두리 40px 는 모델 값이 없으므로 NaN 으로 두고, 합성이 그 화소를 버린다
    #   (프레임이 9장쯤 겹치므로 테두리 손실은 문제가 되지 않는다).
    crop = interim.crop

    def engine(arr, name=None):
        out = [_nd(arr[3], arr[2]), chla_base(arr)]
        if models:
            xi = interim.read(name) if name else None
            H, W = arr.shape[1:]
            for key, M in models:
                if xi is None:
                    out.append(np.full((H, W), np.nan, np.float32))
                    continue
                p = M.predict_prob(M.normalize(xi), dev)
                if p.shape == (H, W):
                    out.append(p)
                else:
                    full = np.full((H, W), np.nan, np.float32)
                    h, w = p.shape
                    full[crop:crop + h, crop:crop + w] = p
                    out.append(full)
        return np.stack([np.asarray(o, np.float32) for o in out]), None

    engine.n_out = len(names)
    engine.out_names = names
    engine.primary = primary if primary in names else "ndci"
    engine.note = " · ".join(notes) or None
    engine.taus = {k: M.tau for k, M in models}
    is_model = engine.primary in ("model", "attn")
    return engine, ("frac" if is_model else "mean"), (0.05 if is_model else 0.0)


def _write(path, arrays, names, M, e0, n1, res, crs=ortho.UTM):
    import rasterio
    a = ortho.affine_of(M, e0, n1, res)
    h, w = arrays[0].shape
    prof = dict(driver="GTiff", width=w, height=h, count=len(arrays), dtype="float32",
                crs=crs, transform=a, compress="deflate", tiled=True, BIGTIFF="IF_SAFER")
    with rasterio.open(path, "w", **prof) as dst:
        for i, (arr, nm) in enumerate(zip(arrays, names)):
            dst.write(np.asarray(arr, np.float32), i + 1)
            dst.set_band_description(i + 1, nm)


def run_date(date, engine="compare", ckpt=None, source="auto", res=SCORE_RES,
             map_res=MAP_RES, force_pose=False, verbose=True):
    t0 = time.time()
    out_dir = os.path.join(OUT_ROOT, date)
    os.makedirs(out_dir, exist_ok=True)
    if verbose:
        print(f"■ {date} · 엔진 {engine} · 판정 {res} m/px", flush=True)

    # ① 자세 ------------------------------------------------------------
    meta = ensure_pose(date, force=force_pose)
    # 통째로 버리기 전에 **튄 프레임만 먼저 뺀다** (pose.drop_outliers 참조)
    kept, dropped, drop_why = drop_outliers(meta)
    if dropped and verbose:
        print(f"  자세 · {drop_why} → {kept}장으로 진행", flush=True)
    ok, why = check(meta)
    if not ok:
        raise RuntimeError(f"자세 품질 미달 — {why} ({drop_why})")
    cam = meta["camera"]
    shots = {k: {"R": np.asarray(v["R"], float), "C": np.asarray(v["C"], float)}
             for k, v in meta["shots"].items()}
    ref = meta["reference_lla"]
    M, res_fit = ortho.enu_to_utm_affine(ref["latitude"], ref["longitude"])
    frames = Frames(date, source)

    # ② 수면 평면 --------------------------------------------------------
    z = ortho.solve_plane(frames.primary, shots, cam, meta, verbose=verbose)
    if z is None:
        raise RuntimeError("수면 평면 탐색 실패 — 겹치는 짝을 못 찾았다")

    # ③④ 판정 + 합성 ----------------------------------------------------
    #   ★ 판정 넷(NDCI · Chl-a 두 식 · U-Net)을 **한 번의 합성으로** 같이 낸다.
    #     겹쳐 보고 비교하려면 같은 격자·같은 표본이어야 한다 — 따로 돌리면
    #     프레임을 네 번 읽어 느릴 뿐 아니라 유효 화소가 서로 달라져 비교가 깨진다.
    if engine == "compare":
        eng = make_registry_engine(date, "ndci", verbose=verbose)
        layer_names = list(eng.out_names)
        primary = layer_names.index(eng.primary)
        mode, floor = "mean", 0.0
    else:
        eng, mode, floor = make_engine(engine, ckpt)
        layer_names = ["model" if engine == "model" else "ndci"]
        primary = 0
    if verbose:
        print(f"  합성 · 판정 @{res} m/px · 레이어 {', '.join(layer_names)} …", flush=True)
    # ★ 판정과 지도 배경 RGB 를 **한 번의 훑기로** 낸다.
    #   프레임을 두 번 읽으면 raw 5밴드를 두 번 푸는 셈이라 시간이 그대로 두 배가 된다.
    #   판정 해상도와 지도 해상도가 같을 때만 합칠 수 있다(기본은 둘 다 1 m).
    one_pass = abs(res - map_res) < 1e-9
    mo = ortho.mosaic(frames, shots, cam, z, res,
                      layers=("score", "bands") if one_pass else ("score",),
                      engine=eng, verbose=verbose)

    # ⑤ 격자·등급·폴리곤 — **판정마다 따로** 낸다
    #   판정이 다르면 심각 구역도 달라야 한다. 하나로만 매기면 "NDCI 기준 구역"을
    #   U-Net 위에 얹어 보게 되고, 그건 비교가 아니라 착시다.
    score = mo["score"] if mo["score"].ndim == 3 else mo["score"][None]
    std = mo["score_std"] if mo["score_std"].ndim == 3 else mo["score_std"][None]
    sev_all, zones_all = {}, {}
    for i, nm in enumerate(layer_names):
        s = severity.severity_grid(dict(mo, score=score[i], score_std=std[i]),
                                   floor=floor, mode=mode)
        sev_all[nm] = s
        zones_all[nm] = severity.to_polygons(s, M)
    sev = sev_all[layer_names[primary]]
    zones = zones_all[layer_names[primary]]

    # ⑥ 지도 배경 RGB — 위에서 같이 나왔으면 다시 훑지 않는다
    if one_pass:
        mp = mo
        # RGB 는 밴드의 부분집합 — 다시 훑지 않는다 (Blue,Green,Red,RedEdge,NIR 순)
        mp_rgb = mo["bands"][[2, 1, 0]]
    else:
        if verbose:
            print(f"  지도 배경 RGB @{map_res} m/px …", flush=True)
        mp = ortho.mosaic(frames, shots, cam, z, map_res, layers=("rgb",),
                          verbose=False)
        mp_rgb = mp["rgb"]

    # ── 저장 ------------------------------------------------------------
    e0, n1, _, _ = mo["bounds"]
    # 밴드 이름이 곧 레이어 이름이다 — 화면이 이 이름으로 골라 읽는다
    # ★ 밴드 반사도 정사영상 — 이것이 1차 산출물이다.
    #   판정(규칙·모델)은 이 파일을 읽어 나중에 얹는다. 판정을 바꿔도 프레임을
    #   다시 읽지 않는다(읽기가 비용의 대부분). 모델 학습 입력도 이 파일이다.
    if "bands" in mo:
        _write(os.path.join(out_dir, "bands.tif"),
               list(mo["bands"]) + [mo["count"], mo["water"].astype(np.float32),
                                    mo["cov"].astype(np.float32)],
               ["Blue", "Green", "Red", "RedEdge", "NIR",
                "count", "water", "alpha"],
               M, e0, n1, res)
    _write(os.path.join(out_dir, "score.tif"),
           list(score) + [std[primary], mo["count"],
                          mo["water"].astype(np.float32), mo["cov"].astype(np.float32)],
           list(layer_names) + ["score_std", "count", "water", "alpha"],
           M, e0, n1, res)
    _write(os.path.join(out_dir, "grid.tif"),
           [sev["cell"], sev["grade"].astype(np.float32), sev["valid"].astype(np.float32)],
           ["cell", "grade", "valid"], M, e0, n1, sev["cell_m"])
    me0, mn1, _, _ = mp["bounds"]
    _write(os.path.join(out_dir, "map_rgb.tif"),
           list(mp_rgb) + [mp["cov"].astype(np.float32)],
           ["R", "G", "B", "alpha"], M, me0, mn1, map_res)
    # 판정별 구역 — 화면이 `zones_<판정>.geojson` 을 골라 읽는다
    for nm, gj in zones_all.items():
        json.dump(gj, open(os.path.join(out_dir, f"zones_{nm}.geojson"), "w",
                           encoding="utf-8"), ensure_ascii=False)
    json.dump(zones, open(os.path.join(out_dir, "zones.geojson"), "w", encoding="utf-8"),
              ensure_ascii=False)

    info = {
        "date": date, "engine": engine, "ckpt": ckpt, "source": frames.source,
        "wsurf_m": round(float(z), 2), "score_res_m": res, "map_res_m": map_res,
        "cell_m": sev["cell_m"], "mode": sev["mode"], "floor": sev["floor"],
        "frames_used": mo["used"], "coverage": round(float(mo["cov"].mean()), 4),
        "water_frac": round(float(mo["water"][mo["cov"]].mean()), 4),
        "overlap_median": round(float(np.median(mo["count"][mo["cov"]])), 2),
        "cells_valid": sev["cells_valid"], "cell_median": sev["cell_median"],
        "cell_p95": sev["cell_p95"], "grades": sev["grades"],
        "zones": len(zones["features"]),
        # 화면이 켜고 끌 수 있는 판정 레이어 (등급·구역은 판정마다 따로 있다)
        "layers": list(layer_names), "primary": layer_names[primary],
        "layer_note": getattr(eng, "note", None),
        "layer_meta": [e.to_dict() for e in getattr(eng, "entries", [])],
        # ⚠ 셀 수는 판정마다 같다 — 등급을 **분위수**(상위 5·10·30%)로 자르기 때문이다.
        #   다른 것은 그 셀이 **어디인가**다. 구역 개수와 임계값이 그 차이를 보여준다.
        "grades_by_layer": {nm: sev_all[nm]["grades"] for nm in layer_names},
        "zones_by_layer": {nm: len(zones_all[nm]["features"]) for nm in layer_names},
        "cell_stats_by_layer": {nm: {"median": sev_all[nm]["cell_median"],
                                     "p95": sev_all[nm]["cell_p95"]}
                                for nm in layer_names},
        "pose": {"n_shots": meta["n_shots"],
                 "reconstructed_ratio": (meta.get("sfm") or {}).get("reconstructed_ratio"),
                 "gps_residual_median": (meta.get("gps_residual_m") or {}).get("median"),
                 "odm_sec": (meta.get("elapsed_sec") or {}).get("odm")},
        "affine_residual_mm": round(res_fit * 1000, 2),
        "sec": round(time.time() - t0, 1),
    }
    json.dump(info, open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    if verbose:
        g = sev["grades"]
        print(f"  ✅ {out_dir}")
        print(f"     수면 z={z:.1f}m · 프레임 {mo['used']}장 · 피복 "
              f"{info['coverage']*100:.1f}% · 물 {info['water_frac']*100:.1f}% "
              f"· 겹침 {info['overlap_median']:.1f}장")
        print(f"     물 셀 {sev['cells_valid']:,} · 셀값 중앙 {sev['cell_median']} "
              f"· p95 {sev['cell_p95']}")
        print("     " + " · ".join(
            f"{n} {g[n]['cells']:,}셀 {g[n]['km2']}km²" for n, _, _ in severity.GRADES))
        print(f"     구역 폴리곤 {len(zones['features'])}개 · 총 {info['sec']:.0f}초")
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(prog="algae_ortho",
                                 description="raw 드론 사진 → 녹조 심각 구역 지도")
    ap.add_argument("--date", required=True)
    ap.add_argument("--engine", choices=["compare", "rule", "model"], default="compare",
                    help="compare = 네 판정 동시(기본) · rule = NDCI 만 · model = U-Net 만")
    ap.add_argument("--ckpt", default=os.path.join(PROJ, "runs", "base_6ch", "best.pt"))
    ap.add_argument("--source", choices=["auto", "frames", "raw"], default="auto")
    ap.add_argument("--res", type=float, default=SCORE_RES)
    ap.add_argument("--map-res", dest="map_res", type=float, default=MAP_RES)
    ap.add_argument("--force-pose", action="store_true")
    a = ap.parse_args(argv)
    run_date(a.date, a.engine, a.ckpt, a.source, a.res, a.map_res, a.force_pose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
