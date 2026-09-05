# -*- coding: utf-8 -*-
"""20221015 수동 라벨에서 다른 촬영일의 자동 초안을 만드는 공통 함수.

이 모듈은 파일을 훑거나 곧바로 운영 데이터에 쓰지 않는다. 정합·모델 추론 결과를
하나의 ``edit.npy`` 로 합치고, NDCI 임계값으로 ``label.npy`` 를 재현하는 순수 함수와
명시적인 staging 저장 함수만 제공한다. 실제 날짜 단위 실행기는 정합/모델 평가가
끝난 뒤 이 계약 위에 얹는다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from greenalgae.learn import codes
from greenalgae.learn.ai_prefill import border_ring, clean_land
from greenalgae.learn.relabel import ndci


DEFAULT_THRESHOLD = 0.03


def compose_label(
    x: np.ndarray,
    valid: np.ndarray,
    edit: np.ndarray,
    threshold: float = DEFAULT_THRESHOLD,
) -> np.ndarray:
    """웹 라벨러 저장식과 동일하게 edit + NDCI로 최종 라벨을 만든다."""
    if x.ndim != 3 or x.shape[0] < 4:
        raise ValueError(f"x는 (5,H,W)여야 함: {x.shape}")
    if not np.all(np.isfinite(x)):
        raise ValueError("x에 NaN/inf가 있어 라벨 합성 중단")
    shape = x.shape[-2:]
    valid = np.asarray(valid, dtype=bool)
    edit = np.asarray(edit, dtype=np.uint8)
    if valid.shape != shape or edit.shape != shape:
        raise ValueError(f"shape 불일치: x={shape}, valid={valid.shape}, edit={edit.shape}")

    label = (ndci(x) > float(threshold)).astype(np.uint8)
    codes.apply_edit(label, edit)
    label[~valid] = codes.IGNORE
    return codes.check(label, edit=edit, valid=valid)


def fuse_land_probability(
    model_probability: np.ndarray,
    atlas_probability: np.ndarray | None = None,
    *,
    model_weight: float = 0.65,
    atlas_weight: float = 0.35,
) -> np.ndarray:
    """모델과 정합 atlas의 육지 확률을 합친다.

    atlas가 정합되지 않은 화소는 NaN으로 받으며 해당 화소는 모델만 사용한다.
    이 규칙 덕분에 homography가 화면 일부만 덮어도 0으로 오해하지 않는다.
    """
    model = np.asarray(model_probability, dtype=np.float32)
    if model.ndim != 2:
        raise ValueError(f"육지 모델 확률은 2차원이어야 함: {model.shape}")
    if model_weight <= 0 or atlas_weight < 0:
        raise ValueError("가중치는 model>0, atlas>=0 이어야 함")
    model = np.clip(model, 0.0, 1.0)
    if atlas_probability is None or atlas_weight == 0:
        return model

    atlas = np.asarray(atlas_probability, dtype=np.float32)
    if atlas.shape != model.shape:
        raise ValueError(f"atlas shape 불일치: {atlas.shape} != {model.shape}")
    has_atlas = np.isfinite(atlas)
    atlas_clipped = np.clip(np.nan_to_num(atlas, nan=0.0), 0.0, 1.0)
    numerator = model_weight * model + atlas_weight * atlas_clipped * has_atlas
    denominator = model_weight + atlas_weight * has_atlas
    return (numerator / denominator).astype(np.float32)


def build_edit(
    valid: np.ndarray,
    land_probability: np.ndarray,
    shadow_probability: np.ndarray,
    *,
    land_threshold: float = 0.58,
    shadow_threshold: float = 0.62,
    land_uncertain: tuple[float, float] = (0.42, 0.58),
    shadow_uncertain: tuple[float, float] = (0.45, 0.62),
    boundary_radius: int = 10,
    min_land_area: int = 200,
) -> tuple[np.ndarray, dict[str, int]]:
    """육지·그림자 확률을 편집 마스크로 바꾸고 애매한 곳은 X로 격리한다.

    우선순위는 ``육지/그림자 < 경계·불확실·무효(X)`` 이다. 물/녹조는 칠하지
    않아 NDCI 임계값이 결정하게 둔다.
    """
    valid = np.asarray(valid, dtype=bool)
    land_p = np.asarray(land_probability, dtype=np.float32)
    shadow_p = np.asarray(shadow_probability, dtype=np.float32)
    if valid.ndim != 2 or land_p.shape != valid.shape or shadow_p.shape != valid.shape:
        raise ValueError(
            f"shape 불일치: valid={valid.shape}, land={land_p.shape}, shadow={shadow_p.shape}"
        )
    for name, value in (("land_threshold", land_threshold), ("shadow_threshold", shadow_threshold)):
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"{name}은 0~1이어야 함: {value}")

    land_p = np.clip(land_p, 0.0, 1.0)
    shadow_p = np.clip(shadow_p, 0.0, 1.0)
    land_raw = valid & (land_p >= land_threshold)
    shadow_raw = valid & (shadow_p >= shadow_threshold)
    overlap = land_raw & shadow_raw
    if overlap.any():
        # 독립 one-vs-rest 임계가 동시에 통과하면 보정 시 사용한 계약대로
        # 임계값을 얼마나 더 넘었는지(margin)가 큰 클래스를 택한다.
        land_wins = (land_p - land_threshold) >= (shadow_p - shadow_threshold)
        land_raw[overlap] = land_wins[overlap]
        shadow_raw[overlap] = ~land_wins[overlap]
    land = clean_land(land_raw, min_area=min_land_area)
    land &= valid
    shadow = shadow_raw & ~land

    land_lo, land_hi = land_uncertain
    shadow_lo, shadow_hi = shadow_uncertain
    uncertain_land = valid & ~shadow & (land_p >= land_lo) & (land_p < land_hi)
    uncertain_shadow = valid & ~land & (shadow_p >= shadow_lo) & (shadow_p < shadow_hi)
    boundary = valid & border_ring(land, int(boundary_radius))
    ignored = ~valid | boundary | uncertain_land | uncertain_shadow

    edit = np.full(valid.shape, codes.EDIT_AUTO, dtype=np.uint8)
    edit[land] = codes.EDIT_LAND
    edit[shadow] = codes.EDIT_SHADOW
    edit[ignored] = codes.EDIT_IGNORE
    diagnostics = {
        "pixels": int(edit.size),
        "valid": int(valid.sum()),
        "land": int((edit == codes.EDIT_LAND).sum()),
        "shadow": int((edit == codes.EDIT_SHADOW).sum()),
        "ignore": int((edit == codes.EDIT_IGNORE).sum()),
        "auto": int((edit == codes.EDIT_AUTO).sum()),
    }
    return edit, diagnostics


def stage_capture(
    stage_date_dir: str | Path,
    capture_id: str,
    edit: np.ndarray,
    label: np.ndarray,
    diagnostics: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """운영 날짜 폴더와 분리된 staging에 한 캡처 결과를 저장한다."""
    if not capture_id.startswith("IMG_"):
        raise ValueError(f"capture_id 형식 오류: {capture_id}")
    edit = np.asarray(edit, dtype=np.uint8)
    label = np.asarray(label, dtype=np.uint8)
    if edit.ndim != 2 or label.shape != edit.shape:
        raise ValueError(f"edit/label shape 불일치: {edit.shape}, {label.shape}")

    stage = Path(stage_date_dir)
    stage.mkdir(parents=True, exist_ok=True)
    edit_path = stage / f"{capture_id}_edit.npy"
    label_path = stage / f"{capture_id}_label.npy"
    np.save(edit_path, edit)
    np.save(label_path, label)
    if diagnostics is not None:
        metrics_path = stage / f"{capture_id}_metrics.json"
        metrics_path.write_text(
            json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return edit_path, label_path
