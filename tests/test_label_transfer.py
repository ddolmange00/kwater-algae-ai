from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from greenalgae.learn.label_transfer import (
    MAX_SCALE,
    MIN_COVERAGE,
    MIN_INLIER_RATIO,
    MIN_INLIERS,
    Registration,
    homography_is_sane,
    register_pair,
    registration_is_valid,
    warp_edit,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def _textured_image(shape: tuple[int, int] = (440, 600)) -> np.ndarray:
    rng = np.random.default_rng(271828)
    image = rng.normal(110.0, 28.0, shape).astype(np.float32)
    for _ in range(100):
        center = (int(rng.integers(10, shape[1] - 10)), int(rng.integers(10, shape[0] - 10)))
        radius = int(rng.integers(3, 14))
        cv2.circle(image, center, radius, float(rng.integers(20, 235)), -1)
    return cv2.GaussianBlur(image, (3, 3), 0.7)


def _registration(homography: np.ndarray | None = None) -> Registration:
    return Registration(
        homography=np.eye(3) if homography is None else homography,
        inliers=MIN_INLIERS,
        inlier_ratio=MIN_INLIER_RATIO,
        coverage=MIN_COVERAGE,
        score=0.1,
        matches=MIN_INLIERS,
    )


def test_synthetic_transform_is_recovered() -> None:
    ref = _textured_image()
    height, width = ref.shape
    affine = cv2.getRotationMatrix2D((width / 2, height / 2), 3.0, 1.04)
    affine[:, 2] += np.array([18.0, -11.0])
    expected = np.vstack([affine, [0.0, 0.0, 1.0]])
    target = cv2.warpPerspective(ref, expected, (width, height))

    registration = register_pair(ref, target)

    assert registration is not None
    assert registration.inliers >= MIN_INLIERS
    assert registration.inlier_ratio >= MIN_INLIER_RATIO
    assert registration.coverage >= MIN_COVERAGE
    corners = np.array([[[0.0, 0.0]], [[width - 1.0, 0.0]],
                        [[width - 1.0, height - 1.0]], [[0.0, height - 1.0]]], np.float32)
    expected_corners = cv2.perspectiveTransform(corners, expected)
    actual_corners = cv2.perspectiveTransform(corners, registration.homography)
    assert np.max(np.linalg.norm(expected_corners - actual_corners, axis=2)) < 3.0


def test_metric_thresholds_are_strictly_enforced() -> None:
    shape = (440, 600)
    valid = _registration()
    assert registration_is_valid(valid, shape, shape)
    assert not registration_is_valid(replace(valid, inliers=MIN_INLIERS - 1), shape, shape)
    assert not registration_is_valid(
        replace(valid, inlier_ratio=MIN_INLIER_RATIO - 1e-6), shape, shape
    )
    assert not registration_is_valid(
        replace(valid, coverage=MIN_COVERAGE - 1e-6), shape, shape
    )


def test_folded_and_out_of_range_homographies_are_rejected() -> None:
    shape = (440, 600)
    folded = np.array([[1.0, -1.36, 0.0], [0.0, -1.0, 439.0], [0.0, -0.004, 1.0]])
    too_small = np.diag([0.399, 0.399, 1.0])
    too_large = np.diag([MAX_SCALE + 0.01, MAX_SCALE + 0.01, 1.0])
    assert not homography_is_sane(folded, shape, shape)
    assert not homography_is_sane(too_small, shape, shape)
    assert not homography_is_sane(too_large, shape, shape)


def test_ecc_is_not_called_before_sift_registration_is_valid() -> None:
    blank = np.zeros((200, 300), dtype=np.float32)
    with patch("greenalgae.learn.label_transfer.cv2.findTransformECC") as ecc:
        assert register_pair(blank, blank) is None
    ecc.assert_not_called()


def test_warp_edit_uses_nearest_neighbor_and_uint8() -> None:
    edit = np.zeros((8, 8), dtype=np.uint8)
    edit[2:5, 1:4] = 5
    homography = np.array([[1.0, 0.0, 2.0], [0.0, 1.0, 1.0], [0.0, 0.0, 1.0]])

    warped = warp_edit(edit, _registration(homography), (10, 11))

    expected = np.zeros((10, 11), dtype=np.uint8)
    expected[3:6, 3:6] = 5
    assert warped.dtype == np.uint8
    np.testing.assert_array_equal(warped, expected)


def test_registration_does_not_mutate_the_input_homography() -> None:
    homography = np.eye(3)
    registration = _registration(homography)

    assert homography.flags.writeable
    assert not registration.homography.flags.writeable


def test_neighboring_20221015_frames_register() -> None:
    date_dir = REPO_ROOT / "dataset" / "20221015"
    ref_path = date_dir / "IMG_0100_x.npy"
    target_path = date_dir / "IMG_0101_x.npy"
    if not (ref_path.is_file() and target_path.is_file()):
        # 이 검사는 **이웃한 두 프레임**을 요구한다. 지금 저장소의 20221015 은 stride 를
        # 두고 전처리돼(0000·0005·0009…) 0100·0101 이 함께 있지 않다. 자료가 없다고
        # 실패로 찍으면 붉은 신호가 상시로 남아 진짜 회귀를 가린다 — 없으면 건너뛴다.
        # 다시 켜려면 20221015 을 stride 1 로 전처리하면 된다.
        import pytest
        pytest.skip("20221015 이웃 프레임(IMG_0100·0101)이 없다 — stride 1 전처리 필요")
    ref = np.load(ref_path, mmap_mode="r")[1]
    target = np.load(target_path, mmap_mode="r")[1]

    registration = register_pair(ref, target)

    assert registration is not None
    assert registration.inliers >= MIN_INLIERS
    assert registration.inlier_ratio >= MIN_INLIER_RATIO
    assert registration.coverage >= MIN_COVERAGE
