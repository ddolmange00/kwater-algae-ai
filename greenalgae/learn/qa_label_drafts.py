# -*- coding: utf-8 -*-
"""Staging 라벨 초안을 읽기 전용으로 검수한다.

운영 ``dataset/<date>`` 안의 ``x``/``valid`` 을 기준으로 staging의
``edit``/``label`` 개수·shape·dtype·코드·합성식을 검증한다. 또한 프레임별
육지·그림자·제외 비율과 인접 프레임 변화량을 median/MAD로 검사하고,
이상치+균등 표본을 RGB/편집/라벨 3패널 접촉시트로 남긴다.

쓰기는 명시적으로 받은 ``report_dir`` 안에만 한다. dataset과 staging은 수정하지
않는다.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Iterable, Sequence

import cv2
import numpy as np

from greenalgae.learn import codes
from greenalgae.learn.propagate_labels import DEFAULT_THRESHOLD, compose_label


DATE_RE = re.compile(r"^\d{8}$")
EDIT_CODES = {
    codes.EDIT_AUTO,
    codes.EDIT_WATER,
    codes.EDIT_ALGAE,
    codes.EDIT_IGNORE,
    codes.EDIT_LAND,
    codes.EDIT_SHADOW,
}
LABEL_CODES = {*codes.CLASSES, codes.IGNORE}
METRICS = ("land", "shadow", "ignore")

EDIT_COLORS = {
    codes.EDIT_WATER: (40, 145, 245),
    codes.EDIT_ALGAE: (30, 220, 70),
    codes.EDIT_IGNORE: (230, 65, 210),
    codes.EDIT_LAND: (230, 155, 45),
    codes.EDIT_SHADOW: (130, 80, 205),
}
LABEL_COLORS = {
    codes.LABEL_WATER: (40, 145, 245),
    codes.LABEL_ALGAE: (30, 220, 70),
    codes.LABEL_LAND: (230, 155, 45),
    codes.LABEL_SHADOW: (130, 80, 205),
    codes.IGNORE: (145, 145, 145),
}


def _capture_id(path: Path, suffix: str) -> str:
    if not path.name.endswith(suffix):
        raise ValueError(f"파일명 suffix 불일치: {path.name}, {suffix}")
    return path.name[: -len(suffix)]


def _index(directory: Path, suffix: str) -> dict[str, Path]:
    return {
        _capture_id(path, suffix): path
        for path in sorted(directory.glob(f"IMG_*{suffix}"))
    }


def _source_meta_threshold(date_dir: Path) -> float | None:
    path = date_dir / "_meta.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        value = payload.get("brush", {}).get("threshold")
        parsed = float(value) if value is not None else None
        return parsed if parsed is not None and np.isfinite(parsed) else None
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _stage_manifest_threshold(stage_root: Path) -> float | None:
    """staging 생성기가 기록한 임계값. source meta와 섞지 않는다."""
    path = stage_root / "manifest.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        value = payload.get("threshold")
        parsed = float(value) if value is not None else None
        return parsed if parsed is not None and np.isfinite(parsed) else None
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _issue(kind: str, capture: str | None, message: str, **detail: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"kind": kind, "message": message}
    if capture is not None:
        item["capture"] = capture
    item.update(detail)
    return item


def _robust_flags(
    values: np.ndarray, z_limit: float
) -> tuple[np.ndarray, dict[str, float | None]]:
    """median/MAD 기반 이상치. MAD=0이면 중앙값과 다른 값만 잡는다."""
    values = np.asarray(values, dtype=np.float64)
    finite = np.isfinite(values)
    flags = np.zeros(values.shape, dtype=bool)
    if int(finite.sum()) < 3:
        return flags, {"median": None, "mad": None, "scaled_mad": None}
    sample = values[finite]
    median = float(np.median(sample))
    mad = float(np.median(np.abs(sample - median)))
    scaled = 1.4826 * mad
    if scaled <= np.finfo(np.float64).eps:
        tolerance = max(1e-12, abs(median) * 1e-9)
        flags[finite] = np.abs(sample - median) > tolerance
    else:
        flags[finite] = np.abs(sample - median) / scaled > float(z_limit)
    return flags, {"median": median, "mad": mad, "scaled_mad": scaled}


def detect_fraction_outliers(
    frames: list[dict[str, Any]], z_limit: float = 4.5
) -> dict[str, Any]:
    """프레임 면적 비율(공간) + 인접 변화량(순서) 이상치를 표시한다."""
    if not np.isfinite(z_limit) or z_limit <= 0:
        raise ValueError(f"z_limit은 양수여야 함: {z_limit}")
    diagnostics: dict[str, Any] = {}
    if not frames:
        return diagnostics
    for frame in frames:
        frame.setdefault("flags", [])

    for metric in METRICS:
        values = np.asarray([frame["fractions"][metric] for frame in frames], np.float64)
        spatial, spatial_stats = _robust_flags(values, z_limit)
        spatial_ids: list[str] = []
        for index in np.flatnonzero(spatial):
            frame = frames[int(index)]
            frame["flags"].append(f"spatial_{metric}")
            spatial_ids.append(frame["capture"])

        deltas = np.abs(np.diff(values))
        temporal_flags, temporal_stats = _robust_flags(deltas, z_limit)
        transitions: list[dict[str, Any]] = []
        for delta_index in np.flatnonzero(temporal_flags):
            previous = frames[int(delta_index)]
            current = frames[int(delta_index) + 1]
            current["flags"].append(f"temporal_{metric}")
            transitions.append(
                {
                    "from": previous["capture"],
                    "to": current["capture"],
                    "delta": float(deltas[int(delta_index)]),
                }
            )
        diagnostics[metric] = {
            "spatial": {**spatial_stats, "captures": spatial_ids},
            "temporal": {**temporal_stats, "transitions": transitions},
        }

    for frame in frames:
        frame["flags"] = sorted(set(frame["flags"]))
    return diagnostics


def select_representatives(
    capture_ids: Sequence[str], outlier_ids: Iterable[str], evenly_spaced: int = 8
) -> list[str]:
    """이상치는 모두 보존하고 전체 구간의 균등 표본을 합친다."""
    ids = list(capture_ids)
    if not ids:
        return []
    id_set = set(ids)
    selected = {capture_id for capture_id in outlier_ids if capture_id in id_set}
    count = min(max(int(evenly_spaced), 0), len(ids))
    if count:
        for index in np.linspace(0, len(ids) - 1, count, dtype=int):
            selected.add(ids[int(index)])
    return [capture_id for capture_id in ids if capture_id in selected]


def _rgb_of(x: np.ndarray, valid: np.ndarray) -> np.ndarray:
    if x.ndim != 3 or x.shape[0] < 3:
        raise ValueError(f"RGB 변환 불가 x shape: {x.shape}")
    valid = np.asarray(valid, dtype=bool)
    channels: list[np.ndarray] = []
    for band in (x[2], x[1], x[0]):
        finite_valid = valid & np.isfinite(band)
        sample = band[finite_valid]
        if sample.size:
            lo, hi = np.percentile(sample, (2.0, 98.0))
        else:
            lo, hi = 0.0, 1.0
        normalized = np.clip((band.astype(np.float32) - lo) / max(float(hi - lo), 1e-6), 0, 1)
        channels.append(np.nan_to_num(normalized, nan=0.0, posinf=1.0, neginf=0.0))
    rgb = np.stack(channels, axis=-1)
    rgb[~valid] *= 0.25
    return (rgb * 255.0 + 0.5).astype(np.uint8)


def _overlay(base: np.ndarray, mask: np.ndarray, colors: dict[int, tuple[int, int, int]]) -> np.ndarray:
    result = base.astype(np.float32).copy()
    alpha = 0.48
    for value, rgb in colors.items():
        selected = mask == value
        if np.any(selected):
            result[selected] = (1.0 - alpha) * result[selected] + alpha * np.asarray(rgb)
    return np.clip(result, 0, 255).astype(np.uint8)


def _panel(image_rgb: np.ndarray, width: int, title: str) -> np.ndarray:
    image_height = max(1, int(round(width * 0.75)))
    scale = min(width / image_rgb.shape[1], image_height / image_rgb.shape[0])
    resized_width = max(1, int(round(image_rgb.shape[1] * scale)))
    resized_height = max(1, int(round(image_rgb.shape[0] * scale)))
    resized = cv2.resize(
        image_rgb, (resized_width, resized_height), interpolation=cv2.INTER_AREA
    )
    image = np.full((image_height, width, 3), 18, np.uint8)
    top = (image_height - resized_height) // 2
    left = (width - resized_width) // 2
    image[top : top + resized_height, left : left + resized_width] = resized
    bar = np.full((28, width, 3), 247, np.uint8)
    cv2.putText(bar, title, (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (20, 20, 20), 1, cv2.LINE_AA)
    return np.concatenate([bar, image], axis=0)


def render_contact_sheet(
    dataset_date_dir: Path,
    stage_date_dir: Path,
    capture_ids: Sequence[str],
    frame_by_id: dict[str, dict[str, Any]],
    output_path: Path,
    *,
    panel_width: int = 260,
    entries_per_row: int = 2,
) -> None:
    """RGB/edit/label 세 패널을 프레임 단위로 엮어 접촉시트로 저장한다."""
    entries: list[np.ndarray] = []
    for capture_id in capture_ids:
        stem = dataset_date_dir / capture_id
        x_path = Path(str(stem) + "_x.npy")
        valid_path = Path(str(stem) + "_valid.npy")
        edit_path = stage_date_dir / f"{capture_id}_edit.npy"
        label_path = stage_date_dir / f"{capture_id}_label.npy"
        if not all(path.exists() for path in (x_path, valid_path, edit_path, label_path)):
            continue
        try:
            x = np.load(x_path, mmap_mode="r")
            valid = np.load(valid_path, mmap_mode="r")
            edit = np.load(edit_path, mmap_mode="r")
            label = np.load(label_path, mmap_mode="r")
            shape = x.shape[-2:]
            if valid.shape != shape or edit.shape != shape or label.shape != shape:
                continue
            base = _rgb_of(x, valid)
            flags = ",".join(frame_by_id.get(capture_id, {}).get("flags", [])) or "sample"
            triple = np.concatenate(
                [
                    _panel(base, panel_width, f"{capture_id} RGB"),
                    _panel(_overlay(base, edit, EDIT_COLORS), panel_width, "edit overlay"),
                    _panel(_overlay(base, label, LABEL_COLORS), panel_width, f"label | {flags}"),
                ],
                axis=1,
            )
            entries.append(triple)
        except (OSError, ValueError):
            continue

    if not entries:
        return
    per_row = max(1, int(entries_per_row))
    tile_h, tile_w = entries[0].shape[:2]
    rows: list[np.ndarray] = []
    for start in range(0, len(entries), per_row):
        row_items = entries[start : start + per_row]
        while len(row_items) < per_row:
            row_items.append(np.full((tile_h, tile_w, 3), 235, np.uint8))
        rows.append(np.concatenate(row_items, axis=1))
    sheet_rgb = np.concatenate(rows, axis=0)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(".png", cv2.cvtColor(sheet_rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise OSError(f"접촉시트 인코딩 실패: {output_path}")
    encoded.tofile(str(output_path))


def inspect_date(
    dataset_root: Path,
    stage_root: Path,
    date: str,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    z_limit: float = 4.5,
) -> dict[str, Any]:
    if not DATE_RE.fullmatch(date):
        raise ValueError(f"날짜는 YYYYMMDD 형식이어야 함: {date}")
    source = dataset_root / date
    stage = stage_root / date
    x_index = _index(source, "_x.npy")
    valid_index = _index(source, "_valid.npy")
    edit_index = _index(stage, "_edit.npy")
    label_index = _index(stage, "_label.npy")
    expected_ids = set(x_index)
    issues: list[dict[str, Any]] = []

    for capture_id in sorted(expected_ids - set(valid_index)):
        issues.append(_issue("missing_valid", capture_id, "source valid.npy 누락"))
    for kind, actual in (("edit", set(edit_index)), ("label", set(label_index))):
        for capture_id in sorted(expected_ids - actual):
            issues.append(_issue(f"missing_{kind}", capture_id, f"staging {kind}.npy 누락"))
        for capture_id in sorted(actual - expected_ids):
            issues.append(_issue(f"extra_{kind}", capture_id, f"source x.npy 없는 staging {kind}.npy"))

    # staging 초안은 생성 시 전달한 임계값으로 재현한다. source meta는
    # 과거 라벨러의 전역 상태일 수 있어 SSOT가 아니다.
    date_threshold = float(threshold)
    if not np.isfinite(date_threshold):
        raise ValueError(f"threshold는 유한한 숫자여야 함: {date_threshold}")
    warnings: list[dict[str, Any]] = []
    source_threshold = _source_meta_threshold(source)
    if source_threshold is not None and not np.isclose(source_threshold, date_threshold, atol=1e-9):
        warnings.append(
            _issue(
                "source_meta_threshold_mismatch",
                None,
                f"source meta {source_threshold:+.4f} != staging QA {date_threshold:+.4f}",
                source_threshold=source_threshold,
                qa_threshold=date_threshold,
            )
        )
    frames: list[dict[str, Any]] = []
    common = sorted(expected_ids & set(valid_index) & set(edit_index) & set(label_index))
    for capture_id in common:
        x_path = x_index[capture_id]
        valid_path = valid_index[capture_id]
        edit_path = edit_index[capture_id]
        label_path = label_index[capture_id]
        try:
            x = np.load(x_path, mmap_mode="r")
            valid = np.load(valid_path, mmap_mode="r")
            edit = np.load(edit_path, mmap_mode="r")
            label = np.load(label_path, mmap_mode="r")
        except (OSError, ValueError) as exc:
            issues.append(_issue("load_error", capture_id, f"npy 로드 실패: {exc}"))
            continue

        expected_shape = (
            x.shape[-2:]
            if x.ndim == 3 and x.shape[0] >= 4 and all(size > 0 for size in x.shape[-2:])
            else None
        )
        if expected_shape is None:
            issues.append(_issue("x_shape", capture_id, f"x shape 오류: {x.shape}"))
            continue
        nonfinite = int(np.count_nonzero(~np.isfinite(x)))
        if nonfinite:
            issues.append(
                _issue("x_nonfinite", capture_id, f"source x 비유한값 {nonfinite}px", pixels=nonfinite)
            )
        if valid.dtype != np.bool_:
            issues.append(_issue("valid_dtype", capture_id, f"valid dtype {valid.dtype} != bool"))
        shape_ok = True
        for name, array in (("valid", valid), ("edit", edit), ("label", label)):
            if array.shape != expected_shape:
                issues.append(
                    _issue(
                        f"{name}_shape",
                        capture_id,
                        f"{name} shape {array.shape} != {expected_shape}",
                    )
                )
                shape_ok = False
        if edit.dtype != np.uint8:
            issues.append(_issue("edit_dtype", capture_id, f"edit dtype {edit.dtype} != uint8"))
        if label.dtype != np.uint8:
            issues.append(_issue("label_dtype", capture_id, f"label dtype {label.dtype} != uint8"))
        if not shape_ok:
            continue
        expected_valid = (np.min(x, axis=0) > 0) & np.all(np.isfinite(x), axis=0)
        valid_mismatch = int(np.count_nonzero(np.asarray(valid, bool) != expected_valid))
        if valid_mismatch:
            issues.append(
                _issue(
                    "valid_mismatch",
                    capture_id,
                    f"source valid과 x 유효성 불일치 {valid_mismatch}px",
                    pixels=valid_mismatch,
                )
            )

        edit_values = set(np.unique(edit).tolist())
        label_values = set(np.unique(label).tolist())
        bad_edit = sorted(edit_values - EDIT_CODES)
        bad_label = sorted(label_values - LABEL_CODES)
        if bad_edit:
            issues.append(_issue("edit_codes", capture_id, f"모르는 edit 코드: {bad_edit}", values=bad_edit))
        if bad_label:
            issues.append(_issue("label_codes", capture_id, f"모르는 label 코드: {bad_label}", values=bad_label))

        if edit.dtype == np.uint8 and label.dtype == np.uint8 and not bad_edit and not bad_label:
            try:
                expected_label = compose_label(x, valid, edit, date_threshold)
                mismatch = int(np.count_nonzero(label != expected_label))
                if mismatch:
                    issues.append(
                        _issue(
                            "composition_mismatch",
                            capture_id,
                            f"합성식 불일치 {mismatch}px",
                            pixels=mismatch,
                        )
                    )
            except (TypeError, ValueError) as exc:
                issues.append(_issue("composition_error", capture_id, str(exc)))

        pixels = int(label.size)
        frames.append(
            {
                "capture": capture_id,
                "pixels": pixels,
                "fractions": {
                    "land": float(np.count_nonzero(label == codes.LABEL_LAND) / pixels),
                    "shadow": float(np.count_nonzero(label == codes.LABEL_SHADOW) / pixels),
                    "ignore": float(np.count_nonzero(label == codes.IGNORE) / pixels),
                },
                "flags": [],
            }
        )

    outlier_stats = detect_fraction_outliers(frames, z_limit=z_limit)
    aggregate = {
        metric: float(
            sum(frame["fractions"][metric] * frame["pixels"] for frame in frames)
            / max(sum(frame["pixels"] for frame in frames), 1)
        )
        for metric in METRICS
    }
    # within-date MAD는 날짜 전체가 같은 방식으로 망가지면 감지하지 못한다. 물을 찍는
    # 대청호 라벨링에서 날짜 전체의 98% 이상이 단일 보정 클래스가 되는 경우는 게시를
    # 막고 사람이 확인한다. 실제 +inf 오염은 land 99.9166%였다.
    semantic_limits = {"land": 0.98, "shadow": 0.80, "ignore": 0.80}
    for metric, limit in semantic_limits.items():
        if aggregate[metric] > limit:
            issues.append(
                _issue(
                    f"aggregate_{metric}_extreme",
                    None,
                    f"날짜 전체 {metric} 비율 {aggregate[metric]:.4%} > {limit:.0%}",
                    fraction=aggregate[metric],
                    limit=limit,
                )
            )
    structural_ok = not issues and bool(expected_ids)
    return {
        "date": date,
        "ok": structural_ok,
        "threshold": date_threshold,
        "counts": {
            "expected": len(expected_ids),
            "source_valid": len(valid_index),
            "staged_edit": len(edit_index),
            "staged_label": len(label_index),
            "fully_inspected": len(frames),
        },
        "issues": issues,
        "warnings": warnings,
        "frames": frames,
        "outlier_stats": outlier_stats,
        "aggregate_fractions": aggregate,
        "semantic_limits": semantic_limits,
        "outlier_captures": sorted(
            frame["capture"] for frame in frames if frame.get("flags")
        ),
    }


def qa_label_drafts(
    dataset_root: Path,
    stage_root: Path,
    dates: Sequence[str],
    report_dir: Path,
    *,
    threshold: float | None = None,
    z_limit: float = 4.5,
    evenly_spaced: int = 8,
    panel_width: int = 260,
) -> dict[str, Any]:
    """전체 QA를 수행하고 report_dir에 JSON과 접촉시트만 쓴다."""
    dataset_root = Path(dataset_root)
    stage_root = Path(stage_root)
    report_dir = Path(report_dir)
    dataset_resolved = dataset_root.resolve()
    stage_resolved = stage_root.resolve()
    report_resolved = report_dir.resolve()
    if report_resolved == dataset_resolved or report_resolved.is_relative_to(dataset_resolved):
        raise ValueError("report_dir는 dataset 밖이어야 함")
    if report_resolved == stage_resolved or report_resolved.is_relative_to(stage_resolved):
        raise ValueError("report_dir는 staging 밖이어야 함")
    if panel_width <= 0:
        raise ValueError(f"panel_width는 양수여야 함: {panel_width}")
    if evenly_spaced < 0:
        raise ValueError(f"evenly_spaced는 0 이상이어야 함: {evenly_spaced}")
    report_dir.mkdir(parents=True, exist_ok=True)
    manifest_threshold = _stage_manifest_threshold(stage_root)
    if threshold is not None:
        qa_threshold = float(threshold)
        threshold_source = "argument"
    elif manifest_threshold is not None:
        qa_threshold = manifest_threshold
        threshold_source = "staging_manifest"
    else:
        qa_threshold = DEFAULT_THRESHOLD
        threshold_source = "default"
    date_results: dict[str, Any] = {}
    sheets: dict[str, str] = {}
    for date in dates:
        result = inspect_date(
            dataset_root,
            stage_root,
            date,
            threshold=qa_threshold,
            z_limit=z_limit,
        )
        date_results[date] = result
        frame_by_id = {frame["capture"]: frame for frame in result["frames"]}
        selected = select_representatives(
            [frame["capture"] for frame in result["frames"]],
            result["outlier_captures"],
            evenly_spaced=evenly_spaced,
        )
        result["contact_sheet_captures"] = selected
        sheet_path = report_dir / f"{date}_contact_sheet.png"
        render_contact_sheet(
            dataset_root / date,
            stage_root / date,
            selected,
            frame_by_id,
            sheet_path,
            panel_width=panel_width,
        )
        if sheet_path.exists():
            sheets[date] = str(sheet_path)

    report = {
        "ok": bool(date_results) and all(result["ok"] for result in date_results.values()),
        "has_outliers": any(result["outlier_captures"] for result in date_results.values()),
        "dataset_root": str(dataset_root),
        "stage_root": str(stage_root),
        "report_dir": str(report_dir),
        "threshold": qa_threshold,
        "threshold_source": threshold_source,
        "dates": date_results,
        "contact_sheets": sheets,
        "outlier_rule": {
            "z_limit": float(z_limit),
            "scale": "1.4826 * MAD",
            "spatial": "per-frame class fraction within each date",
            "temporal": "absolute fraction delta between adjacent capture IDs",
        },
    }
    (report_dir / "qa_label_drafts.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="staging 라벨 초안 read-only QA")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--dates", nargs="+", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="생략 시 staging manifest threshold, 그것도 없으면 +0.03",
    )
    parser.add_argument("--z-limit", type=float, default=4.5)
    parser.add_argument("--evenly-spaced", type=int, default=8)
    parser.add_argument("--panel-width", type=int, default=260)
    args = parser.parse_args(argv)
    report = qa_label_drafts(
        args.dataset,
        args.stage,
        args.dates,
        args.report,
        threshold=args.threshold,
        z_limit=args.z_limit,
        evenly_spaced=args.evenly_spaced,
        panel_width=args.panel_width,
    )
    print(
        json.dumps(
            {
                "ok": report["ok"],
                "has_outliers": report["has_outliers"],
                "report": str(args.report / "qa_label_drafts.json"),
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
