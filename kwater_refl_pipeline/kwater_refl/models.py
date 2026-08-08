"""raw DN -> 절대반사율 변환 모델 후보 8종.

전부 **밴드별로 계수를 따로 가진다.** 밴드마다 노출·ISO·감도·일사량이 전부
다르기 때문이다 (실측 IMG_0100: exposure 0.00099~0.00133 s, ISO 200/400/800,
BandSensitivity 7.6e8~1.79e9, Irradiance 0.187~0.398).

모델 사슬 -- 뒤로 갈수록 항이 하나씩 붙는다
---------------------------------------------
  M0 raw          DN / 65535                      아무 보정 없음 (기준선)
  M1 dark         (DN - dark) / 65535             암전류 제거
  M2 exposure     M1 / (t * g)                    노출시간·게인 정규화
  M3 sensitivity  (DN - dark) / (t * g * S)       밴드 감도 정규화
  M4 irradiance   pi * M3 / E                     DLS 일사량 정규화 = 물리 완성형
  M5 vignette     M4 * V_b(r)                     경험적 비네팅 보정
  M6 empirical    a_b * M5 + c_b                  물리 완성형 + 경험식
  M7 direct       alpha_b * M2 + beta_b           대조군 (일사량 빼고 직접 회귀)
  M8 best         p_b * (M2 * V_b(r)) + q_b       ★ 최종 권장 (실측으로 선정)

  t = ExposureTime, g = ISO/100, S = BandSensitivity, E = Camera:Irradiance
  r = 화면 중심으로부터의 정규화 반경 (모서리 = 1)

왜 M4 에서 멈추면 안 되는가
---------------------------
Pix4D 가 XMP 를 다시 쓰면서 **밴드별 감도 계수 a1 과 비네팅 다항식을 지웠다**
(meta.py 참조). a1 이 없으면 절대 배율이 물리로 닫히지 않는다. 실측으로도
M4 는 All.tif 대비 밴드마다 2.72~4.81 배 어긋났고, 그 배율이 밴드별로 제각각
이라 공통 상수로도 흡수되지 않는다. 그 빠진 자리를 All.tif 를 정답으로 삼는
밴드별 1차식이 메운다.

왜 최종 모델이 M6 가 아니라 M8 인가 (실측 결과)
----------------------------------------------
**DLS 일사량 정규화(1/E)가 오히려 해롭다.** 20230816 · 23캡처 · 밴드당 390만
화소에서 항을 하나씩 켜며 잰 R2:

    밴드        M2      M2*V      M4     M4*V     1/E 효과   V 효과
    blue     0.6011   0.6015   0.3975  0.3972    -0.2036   +0.0005
    green    0.7185   0.7176   0.4695  0.4682    -0.2490   -0.0009
    red      0.5072   0.5074   0.3811  0.3808    -0.1262   +0.0002
    rededge  0.4520   0.4564   0.2586  0.2621    -0.1934   +0.0044
    nir      0.6140   0.6311   0.4643  0.4826    -0.1497   +0.0170

1/E 는 전 밴드에서 R2 를 0.13~0.25 깎는다. Camera:Irradiance 는 캡처마다
2.1~2.3 배나 출렁이는데(DLS 가 기체 자세를 그대로 타는 원시 측정값이다.
실측 IrradiancePitch 20.9 deg) **그 출렁임이 All.tif 에는 들어 있지 않다.**
즉 납품 정사영상은 DLS 기반 반사율 보정을 쓰지 않았다. 정답에 없는 변동을
모델이 집어넣으면 캡처간 분산만 늘어난다.

그래서 최종 모델 M8 은 **일사량 항을 빼고 비네팅만 남긴다.** "물리적으로
완전한 쪽이 항상 낫다" 가 아니라 **정답이 실제로 어떻게 만들어졌는지에
맞추는 것** 이 이 과제의 정답이다. M4~M6 은 그 판단의 근거로 남겨 둔다.

비네팅을 왜 '경험적'으로 넣는가
-------------------------------
다항식이 XMP 에 없으므로 raw/ortho 비의 반경 프로파일에서 직접 추정한다.
실측한 외곽/중심 비: blue 1.12 · green 1.09 · red 1.18 · rededge 1.36 · nir 1.55.
기여는 NIR 에서만 뚜렷하지만(+0.017) 전 밴드에 같은 형태로 적합해 둔다 --
날짜·기체가 바뀌면 달라질 수 있어서다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .meta import BAND_ORDER, BandMeta, SATURATION_DN

MODEL_NAMES = ["M0_raw", "M1_dark", "M2_exposure", "M3_sensitivity",
               "M4_irradiance", "M5_vignette", "M6_empirical", "M7_direct",
               "M8_best"]

#: 계수 적합이 필요한 모델
FITTED_MODELS = {"M5_vignette", "M6_empirical", "M7_direct", "M8_best"}


@dataclass
class BandCoef:
    """밴드 하나의 적합 계수."""

    vignette: list[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])
    """V(r) = p0*r^4 + p1*r^2 + p2  (r^2 에 대한 2차 다항식). 기본값 = 보정 없음."""

    slope: float = 1.0          # M6 a_b
    intercept: float = 0.0      # M6 c_b
    direct_slope: float = 1.0       # M7 alpha_b
    direct_intercept: float = 0.0   # M7 beta_b
    best_slope: float = 1.0         # M8 p_b
    best_intercept: float = 0.0     # M8 q_b

    n_samples: int = 0
    r2_fit: float = float("nan")

    def to_dict(self) -> dict:
        return {"vignette": [float(v) for v in self.vignette],
                "slope": self.slope, "intercept": self.intercept,
                "direct_slope": self.direct_slope,
                "direct_intercept": self.direct_intercept,
                "best_slope": self.best_slope,
                "best_intercept": self.best_intercept,
                "n_samples": self.n_samples, "r2_fit": self.r2_fit}

    @classmethod
    def from_dict(cls, d: dict) -> "BandCoef":
        return cls(**{k: d[k] for k in d if k in cls.__dataclass_fields__})


def radial_norm(shape: tuple[int, int]) -> np.ndarray:
    """중심 기준 정규화 반경 (모서리 = 1.0)."""
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    r = np.hypot(xx - (w - 1) / 2.0, yy - (h - 1) / 2.0)
    return r / r.max()


def vignette_gain(coef: list[float], r: np.ndarray) -> np.ndarray:
    """V(r) -- M4 에 곱해 주변부 감광을 되살리는 이득."""
    return np.polyval(np.asarray(coef, dtype=np.float64), r ** 2)


def valid_mask(dn: np.ndarray, m: BandMeta) -> np.ndarray:
    """포화·암전류 이하 화소를 제외한다. 둘 다 모델을 무의미하게 만든다."""
    return np.isfinite(dn) & (dn < SATURATION_DN) & (dn > m.dark)


def apply_model(dn: np.ndarray, m: BandMeta, name: str,
                coef: BandCoef | None = None,
                r: np.ndarray | None = None) -> np.ndarray:
    """DN 배열에 모델 하나를 적용해 반사율 추정치를 돌려준다.

    유효하지 않은 화소는 NaN 이다. 호출부에서 그대로 마스킹에 쓸 수 있다.
    """
    if name not in MODEL_NAMES:
        raise ValueError(f"알 수 없는 모델: {name} (가능: {MODEL_NAMES})")
    dn = np.asarray(dn, dtype=np.float64)
    ok = valid_mask(dn, m)
    d = np.where(ok, dn - m.dark, np.nan)

    if name == "M0_raw":
        return (np.where(ok, dn, np.nan) / 65535.0).astype(np.float32)
    if name == "M1_dark":
        return (d / 65535.0).astype(np.float32)

    tg = m.exposure * m.gain
    m2 = d / (65535.0 * tg)
    if name == "M2_exposure":
        return m2.astype(np.float32)

    m3 = d / (tg * m.sensitivity)
    if name == "M3_sensitivity":
        return m3.astype(np.float32)

    m4 = np.pi * m3 / m.irradiance
    if name == "M4_irradiance":
        return m4.astype(np.float32)

    if coef is None:
        raise ValueError(f"{name} 은 적합 계수가 필요합니다 (fit 먼저 실행)")
    if r is None:
        r = radial_norm(dn.shape)

    m5 = m4 * vignette_gain(coef.vignette, r)
    if name == "M5_vignette":
        return m5.astype(np.float32)
    if name == "M6_empirical":
        return (coef.slope * m5 + coef.intercept).astype(np.float32)
    if name == "M7_direct":
        return (coef.direct_slope * m2 + coef.direct_intercept).astype(np.float32)
    if name == "M8_best":
        v = m2 * vignette_gain(coef.vignette, r)
        return (coef.best_slope * v + coef.best_intercept).astype(np.float32)
    raise AssertionError("도달 불가")


def apply_capture(dn_by_band: dict[str, np.ndarray],
                  meta_by_band: dict[str, BandMeta],
                  name: str,
                  coefs: dict[str, BandCoef] | None = None
                  ) -> dict[str, np.ndarray]:
    """캡처 하나(5밴드)에 모델을 적용한다."""
    shape = next(iter(dn_by_band.values())).shape
    r = radial_norm(shape)
    out = {}
    for b in BAND_ORDER:
        if b not in dn_by_band:
            continue
        c = (coefs or {}).get(b)
        out[b] = apply_model(dn_by_band[b], meta_by_band[b], name, coef=c, r=r)
    return out


def describe(name: str) -> str:
    return {
        "M0_raw": "DN/65535 — 무보정 기준선",
        "M1_dark": "암전류(DarkRow) 제거",
        "M2_exposure": "+ 노출시간·게인 정규화",
        "M3_sensitivity": "+ BandSensitivity 정규화",
        "M4_irradiance": "+ DLS 일사량 정규화 (물리 완성형, 적합계수 없음)",
        "M5_vignette": "+ 경험적 비네팅 보정 V(r)",
        "M6_empirical": "+ 밴드별 경험식 a·x+c  ★최종",
        "M7_direct": "M2 에서 바로 밴드별 회귀 (일사량 제외 대조군)",
        "M8_best": "M2 · V(r) 에 밴드별 경험식 — 일사량 제외 + 비네팅 포함 ★최종",
    }[name]
