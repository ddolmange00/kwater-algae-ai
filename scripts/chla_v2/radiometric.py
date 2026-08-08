# -*- coding: utf-8 -*-
"""Stage0 — 방사·대기 보정 (비행별 offset 원천 제거).  개발: 팀원

핵심(자료조사 Agent1): 저고도 UAV offset의 1차 원인은 대기가 아니라 '조도/노출 정규화 누락'.
  → ★DLS HorizontalIrradiance로 ρ=π·L/Ed 정식 반사율 변환(비행별+비행내 조도 원천 정규화)이 정답.

★실측 확정(2026-07-13, XMP): 우리 프레임에 **DLS irradiance 전밴드 존재**(선결#2 해결) +
  RadiometricCalibration[a1,a2,a3]·VignettingPolynomial·VignettingCenter·DarkRowValue·SolarElevation 전부 존재.
  → 정식 MicaSense 반사율 보정이 데이터만으로 완전 가능(가정 아님). 패널은 절대 크로스체크용(명목 0.5로 충분).

권장 경로: micasense/imageprocessing `Capture.compute_reflectance(irradiance)` 그대로 사용(정확한 vignette·radiometric).
  아래는 그 참조 구현 + DLS 조도 division(핵심 offset 제거 스텝).
근거: micasense/imageprocessing · DroneWQ · Poncet2019·Cao2023 · Windle&Silsbe 2021(탁수 NIR>0).
"""
import os, re
import numpy as np

# MicaSense 표준 패널 밴드별 인증 반사율(예시 근사값 — ★실제 패널 인증서 값으로 교체 필수).
PANEL_REFLECTANCE = np.array([0.50, 0.50, 0.50, 0.50, 0.49])   # [B,G,R,RE,NIR]


def panel_irradiance(panel_radiance, panel_reflectance=PANEL_REFLECTANCE):
    """패널 radiance(밴드별) → 하향 조도 E(λ)=π·L_panel/ρ_panel. panel_radiance=(5,)."""
    return np.pi * np.asarray(panel_radiance, float) / (np.asarray(panel_reflectance, float) + 1e-9)


def to_reflectance(radiance_bands, E):
    """radiance → 반사율 ρ=π·L/E (empirical-line 단일패널). radiance_bands=(...,5)."""
    return np.pi * np.asarray(radiance_bands, float) / (np.asarray(E, float).reshape(1, 1, -1) + 1e-9)


def dos_offset(reflectance, water_mask, pct=2.0):
    """DOS 가법 offset 추정: 물영역 각 밴드의 하위 pct 분위(탁수라 0 아닌 NIR>0 실값). 반환 (5,)."""
    refl = np.asarray(reflectance, float)
    dark = np.array([np.percentile(refl[..., i][water_mask], pct) for i in range(refl.shape[-1])])
    return dark


def dos_correct(reflectance, water_mask, pct=2.0):
    """반사율에서 비행별 가법 path offset 감산(밴드비 계산 '전'에 적용). 음수는 0 clip."""
    dark = dos_offset(reflectance, water_mask, pct)
    return np.clip(np.asarray(reflectance, float) - dark.reshape(1, 1, -1), 0, None), dark


def extract_panel_radiance(frame_dir, panel_cids, band_loader, band_order):
    """패널 프레임(예 0000-0002)에서 밴드별 패널 radiance 중앙값 추출.
       band_loader(frame_dir, cid, band)->2D radiance(green_algae_from_frames.load_rad 등),
       band_order=['Blue','Green','Red','Rededge','Nir']. 밝고 평탄한 패널영역만.
       반환 (5,) 또는 실패시 None."""
    per_band = [[] for _ in band_order]
    for cid in panel_cids:
        bands = [band_loader(frame_dir, cid, b) for b in band_order]
        if any(v is None for v in bands):
            continue
        X = np.stack(bands, 0)                                   # (5,H,W)
        p99 = np.nanpercentile(X.reshape(5, -1), 99, axis=1).reshape(5, 1, 1) + 1e-9
        panel = (X / p99).min(0) > 0.6                           # 전밴드 밝은 = 회색 패널
        if panel.sum() < 100:
            continue
        for i in range(5):
            per_band[i].append(np.median(X[i][panel]))
    if not per_band[0]:
        return None
    return np.array([np.mean(v) for v in per_band])


# ---- DLS 기반 정식 반사율 (실측 확정: 우리 프레임에 DLS irradiance 전밴드 존재) ----

def _xmp(tif_path):
    raw = open(tif_path, "rb").read()
    m = re.search(rb"<x:xmpmeta.*?</x:xmpmeta>", raw, re.S)
    return m.group().decode("utf-8", "replace") if m else ""


def _seq(x, tag):
    m = re.search(rf"<[^:>]+:{tag}>\s*<rdf:Seq>(.*?)</rdf:Seq>", x, re.S)
    if not m:
        return None
    return [float(v) for v in re.findall(r"<rdf:li[^>]*>([^<]+)</rdf:li>", m.group(1))]


def _val(x, tag):
    m = re.search(rf"<[^:>]+:{tag}>([^<]+)</[^:>]+:{tag}>", x)
    return float(m.group(1)) if m else None


def read_micasense_meta(tif_path):
    """한 밴드 프레임 XMP → 정식 보정에 필요한 값. (DLS irradiance·radiometric cal·vignette·darkrow)."""
    x = _xmp(tif_path)
    return {
        "band": (re.search(r"<Camera:BandName>([^<]+)", x) or [None, None])[1]
                if re.search(r"<Camera:BandName>([^<]+)", x) else None,
        "wavelength": _val(x, "CentralWavelength"),
        "dls_horizontal": _val(x, "HorizontalIrradiance"),      # ★조도(틸트보정) — 핵심
        "dls_raw": _val(x, "Irradiance"),
        "solar_elevation": _val(x, "SolarElevation"),
        "radiometric_cal": _seq(x, "RadiometricCalibration"),   # [a1,a2,a3]
        "vignette_poly": _seq(x, "VignettingPolynomial"),
        "vignette_center": _seq(x, "VignettingCenter"),
        "dark_rows": _seq(x, "DarkRowValue"),
    }


def reflectance_from_dls(radiance_bands, Ed_horizontal):
    """radiance → 반사율 ρ=π·L/Ed. Ed_horizontal=(5,) 밴드별 DLS HorizontalIrradiance.
       ★각 프레임을 '자기 측정 조도'로 정규화 → 비행별+비행내 조도 offset 원천 제거(offset 4전선 ①의 정식판).
       주의: 정확한 DN→radiance(vignette·row-gradient)는 micasense 라이브러리 권장 —
             read_micasense_meta의 계수로 재현하거나 Capture.compute_reflectance(Ed) 사용."""
    L = np.asarray(radiance_bands, float)
    Ed = np.asarray(Ed_horizontal, float).reshape(1, 1, -1)
    return np.pi * L / (Ed + 1e-9)


def dls_irradiance_per_band(frame_dir, cid, suf_map, band_order):
    """한 캡처의 5밴드 DLS HorizontalIrradiance 벡터 (5,). suf_map={'Blue':'1',...}, band_order=[...]."""
    Ed = []
    for b in band_order:
        p = os.path.join(frame_dir, b, f"IMG_{cid}_{suf_map[b]}.tif")
        meta = read_micasense_meta(p) if os.path.exists(p) else {}
        Ed.append(meta.get("dls_horizontal") or meta.get("dls_raw") or np.nan)
    return np.array(Ed, float)
