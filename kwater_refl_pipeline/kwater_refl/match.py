"""raw 캡처 <-> All.tif 기하 대응.

절차
  1) GPS + 고도 + 센서 기하로 정사영상 안의 탐색창을 잡는다 (거친 위치)
  2) 그 창 안에서 ORB + RANSAC 호모그래피로 정밀 정합
  3) 정사영상 창을 raw 격자(1280x960)로 되돌린다

실측 (20230816 IMG_0100, GPS 고도 494.4 m, 수면 EL 76.5 m)
  ortho GSD 0.2585 m · raw GSD 0.2881 m · 비 1.115 · footprint 369 x 277 m
  ORB 특징점 raw 8000 / ortho 8000 -> good 491 -> 인라이어 268 · 재투영오차 1.50 px

정합 품질을 왜 같이 저장하는가
------------------------------
개활수면은 사진측량이 가장 못하는 대상이라 정사영상 기하 자체가 왜곡될 수
있다. 인라이어 수와 재투영오차를 남겨 두면, 계수 적합에서 품질 낮은 캡처를
빼는 판단을 나중에 근거를 갖고 할 수 있다.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from rasterio.errors import WindowError
from rasterio.windows import Window

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

# MicaSense RedEdge-M
SENSOR_PX_PITCH_M = 3.75e-6
FOCAL_M = 5.4388e-3
#: 대청호 상시만수위 EL.76.5 m. 수면 촬영이므로 지면고도 = 수면표고.
DEFAULT_GROUND_ELEV_M = 76.5


@dataclass
class MatchResult:
    ok: bool
    H: np.ndarray | None        # raw 픽셀 -> ortho 창 픽셀
    n_inliers: int
    reproj_err: float
    note: str

    def to_dict(self) -> dict:
        """진단 JSON 에 합칠 필드. **탐색창은 여기 넣지 않는다** -- 창은 호출부가
        GPS 로 잡는 것이라 정합 결과의 소유가 아니고, 여기 두면 호출부가 이미
        기록한 진짜 창을 덮어쓴다(실제로 그런 버그가 있었다)."""
        return {"ok": self.ok, "n_inliers": self.n_inliers,
                "reproj_err": (None if not np.isfinite(self.reproj_err)
                               else round(float(self.reproj_err), 3)),
                "note": self.note}


def raw_gsd(alt_msl_m: float, ground_elev_m: float = DEFAULT_GROUND_ELEV_M
            ) -> float:
    agl = alt_msl_m - ground_elev_m
    return agl * SENSOR_PX_PITCH_M / FOCAL_M


def search_window(src, lat: float, lon: float, alt_msl: float,
                  width_px: int, height_px: int, *,
                  ground_elev_m: float = DEFAULT_GROUND_ELEV_M,
                  margin: float = 2.0,
                  ortho_gsd: float | None = None) -> Window:
    """GPS 기준 탐색창을 **정사영상 픽셀 단위**로 만든다.

    미터 기반 from_bounds 를 쓰지 않고 픽셀로 직접 계산하므로 EPSG:4326
    정사영상에서도 정확하다. 고도가 이상하면 ortho 해상도와 같다고 본다.
    """
    from .ortho import gsd_meters
    if ortho_gsd is None:
        gx, gy = gsd_meters(src)
        ortho_gsd = float(np.sqrt(max(gx * gy, 1e-12)))

    agl = alt_msl - ground_elev_m if np.isfinite(alt_msl) else float("nan")
    g_raw = raw_gsd(alt_msl, ground_elev_m) if (np.isfinite(agl) and agl > 30.0) \
        else ortho_gsd
    ratio = g_raw / ortho_gsd

    row, col = src.index(lon, lat)
    hw = width_px * ratio * margin / 2.0
    hh = height_px * ratio * margin / 2.0
    win = Window(col - hw, row - hh, 2 * hw, 2 * hh)
    win = win.round_offsets().round_lengths()
    try:
        win = win.intersection(Window(0, 0, src.width, src.height))
    except WindowError:
        win = Window(0, 0, 0, 0)      # 정사영상 범위 밖
    return win


def _u8(a: np.ndarray) -> np.ndarray:
    """대비 정규화 후 8bit. raw 는 DN, ortho 는 반사율이라 스케일이 전혀 다르다.
    ORB 는 대비만 보므로 각자 2~98 백분위로 늘려 주면 서로 비교 가능해진다."""
    a = np.asarray(a, dtype=np.float32)
    v = a[np.isfinite(a)]
    if v.size == 0:
        return np.zeros(a.shape, np.uint8)
    lo, hi = np.percentile(v, [2, 98])
    if hi <= lo:
        hi = lo + 1e-6
    out = (np.nan_to_num(a, nan=lo) - lo) / (hi - lo) * 255.0
    return np.clip(out, 0, 255).astype(np.uint8)


def match_to_window(raw: np.ndarray, ortho_win: np.ndarray, *,
                    n_features: int = 8000, ratio: float = 0.75,
                    min_inliers: int = 25, max_reproj_err: float = 5.0
                    ) -> MatchResult:
    """ORB + RANSAC 호모그래피. raw 픽셀 -> ortho 창 픽셀."""
    if cv2 is None:
        return MatchResult(False, None, 0, np.inf, "opencv 미설치")
    a, b = _u8(raw), _u8(ortho_win)
    orb = cv2.ORB_create(nfeatures=n_features, fastThreshold=7)
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 10 or len(kb) < 10:
        return MatchResult(False, None, 0, np.inf, "특징점 부족(균질 수면?)")
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = bf.knnMatch(da, db, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2)
            if m.distance < ratio * n.distance]
    if len(good) < min_inliers:
        return MatchResult(False, None, len(good), np.inf,
                           f"매칭 부족 {len(good)}")
    sp = np.float32([ka[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dp = np.float32([kb[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    H, mask = cv2.findHomography(sp, dp, cv2.RANSAC, 3.0)
    if H is None:
        return MatchResult(False, None, 0, np.inf, "호모그래피 해 없음")
    inl = int(mask.sum())
    proj = cv2.perspectiveTransform(sp, H)
    err = float(np.mean(np.linalg.norm(
        (proj - dp).reshape(-1, 2)[mask.ravel() == 1], axis=1)))
    ok = inl >= min_inliers and err < max_reproj_err
    return MatchResult(ok, H, inl, err,
                       "ok" if ok else f"품질미달 inl={inl} err={err:.2f}")


def warp_ortho_to_raw(ortho_win: np.ndarray, H: np.ndarray,
                      shape: tuple[int, int],
                      valid_threshold: float = 0.999) -> np.ndarray:
    """정사영상 창을 raw 격자로 되돌린다 (H 의 역변환).

    **센티넬 값을 쓰지 않는다.** 무효 화소를 -9999 같은 값으로 채워 넣고
    INTER_LINEAR 로 리샘플하면, 유효 화소와 센티넬 **사이에서 보간된 중간값**
    (예: -975)이 만들어져 어떤 문턱으로도 깨끗이 걸러지지 않는다. 실측에서
    이 누수가 전체의 0.002% 였는데도 크기가 커서 최소제곱을 통째로 지배했다
    (이상치 절단 전 R2 가 0.0001 로 붕괴).

    대신 값과 유효도(0/1)를 **같은 변환으로 따로 리샘플**한 뒤 나눈다.
    유효도가 1 에 못 미치는 화소는 무효 화소가 섞였다는 뜻이므로 버린다.
    """
    if cv2 is None:
        raise RuntimeError("opencv 필요")
    h, w = shape
    a = np.asarray(ortho_win, dtype=np.float32)
    finite = np.isfinite(a)
    flags = cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR
    val = cv2.warpPerspective(np.where(finite, a, 0.0).astype(np.float32), H,
                              (w, h), flags=flags, borderValue=0.0)
    wgt = cv2.warpPerspective(finite.astype(np.float32), H, (w, h),
                              flags=flags, borderValue=0.0)
    ok = wgt >= valid_threshold
    return np.where(ok, val / np.maximum(wgt, 1e-6), np.nan).astype(np.float32)
