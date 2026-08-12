# -*- coding: utf-8 -*-
"""복사휘도 → 절대 반사율 ρ.

    ρ(x) = π · L(x) / E_horiz(x) · C_band

π 는 램버시안 가정 아래 복사휘도(방향당, /sr)를 반구 전체로 적분하는 상수다.
E_horiz 는 프레임마다 다르므로 비행 중 조도 변화(구름·태양고도)가 자동으로 보정된다.
C_band 는 패널이 정하는 절대 스케일 — `panel.py` 참고.

주의: 여기서 나오는 값은 **대기·수면 보정 전** 반사율이다. 육상은 이대로 써도 되지만
수면은 표면반사(글린트)가 섞여 있어 Chl-a 같은 물리량으로 넘어가려면 `v2/glint/` 가 필요하다.
겹치는 프레임 간 NDCI 상관이 0.52 에 그치는 원인이 이것이다 (v2/README.md ④).

밴드 정합(co-registration)은 여기서 하지 않는다. 방사보정과 기하보정은 별개 단계다.
"""
import numpy as np

from radiometry.meta import BANDS, read_band
from radiometry.radiance import radiance


def reflectance(meta, c_band, dn=None):
    """단일 밴드 절대 반사율. c_band 는 스칼라."""
    return (radiance(meta, dn) * np.pi / meta["E_horiz"] * c_band).astype(np.float32)


def reflectance_stack(band_paths, C_band, dtype=np.float32):
    """캡처 하나 → (5, H, W) 반사율 스택 + 유효마스크.

    band_paths : {밴드: tif 경로}   (meta.find_captures() 의 값)
    C_band     : {밴드: 계수}       (panel.load_c_band())
    반환       : (stack (5,H,W), valid (H,W) bool)

    valid 는 '방사보정이 성립한 화소'만 True — 포화(DN 상한)와 흑색레벨 이하를 뺀다.
    정합 crop 등 기하 쪽 무효영역은 이후 단계에서 AND 로 합친다.
    """
    if set(band_paths) < set(BANDS):
        raise ValueError(f"밴드 부족: {sorted(set(BANDS) - set(band_paths))}")
    if set(C_band) < set(BANDS):
        raise ValueError(f"C_band 부족: {sorted(set(BANDS) - set(C_band))}")

    out, ok = [], None
    for b in BANDS:
        m = read_band(band_paths[b])
        if not m.usable:
            raise ValueError(f"{band_paths[b]}: 계수 부족 {m.missing}")
        dn = m["dn"]
        r = reflectance(m, C_band[b])
        # 포화 화소는 실제 밝기를 모른다 (16bit 상한 근처). 반사율이 아니라 하한값일 뿐.
        good = (dn > m["bl"]) & (dn < 65000) & np.isfinite(r)
        ok = good if ok is None else (ok & good)
        out.append(r)
    return np.stack(out).astype(dtype), ok


def band_index(name):
    """BANDS 안의 위치 — 스택에서 밴드 꺼낼 때."""
    return BANDS.index(name)


def norm_diff(a, b):
    """정규화 차분지수 (a−b)/(a+b). 분모가 0 에 가까운 화소만 0.

    고정 epsilon 을 더하면 반사율 스케일이 작을 때 분모를 지배해 지수가 뭉개진다.
    (v1 이 겪었던 문제 — GLOBAL_SCALE 이 1e-17 이던 시절 NDCI 가 부호만 남았다.)
    나눌 수 있는 화소만 실제로 나눠 스케일 불변을 보장한다.
    """
    a = np.asarray(a, np.float64)
    b = np.asarray(b, np.float64)
    den = a + b
    out = np.zeros(den.shape, np.float32)
    m = np.abs(den) > np.finfo(np.float32).tiny
    out[m] = ((a[m] - b[m]) / den[m]).astype(np.float32)
    return out


def ndci(stack):
    """(RedEdge − Red) / (RedEdge + Red).  stack 은 reflectance_stack() 출력."""
    return norm_diff(stack[band_index("RedEdge")], stack[band_index("Red")])


def ndwi(stack):
    """(Green − NIR) / (Green + NIR)."""
    return norm_diff(stack[band_index("Green")], stack[band_index("NIR")])
