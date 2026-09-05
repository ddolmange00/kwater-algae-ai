# -*- coding: utf-8 -*-
"""Green-band image registration for transferring manual label edits.

The core API is deliberately side-effect free: :func:`register_pair` only
examines two arrays and :func:`warp_edit` only returns a new array.  The
command-line benchmark is read-only and writes CSV to stdout unless an
explicit output path is supplied.

Homographies map reference-image coordinates to target-image coordinates.
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Sequence, TextIO

import cv2
import numpy as np


LOWE_RATIO = 0.75
RANSAC_THRESHOLD_PX = 4.0
MIN_INLIERS = 12
MIN_INLIER_RATIO = 0.25
MIN_COVERAGE = 0.03
MIN_SCALE = 0.4
MAX_SCALE = 2.5


@dataclass(frozen=True)
class Registration:
    """Accepted reference-to-target registration and its confidence metrics."""

    homography: np.ndarray
    inliers: int
    inlier_ratio: float
    coverage: float
    score: float
    matches: int = 0
    ecc_correlation: float | None = None

    def __post_init__(self) -> None:
        # Own the matrix so making the immutable registration read-only never
        # changes the caller's input array flags.
        h = np.array(self.homography, dtype=np.float64, copy=True)
        if h.shape != (3, 3):
            raise ValueError(f"homography must be 3x3, got {h.shape}")
        if not np.all(np.isfinite(h)):
            raise ValueError("homography contains non-finite values")
        if abs(float(h[2, 2])) < 1e-12:
            raise ValueError("homography has a zero normalization term")
        h = h / h[2, 2]
        h.setflags(write=False)
        object.__setattr__(self, "homography", h)


@dataclass(frozen=True)
class _Features:
    normalized: np.ndarray
    points: np.ndarray
    descriptors: np.ndarray


def percentile_normalize(green: np.ndarray) -> np.ndarray:
    """Convert a 2-D Green band to robust 8-bit contrast for SIFT/ECC."""
    a = np.asarray(green)
    if a.ndim != 2:
        raise ValueError(f"Green band must be 2-D, got shape {a.shape}")
    finite = np.isfinite(a)
    if not finite.any():
        return np.zeros(a.shape, dtype=np.uint8)
    values = a[finite].astype(np.float32, copy=False)
    lo, hi = np.percentile(values, (1.0, 99.0))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo <= 1e-12:
        return np.zeros(a.shape, dtype=np.uint8)
    scaled = np.zeros(a.shape, dtype=np.float32)
    scaled[finite] = (a[finite].astype(np.float32) - float(lo)) / float(hi - lo)
    return np.rint(np.clip(scaled, 0.0, 1.0) * 255.0).astype(np.uint8)


def _extract_features(
    green: np.ndarray,
    *,
    max_features: int = 3500,
    max_dimension: int = 900,
) -> _Features:
    normalized = percentile_normalize(green)
    h, w = normalized.shape
    scale = min(1.0, float(max_dimension) / max(h, w))
    work = normalized
    if scale < 1.0:
        work = cv2.resize(
            normalized,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_AREA,
        )
    sift = cv2.SIFT_create(nfeatures=max_features)
    keypoints, descriptors = sift.detectAndCompute(work, None)
    if not keypoints or descriptors is None:
        points = np.empty((0, 2), dtype=np.float32)
        descriptors = np.empty((0, 128), dtype=np.float32)
    else:
        points = np.asarray([kp.pt for kp in keypoints], dtype=np.float32) / scale
        descriptors = np.asarray(descriptors, dtype=np.float32)
    return _Features(normalized=normalized, points=points, descriptors=descriptors)


def _hull_coverage(points: np.ndarray, shape: tuple[int, int]) -> float:
    if len(points) < 3:
        return 0.0
    hull = cv2.convexHull(np.asarray(points, dtype=np.float32))
    area = abs(float(cv2.contourArea(hull)))
    h, w = shape
    return area / max(float(h * w), 1.0)


def _projected_corners(
    homography: np.ndarray, shape: tuple[int, int]
) -> np.ndarray | None:
    h, w = shape
    corners = np.array(
        [[0.0, 0.0], [w - 1.0, 0.0], [w - 1.0, h - 1.0], [0.0, h - 1.0]],
        dtype=np.float64,
    )
    projected_h = np.c_[corners, np.ones(4)] @ np.asarray(homography, np.float64).T
    denominators = projected_h[:, 2]
    if (
        not np.all(np.isfinite(projected_h))
        or np.any(np.abs(denominators) < 1e-9)
        or np.any(np.signbit(denominators) != np.signbit(denominators[0]))
    ):
        return None
    projected = projected_h[:, :2] / denominators[:, None]
    return projected.astype(np.float32)


def homography_is_sane(
    homography: np.ndarray,
    ref_shape: tuple[int, int],
    target_shape: tuple[int, int],
    *,
    min_scale: float = MIN_SCALE,
    max_scale: float = MAX_SCALE,
) -> bool:
    """Reject folded/non-finite quadrilaterals and implausible area scale."""
    h = np.asarray(homography, dtype=np.float64)
    if h.shape != (3, 3) or not np.all(np.isfinite(h)):
        return False
    if abs(float(np.linalg.det(h))) < 1e-12:
        return False
    projected = _projected_corners(h, ref_shape)
    if projected is None or not cv2.isContourConvex(projected.reshape(-1, 1, 2)):
        return False
    signed_area = float(cv2.contourArea(projected.reshape(-1, 1, 2), oriented=True))
    if signed_area <= 0.0:
        return False
    ref_h, ref_w = ref_shape
    scale = math.sqrt(signed_area / max(float((ref_h - 1) * (ref_w - 1)), 1.0))
    if not min_scale <= scale <= max_scale:
        return False

    # At least part of the projected reference must touch the target canvas.
    target_h, target_w = target_shape
    target_quad = np.array(
        [[0.0, 0.0], [target_w - 1.0, 0.0],
         [target_w - 1.0, target_h - 1.0], [0.0, target_h - 1.0]],
        dtype=np.float32,
    )
    intersection, _ = cv2.intersectConvexConvex(projected, target_quad)
    return bool(np.isfinite(intersection) and intersection > 1.0)


def registration_is_valid(
    registration: Registration,
    ref_shape: tuple[int, int],
    target_shape: tuple[int, int],
) -> bool:
    """Apply the fixed acceptance thresholds from the propagation plan."""
    return (
        registration.inliers >= MIN_INLIERS
        and registration.inlier_ratio >= MIN_INLIER_RATIO
        and registration.coverage >= MIN_COVERAGE
        and homography_is_sane(registration.homography, ref_shape, target_shape)
    )


def _metrics_from_homography(
    homography: np.ndarray,
    src: np.ndarray,
    dst: np.ndarray,
    ref_shape: tuple[int, int],
    target_shape: tuple[int, int],
    *,
    threshold_px: float = RANSAC_THRESHOLD_PX,
) -> tuple[Registration, np.ndarray]:
    projected = cv2.perspectiveTransform(
        np.asarray(src, dtype=np.float32).reshape(-1, 1, 2),
        np.asarray(homography, dtype=np.float64),
    ).reshape(-1, 2)
    errors = np.linalg.norm(projected - np.asarray(dst, dtype=np.float32), axis=1)
    keep = np.isfinite(errors) & (errors <= threshold_px)
    inliers = int(keep.sum())
    matches = int(len(src))
    ratio = inliers / matches if matches else 0.0
    coverage = 0.0
    if inliers:
        coverage = min(
            _hull_coverage(src[keep], ref_shape),
            _hull_coverage(dst[keep], target_shape),
        )
    score = (
        ratio
        * min(inliers / 100.0, 1.0)
        * min(coverage / 0.25, 1.0)
    )
    return Registration(
        homography=homography,
        inliers=inliers,
        inlier_ratio=float(ratio),
        coverage=float(coverage),
        score=float(score),
        matches=matches,
    ), keep


def _resize_for_ecc(image: np.ndarray, max_dimension: int) -> tuple[np.ndarray, float]:
    h, w = image.shape
    scale = min(1.0, float(max_dimension) / max(h, w))
    if scale == 1.0:
        return image.astype(np.float32) / 255.0, scale
    resized = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return resized.astype(np.float32) / 255.0, scale


def _refine_ecc(
    ref: np.ndarray,
    target: np.ndarray,
    homography: np.ndarray,
    *,
    max_dimension: int = 512,
) -> tuple[np.ndarray, float] | None:
    if ref.shape != target.shape:
        return None
    ref_small, ref_scale = _resize_for_ecc(ref, max_dimension)
    target_small, target_scale = _resize_for_ecc(target, max_dimension)
    scale_ref = np.diag([ref_scale, ref_scale, 1.0])
    scale_target = np.diag([target_scale, target_scale, 1.0])
    initial = scale_target @ np.asarray(homography, np.float64) @ np.linalg.inv(scale_ref)
    initial = (initial / initial[2, 2]).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 50, 1e-5)
    try:
        correlation, refined = cv2.findTransformECC(
            ref_small,
            target_small,
            initial,
            cv2.MOTION_HOMOGRAPHY,
            criteria,
            None,
            5,
        )
    except cv2.error:
        return None
    refined_full = np.linalg.inv(scale_target) @ refined.astype(np.float64) @ scale_ref
    if abs(float(refined_full[2, 2])) < 1e-12:
        return None
    refined_full /= refined_full[2, 2]
    if not np.all(np.isfinite(refined_full)) or not np.isfinite(correlation):
        return None
    return refined_full, float(correlation)


def _register_features(
    ref: _Features,
    target: _Features,
    *,
    refine_ecc: bool,
) -> Registration | None:
    if len(ref.descriptors) < 2 or len(target.descriptors) < 2:
        return None
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    pairs = matcher.knnMatch(ref.descriptors, target.descriptors, k=2)
    good = [pair[0] for pair in pairs
            if len(pair) == 2 and pair[0].distance < LOWE_RATIO * pair[1].distance]
    if len(good) < MIN_INLIERS:
        return None
    src = ref.points[[match.queryIdx for match in good]]
    dst = target.points[[match.trainIdx for match in good]]
    homography, ransac_mask = cv2.findHomography(
        src.reshape(-1, 1, 2),
        dst.reshape(-1, 1, 2),
        cv2.RANSAC,
        RANSAC_THRESHOLD_PX,
        maxIters=5000,
        confidence=0.999,
    )
    if homography is None or ransac_mask is None:
        return None

    # Recompute all metrics from the returned matrix instead of trusting the
    # OpenCV mask, so the same exact 4 px contract also covers ECC output.
    initial, _ = _metrics_from_homography(
        homography, src, dst, ref.normalized.shape, target.normalized.shape
    )
    if not registration_is_valid(initial, ref.normalized.shape, target.normalized.shape):
        return None
    if not refine_ecc:
        return initial

    refined = _refine_ecc(ref.normalized, target.normalized, initial.homography)
    if refined is None:
        return initial
    refined_h, correlation = refined
    candidate, _ = _metrics_from_homography(
        refined_h, src, dst, ref.normalized.shape, target.normalized.shape
    )
    candidate = replace(candidate, ecc_correlation=correlation)
    if not registration_is_valid(candidate, ref.normalized.shape, target.normalized.shape):
        return initial
    return candidate


def register_pair(
    ref_green: np.ndarray,
    target_green: np.ndarray,
    *,
    refine_ecc: bool = True,
    max_features: int = 3500,
    max_dimension: int = 900,
) -> Registration | None:
    """Register two Green bands with SIFT, Lowe 0.75 and 4 px RANSAC.

    The returned homography maps ``ref_green`` pixels into ``target_green``.
    ECC is attempted only after the SIFT/RANSAC registration has passed every
    metric and geometry gate; a failed refinement leaves the valid SIFT result
    unchanged.
    """
    ref_array = np.asarray(ref_green)
    target_array = np.asarray(target_green)
    if ref_array.ndim != 2 or target_array.ndim != 2:
        raise ValueError("ref_green and target_green must both be 2-D")
    ref = _extract_features(
        ref_array, max_features=max_features, max_dimension=max_dimension
    )
    target = _extract_features(
        target_array, max_features=max_features, max_dimension=max_dimension
    )
    return _register_features(ref, target, refine_ecc=refine_ecc)


def warp_edit(
    edit: np.ndarray,
    registration: Registration,
    shape: tuple[int, int],
) -> np.ndarray:
    """Nearest-neighbor warp of an edit-code raster into a target shape."""
    source = np.asarray(edit)
    if source.ndim != 2:
        raise ValueError(f"edit must be 2-D, got shape {source.shape}")
    if len(shape) != 2 or int(shape[0]) <= 0 or int(shape[1]) <= 0:
        raise ValueError(f"shape must be positive (height, width), got {shape}")
    height, width = int(shape[0]), int(shape[1])
    return cv2.warpPerspective(
        source.astype(np.uint8, copy=False),
        registration.homography,
        (width, height),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    ).astype(np.uint8, copy=False)


def _frame_id(path: Path) -> str:
    match = re.search(r"(IMG_\d+)", path.name, re.IGNORECASE)
    if match is None:
        raise ValueError(f"capture ID not found in {path.name}")
    return match.group(1).upper()


def _evenly_spaced(items: Sequence[Path], count: int) -> list[Path]:
    if count <= 0:
        return []
    if len(items) <= count:
        return list(items)
    indices = np.rint(np.linspace(0, len(items) - 1, count)).astype(int)
    return [items[int(index)] for index in indices]


def _raw_green_index(raw_root: Path, date: str) -> dict[str, Path]:
    result: dict[str, Path] = {}
    green_dir = raw_root / date / "Green"
    for path in sorted(green_dir.glob("*")):
        if path.is_file() and path.suffix.lower() in {".tif", ".tiff"}:
            result[_frame_id(path)] = path
    return result


def _gps_for_paths(paths: Iterable[Path]) -> dict[str, tuple[float, float]]:
    try:
        from greenalgae.capture import read_frame_meta
    except ModuleNotFoundError:
        # Direct ``python greenalgae/learn/label_transfer.py`` execution starts with
        # greenalgae/learn on sys.path, unlike package/test execution from repo root.
        repo_root = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(repo_root))
        from greenalgae.capture import read_frame_meta

    result: dict[str, tuple[float, float]] = {}
    for path in paths:
        meta = read_frame_meta(str(path))
        result[_frame_id(path)] = (float(meta["lat"]), float(meta["lon"]))
    return result


def _gps_distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    )
    return 2.0 * 6_371_008.8 * math.asin(min(1.0, math.sqrt(value)))


def _load_green(x_path: Path) -> np.ndarray:
    x = np.load(x_path, mmap_mode="r")
    if x.ndim != 3 or x.shape[0] < 2:
        raise ValueError(f"expected (bands,H,W) array at {x_path}, got {x.shape}")
    return np.asarray(x[1])


def benchmark_dates(
    dataset_root: str | Path,
    raw_root: str | Path,
    target_dates: Sequence[str],
    *,
    reference_date: str = "20221015",
    samples_per_date: int = 14,
    gps_candidates: int = 4,
    refine_ecc: bool = True,
) -> list[dict[str, object]]:
    """Read-only GPS-nearest benchmark used before any label propagation."""
    dataset_root = Path(dataset_root)
    raw_root = Path(raw_root)
    ref_x_paths = sorted((dataset_root / reference_date).glob("IMG_*_x.npy"))
    if not ref_x_paths:
        raise FileNotFoundError(f"no reference x arrays: {dataset_root / reference_date}")
    ref_raw = _raw_green_index(raw_root, reference_date)
    ref_ids = [_frame_id(path) for path in ref_x_paths]
    missing_ref = [frame_id for frame_id in ref_ids if frame_id not in ref_raw]
    if missing_ref:
        raise FileNotFoundError(f"reference raw Green missing: {missing_ref[:5]}")
    ref_gps = _gps_for_paths(ref_raw[frame_id] for frame_id in ref_ids)

    ref_x_by_id = dict(zip(ref_ids, ref_x_paths))
    ref_feature_cache: dict[str, _Features] = {}
    rows: list[dict[str, object]] = []

    for date in target_dates:
        target_paths = sorted((dataset_root / date).glob("IMG_*_x.npy"))
        if not target_paths:
            raise FileNotFoundError(f"no target x arrays: {dataset_root / date}")
        selected = _evenly_spaced(target_paths, samples_per_date)
        target_raw = _raw_green_index(raw_root, date)
        target_ids = [_frame_id(path) for path in selected]
        missing_target = [frame_id for frame_id in target_ids if frame_id not in target_raw]
        if missing_target:
            raise FileNotFoundError(f"target raw Green missing for {date}: {missing_target}")
        target_gps = _gps_for_paths(target_raw[frame_id] for frame_id in target_ids)

        for target_path, target_id in zip(selected, target_ids):
            nearest = sorted(
                ref_ids,
                key=lambda ref_id: _gps_distance_m(target_gps[target_id], ref_gps[ref_id]),
            )[:gps_candidates]
            target_features = _extract_features(_load_green(target_path))
            attempt_rows: list[dict[str, object]] = []
            for rank, ref_id in enumerate(nearest, 1):
                if ref_id not in ref_feature_cache:
                    ref_feature_cache[ref_id] = _extract_features(
                        _load_green(ref_x_by_id[ref_id])
                    )
                registration = _register_features(
                    ref_feature_cache[ref_id],
                    target_features,
                    refine_ecc=refine_ecc,
                )
                row: dict[str, object] = {
                    "date": date,
                    "target_id": target_id,
                    "reference_id": ref_id,
                    "gps_rank": rank,
                    "gps_distance_m": round(
                        _gps_distance_m(target_gps[target_id], ref_gps[ref_id]), 3
                    ),
                    "accepted": registration is not None,
                    "inliers": registration.inliers if registration else 0,
                    "inlier_ratio": (
                        round(registration.inlier_ratio, 6) if registration else 0.0
                    ),
                    "coverage": round(registration.coverage, 6) if registration else 0.0,
                    "score": round(registration.score, 6) if registration else 0.0,
                    "ecc_correlation": (
                        round(registration.ecc_correlation, 6)
                        if registration and registration.ecc_correlation is not None
                        else ""
                    ),
                    "target_accepted": False,
                }
                attempt_rows.append(row)
            target_accepted = any(bool(row["accepted"]) for row in attempt_rows)
            for row in attempt_rows:
                row["target_accepted"] = target_accepted
            rows.extend(attempt_rows)
    return rows


CSV_FIELDS = (
    "date",
    "target_id",
    "reference_id",
    "gps_rank",
    "gps_distance_m",
    "accepted",
    "inliers",
    "inlier_ratio",
    "coverage",
    "score",
    "ecc_correlation",
    "target_accepted",
)


def write_benchmark_csv(rows: Iterable[dict[str, object]], stream: TextIO) -> None:
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


def main(argv: Sequence[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Read-only cross-date Green-band alignment benchmark")
    parser.add_argument("--dataset", type=Path, default=repo_root / "dataset")
    parser.add_argument(
        "--raw", type=Path,
        default=repo_root / "data" / "raw_kwater" / "daecheong_hoenam_2022",
    )
    parser.add_argument(
        "--dates", nargs="+",
        default=["20220819", "20220812", "20230831", "20230816", "20230814"],
    )
    parser.add_argument("--samples", type=int, default=14)
    parser.add_argument("--gps-candidates", type=int, default=4)
    parser.add_argument("--no-ecc", action="store_true")
    parser.add_argument("--output", type=Path, help="CSV path; default is stdout")
    args = parser.parse_args(argv)

    rows = benchmark_dates(
        args.dataset,
        args.raw,
        args.dates,
        samples_per_date=args.samples,
        gps_candidates=args.gps_candidates,
        refine_ecc=not args.no_ecc,
    )
    if args.output is None:
        write_benchmark_csv(rows, sys.stdout)
    else:
        with args.output.open("w", encoding="utf-8", newline="") as stream:
            write_benchmark_csv(rows, stream)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
