"""캡처별로 (모델 입력, All.tif 정답) 화소 짝을 뽑는다.

이 모듈이 학습·검증 데이터를 만든다. 캡처 하나마다
  1) 5밴드 raw DN 을 읽고
  2) GPS 로 정사영상 탐색창을 잡고
  3) ORB 정합으로 정사영상을 raw 격자로 되돌린 뒤
  4) 화소별 (M2, M4, 반경 r, All.tif 반사율 y) 를 뽑아 저장한다

M2·M4 를 둘 다 남기는 이유
--------------------------
M4(물리 완성형)는 M5·M6 의 입력이고, M2(노출·게인까지만)는 대조군 M7 의
입력이다. 두 번 읽지 않으려고 한 번에 뽑아 둔다.

부표본(subsample)을 쓰는 이유
-----------------------------
캡처 하나가 1,228,800 화소다. 40캡처면 밴드당 4,900만 화소인데, 인접 화소는
사실상 같은 값이라 정보량이 그만큼 늘지 않는다. 계수 적합에는 과잉이고
메모리만 먹으므로 등간격으로 솎는다. **검증 지표는 솎기 전 전 화소로 따로
계산**하므로(evaluate.py) 성능 수치가 부풀지 않는다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio

from . import capture as cap_mod
from . import match as match_mod
from .meta import BAND_ORDER
from .models import apply_model, radial_norm, valid_mask
from .ortho import OrthoInfo


def _block_mean(a: np.ndarray, k: int) -> np.ndarray:
    """k x k 블록 평균. NaN 은 무시한다."""
    if k <= 1:
        return a
    h, w = a.shape[0] // k * k, a.shape[1] // k * k
    b = a[:h, :w].reshape(h // k, k, w // k, k)
    with np.errstate(invalid="ignore"):
        return np.nanmean(b, axis=(1, 3))


def pair_capture(cap: cap_mod.Capture, src, info: OrthoInfo, *,
                 ground_elev_m: float = match_mod.DEFAULT_GROUND_ELEV_M,
                 margin: float = 2.0, min_inliers: int = 25,
                 subsample: int = 7, block: int = 1
                 ) -> tuple[dict[str, dict[str, np.ndarray]], dict]:
    """캡처 하나에서 밴드별 짝 표본을 뽑는다.

    반환 ({밴드: {'m2','m4','r','y'}}, 진단정보)
    정합에 실패하면 ({}, 진단) 을 돌려준다 -- 위치를 모르면 짝을 지을 수 없다.
    """
    dn, meta = cap_mod.load_capture(cap)
    ref = meta.get("green") or next(iter(meta.values()))
    H_px, W_px = ref.height, ref.width

    diag = {"stem": cap.stem, "capture_id": ref.capture_id,
            "lat": ref.lat, "lon": ref.lon, "alt": ref.alt}

    if not (np.isfinite(ref.lat) and np.isfinite(ref.lon)):
        diag["note"] = "GPS 좌표 없음"
        return {}, diag

    win = match_mod.search_window(src, ref.lat, ref.lon, ref.alt, W_px, H_px,
                                  ground_elev_m=ground_elev_m, margin=margin)
    if win.width < 50 or win.height < 50:
        diag["note"] = "정사영상 범위 밖"
        return {}, diag
    diag["search_window"] = [int(win.col_off), int(win.row_off),
                             int(win.width), int(win.height)]

    idx = [info.band_index[b] for b in BAND_ORDER]
    arr = src.read(idx, window=win, masked=True).astype(np.float32)
    arr = np.ma.filled(arr, np.nan)
    if src.nodata is not None and np.isfinite(src.nodata):
        arr = np.where(arr == src.nodata, np.nan, arr)
    ow = {b: arr[i] for i, b in enumerate(BAND_ORDER)}

    # 정합 기준은 Green -- 수면·식생 대비가 가장 안정적이다
    mr = match_mod.match_to_window(dn["green"], ow["green"],
                                   min_inliers=min_inliers)
    diag.update(mr.to_dict())
    if not mr.ok:
        return {}, diag

    r = radial_norm((H_px, W_px))
    out = {}
    for b in BAND_ORDER:
        y = match_mod.warp_ortho_to_raw(ow[b], mr.H, (H_px, W_px))
        if b == "green":
            diag["valid_frac"] = round(float(np.mean(np.isfinite(y))), 4)
        m2 = apply_model(dn[b], meta[b], "M2_exposure")
        m4 = apply_model(dn[b], meta[b], "M4_irradiance")
        ok = valid_mask(dn[b], meta[b]) & np.isfinite(y) & np.isfinite(m4)
        yb, m2b, m4b, rb = y, m2, m4, r
        if block > 1:
            msk = np.where(ok, 1.0, np.nan)
            yb = _block_mean(np.where(ok, y, np.nan), block)
            m2b = _block_mean(np.where(ok, m2, np.nan), block)
            m4b = _block_mean(np.where(ok, m4, np.nan), block)
            rb = _block_mean(r * msk, block)
            ok = np.isfinite(yb) & np.isfinite(m4b) & np.isfinite(m2b)
        sel = ok.ravel()
        s = max(1, int(subsample))
        out[b] = {
            "m2": np.asarray(m2b).ravel()[sel][::s].astype(np.float32),
            "m4": np.asarray(m4b).ravel()[sel][::s].astype(np.float32),
            "r": np.asarray(rb).ravel()[sel][::s].astype(np.float32),
            "y": np.asarray(yb).ravel()[sel][::s].astype(np.float32),
        }
    diag["n_pairs_per_band"] = int(out[BAND_ORDER[0]]["y"].size)
    return out, diag


def build(caps: list[cap_mod.Capture], ortho_path: str | Path,
          info: OrthoInfo, out_npz: str | Path, *,
          ground_elev_m: float = match_mod.DEFAULT_GROUND_ELEV_M,
          subsample: int = 7, block: int = 1, verbose: bool = True
          ) -> tuple[dict, list[dict]]:
    """캡처 목록 전체에서 짝 표본을 모아 npz 하나로 저장한다."""
    acc = {b: {k: [] for k in ("m2", "m4", "r", "y", "cap")} for b in BAND_ORDER}
    diags = []
    with rasterio.open(ortho_path) as src:
        for i, c in enumerate(caps, 1):
            try:
                pr, d = pair_capture(c, src, info,
                                     ground_elev_m=ground_elev_m,
                                     subsample=subsample, block=block)
            except Exception as e:  # noqa: BLE001
                pr, d = {}, {"stem": c.stem, "ok": False,
                             "note": f"error: {type(e).__name__} {e}"}
            diags.append(d)
            if pr:
                for b in BAND_ORDER:
                    for k in ("m2", "m4", "r", "y"):
                        acc[b][k].append(pr[b][k])
                    acc[b]["cap"].append(np.full(pr[b]["y"].size, i - 1,
                                                 dtype=np.int32))
            if verbose:
                tag = "정합" if d.get("ok") else "실패"
                print(f"  [{i:3}/{len(caps)}] {c.stem:10} {tag} "
                      f"inl={d.get('n_inliers', 0):4} "
                      f"err={d.get('reproj_err') if d.get('reproj_err') is not None else '-':>5} "
                      f"n={d.get('n_pairs_per_band', 0):7} {d.get('note', '')}")

    data = {}
    for b in BAND_ORDER:
        for k in ("m2", "m4", "r", "y", "cap"):
            v = acc[b][k]
            data[f"{b}_{k}"] = (np.concatenate(v) if v
                                else np.zeros(0, dtype=np.float32))
    data["stems"] = np.array([c.stem for c in caps])
    np.savez_compressed(out_npz, **data)
    Path(str(out_npz).replace(".npz", "_diag.json")).write_text(
        json.dumps(diags, indent=1, ensure_ascii=False), encoding="utf-8")
    n_ok = sum(1 for d in diags if d.get("ok"))
    if verbose:
        print(f"\n  정합 성공 {n_ok}/{len(caps)} · 밴드당 짝 "
              f"{data[f'{BAND_ORDER[0]}_y'].size:,}개 -> {out_npz}")
    return data, diags
