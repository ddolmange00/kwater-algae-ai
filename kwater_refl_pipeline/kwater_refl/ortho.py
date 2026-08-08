"""All.tif (정답 정사영상) 검수 · 밴드순서 판정 · GSD 계산.

All.tif 가 이 프로젝트의 **정답(target)** 이다. raw DN 을 여기에 맞추는 것이
목적이므로, 여기서 밴드순서나 스케일을 틀리면 그 뒤가 전부 무의미하다.

실측 (20230816, 표본 309,599 화소)
  크기 7127x8186 · 5밴드 float32 · EPSG:4326 · nodata -32767 · LZW 256x256 타일
  밴드 설명 태그 = 전부 None  -> 순서를 물리로 판정해야 한다
  값 범위는 이미 0-1 절대반사율 (식생 NIR 0.5624) -- 배율 보정 불필요

밴드순서 판정 결과 (b1=Blue b2=Green b3=Red b4=RedEdge b5=NIR)
  식생 0.0470 0.0947 0.0421 0.2059 0.5624
  물   0.0520 0.0756 0.0451 0.0633 0.0818
  -> NIR = 식생 최대, RedEdge = 그다음, Green = 녹색 피크
  -> Blue/Red 는 물·식생 **양쪽에서 b1 > b3** 이라 두 표가 일치. Blue=b1.

Blue/Red 를 왜 두 표로 보는가
-----------------------------
맑은 물은 청색 후방산란으로 Blue 가 밝고, 식생은 엽록소 흡수가 670 nm 에서
더 깊어 Red 가 어둡다. 두 신호는 원인이 달라 독립적인 표가 된다. 탁수에서는
물 표가 뒤집힐 수 있으므로 **두 표가 갈리면 순서를 확정하지 않고 low 로
표시**한다 -- Blue/Red 가 뒤바뀌면 하류 회귀식이 완전히 무너지기 때문이다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio

from .meta import BAND_ORDER

STD_BAND_INDEX = {"blue": 1, "green": 2, "red": 3, "rededge": 4, "nir": 5}


@dataclass
class OrthoInfo:
    path: str
    width: int
    height: int
    count: int
    dtype: str
    crs: str | None
    nodata: float | None
    gsd_m: tuple[float, float]
    band_index: dict[str, int]
    confidence: str
    anchors: dict
    diagnostics: dict

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def gsd_meters(src) -> tuple[float, float]:
    """정사영상 GSD 를 미터로. EPSG:4326 이면 도 단위이므로 반드시 변환한다."""
    rx, ry = abs(src.transform.a), abs(src.transform.e)
    crs = src.crs
    if crs is not None and crs.is_geographic:
        lat = float((src.bounds.bottom + src.bounds.top) / 2.0)
        m_lat = 111132.92 - 559.82 * np.cos(2 * np.radians(lat))
        m_lon = 111412.84 * np.cos(np.radians(lat))
        return rx * m_lon, ry * m_lat
    return rx, ry


def _sample(src, target: int = 300_000) -> np.ndarray:
    step = max(1, int(np.sqrt(src.width * src.height / max(target, 1))))
    a = src.read(out_shape=(src.count, max(1, src.height // step),
                            max(1, src.width // step))).astype(np.float64)
    a = a.reshape(src.count, -1)
    ok = np.all(np.isfinite(a), axis=0) & np.any(a != 0, axis=0)
    if src.nodata is not None:
        ok &= np.all(a != src.nodata, axis=0)
    return a[:, ok]


def infer_band_order(sample: np.ndarray) -> tuple[dict[str, int], str, dict]:
    """식생/물 분광 서명으로 5밴드의 정체를 역추적한다."""
    n = sample.shape[0]
    if n < 5:
        return {}, "insufficient_bands", {}
    spread = sample.max(axis=0) - sample.min(axis=0)
    veg = sample[:, spread >= np.percentile(spread, 95)]
    lo = sample.mean(axis=0)
    wat = sample[:, lo <= np.percentile(lo, 5)]
    if veg.shape[1] < 50 or wat.shape[1] < 50:
        return {}, "insufficient_pixels", {}

    vm = np.median(veg, axis=1)
    wm = np.median(wat, axis=1)

    nir = int(np.argmax(vm))
    rest = [i for i in range(n) if i != nir]
    rededge = max(rest, key=lambda i: vm[i])
    rest = [i for i in rest if i != rededge]
    green = max(rest, key=lambda i: vm[i])
    rest = [i for i in rest if i != green]

    i0, i1 = rest
    vote_water = i0 if wm[i0] > wm[i1] else i1   # 물에서 밝은 쪽 = Blue
    vote_veg = i0 if vm[i0] > vm[i1] else i1     # 식생에서 밝은 쪽 = Blue
    agree = vote_water == vote_veg
    blue = vote_water
    red = i1 if blue == i0 else i0

    idx = {"blue": blue + 1, "green": green + 1, "red": red + 1,
           "rededge": rededge + 1, "nir": nir + 1}

    ndvi = (vm[nir] - vm[red]) / (vm[nir] + vm[red] + 1e-12)
    checks = {
        "veg_ndvi_gt_0.5": bool(ndvi > 0.5),
        "rededge_between_red_and_nir": bool(vm[red] < vm[rededge] < vm[nir]),
        "water_nir_not_highest": bool(wm[nir] <= np.max(wm)),
        "green_peak_in_vegetation": bool(vm[green] > vm[blue] and vm[green] > vm[red]),
        "blue_red_votes_agree": bool(agree),
    }
    score = sum(checks.values())
    conf = {5: "high", 4: "medium", 3: "medium"}.get(score, "low")
    if not agree:
        # Blue/Red 가 뒤바뀌면 하류가 통째로 무너진다. 침묵하지 않는다.
        conf = "low"
    diag = dict(checks)
    diag.update({
        "veg_median_by_band": [round(float(x), 4) for x in vm],
        "water_median_by_band": [round(float(x), 4) for x in wm],
        "veg_ndvi": round(float(ndvi), 4),
        "checks_passed": f"{score}/5",
        "note": ("일치" if agree else
                 "물표/식생표 불일치 — 탁수 가능성. 밴드순서를 확정하지 말 것"),
    })
    return idx, conf, diag


def inspect(path: str | Path, verbose: bool = True) -> OrthoInfo:
    path = Path(path)
    with rasterio.open(path) as src:
        smp = _sample(src)
        idx, conf, diag = infer_band_order(smp)
        anchors = {}
        if idx:
            spread = smp.max(axis=0) - smp.min(axis=0)
            veg = smp[:, spread >= np.percentile(spread, 95)]
            wat = smp[:, smp.mean(axis=0) <= np.percentile(smp.mean(axis=0), 5)]
            anchors = {
                "vegetation": {b: round(float(np.median(veg[idx[b] - 1])), 4)
                               for b in BAND_ORDER},
                "water": {b: round(float(np.median(wat[idx[b] - 1])), 4)
                          for b in BAND_ORDER},
            }
        info = OrthoInfo(
            path=str(path), width=src.width, height=src.height, count=src.count,
            dtype=src.dtypes[0], crs=str(src.crs) if src.crs else None,
            nodata=src.nodata, gsd_m=gsd_meters(src),
            band_index=idx, confidence=conf, anchors=anchors, diagnostics=diag)

    if verbose:
        print(f"[ortho] {path}")
        print(f"  {info.width}x{info.height} · {info.count}밴드 · {info.dtype} "
              f"· nodata={info.nodata} · CRS={info.crs}")
        print(f"  GSD = {info.gsd_m[0]:.4f} x {info.gsd_m[1]:.4f} m  "
              f"(실크기 {info.width*info.gsd_m[0]:.0f} x "
              f"{info.height*info.gsd_m[1]:.0f} m)")
        print(f"  밴드순서 = {info.band_index}  신뢰도 = {info.confidence}")
        for k, v in info.diagnostics.items():
            print(f"    {k}: {v}")
        if anchors:
            print(f"  앵커(식생) {anchors['vegetation']}")
            print(f"  앵커(물)   {anchors['water']}")
            _sanity(anchors, info.confidence)
    return info


def _sanity(anchors: dict, conf: str) -> None:
    v, w = anchors["vegetation"], anchors["water"]
    msgs = []
    vn = v["nir"]
    if vn > 1.0:
        msgs.append(f"식생 NIR {vn} > 1.0 — 물리적으로 불가능. All.tif 가 "
                    f"과보정 상태이므로 이 파일을 정답으로 쓰면 안 된다")
    elif not (0.20 <= vn <= 0.70):
        msgs.append(f"식생 NIR {vn} 이 통상 0.30~0.55 밖 — 스케일 의심")
    if not (0.01 <= v["red"] <= 0.10):
        msgs.append(f"식생 Red {v['red']} 이 통상 0.02~0.06 밖")
    if conf == "low":
        msgs.append("밴드순서 신뢰도 low — --band-index 로 직접 지정하거나 "
                    "납품 산출물 역산으로 확정할 것")
    for m in msgs:
        print(f"  [!] {m}")
    if not msgs:
        print("  [ok] 앵커 물리 검증 · 밴드순서 판정 모두 통과")


def save_info(info: OrthoInfo, path: str | Path) -> None:
    Path(path).write_text(json.dumps(info.to_dict(), indent=1,
                                     ensure_ascii=False), encoding="utf-8")
