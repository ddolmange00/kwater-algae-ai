# -*- coding: utf-8 -*-
"""저장된 라벨을 NDCI + edit 계약으로 재합성해 검사한다.

이 모듈은 검증 대상 디렉터리를 절대 수정하지 않는다. 웹 라벨러의 저장 경로와
동일하게 ``webapp._ndci`` → ``codes.apply_edit`` → invalid 255 순서로 예상 라벨을
만들고, 저장된 ``label.npy``와 화소 단위로 비교한다.

사용 예::

    python -m greenalgae.learn.validate_labels dataset/20221015 --threshold 0.03
    python greenalgae/learn/validate_labels.py dataset/20221015 --thresh 0.03
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import sys
from typing import Any, Iterable

import numpy as np

# 파일 경로로 직접 실행해도 저장소 루트의 greenalgae 패키지를 찾는다.
if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae.learn import codes  # noqa: E402
from greenalgae.learn.webapp import _ndci  # noqa: E402


KINDS = ("x", "valid", "edit", "label")
LEGAL_EDIT = {codes.EDIT_AUTO, *codes.EDIT2LABEL.keys()}
LEGAL_LABEL = {*codes.CLASSES, codes.IGNORE}


def _meta(date_dir: Path) -> dict[str, Any]:
    try:
        with (date_dir / "_meta.json").open(encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _frame_names(date_dir: Path) -> list[str]:
    """네 필수 산출물 중 하나라도 있는 프레임의 합집합."""
    frames: set[str] = set()
    for kind in KINDS:
        suffix = f"_{kind}.npy"
        for path in date_dir.glob(f"IMG_*{suffix}"):
            frames.add(path.name[: -len(suffix)])
    return sorted(frames)


def _as_json_scalar(value: Any) -> int | float | str | bool:
    value = value.item() if isinstance(value, np.generic) else value
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _value_counts(array: np.ndarray) -> Counter[str]:
    values, counts = np.unique(array, return_counts=True)
    return Counter(
        {str(_as_json_scalar(value)): int(count) for value, count in zip(values, counts)}
    )


def _unknown_values(array: np.ndarray, legal: Iterable[int]) -> list[int | float | str | bool]:
    values = np.unique(array)
    unknown = values[~np.isin(values, list(legal))]
    return [_as_json_scalar(value) for value in unknown]


def _dtype_error(frame: str, kind: str, array: np.ndarray) -> dict[str, Any] | None:
    expected: str
    if kind == "x":
        ok = array.dtype in (np.dtype(np.float16), np.dtype(np.float32))
        expected = "float16 or float32"
    elif kind == "valid":
        ok = array.dtype == np.dtype(bool)
        expected = "bool"
    else:
        ok = array.dtype == np.dtype(np.uint8)
        expected = "uint8"
    if ok:
        return None
    return {"frame": frame, "array": kind, "expected": expected, "actual": str(array.dtype)}


def _shape_errors(frame: str, arrays: dict[str, np.ndarray]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    x = arrays.get("x")
    expected_hw: tuple[int, int] | None = None
    if x is not None:
        if x.ndim == 3 and x.shape[0] == 5:
            expected_hw = (int(x.shape[1]), int(x.shape[2]))
        else:
            errors.append(
                {
                    "frame": frame,
                    "array": "x",
                    "expected": "(5, H, W)",
                    "actual": list(x.shape),
                }
            )

    for kind in ("valid", "edit", "label"):
        array = arrays.get(kind)
        if array is None:
            continue
        if array.ndim != 2:
            expected: Any = list(expected_hw) if expected_hw is not None else "(H, W)"
            errors.append(
                {
                    "frame": frame,
                    "array": kind,
                    "expected": expected,
                    "actual": list(array.shape),
                }
            )
        elif expected_hw is not None and tuple(array.shape) != expected_hw:
            errors.append(
                {
                    "frame": frame,
                    "array": kind,
                    "expected": list(expected_hw),
                    "actual": list(array.shape),
                }
            )
    return errors


def validate_date(date_dir: str | os.PathLike[str], threshold: float) -> dict[str, Any]:
    """촬영일 전체를 읽기 전용으로 검사해 JSON 직렬화 가능한 결과를 반환한다.

    프레임마다 ``x/valid/edit/label`` 네 파일이 모두 있고 dtype/shape가 계약과 맞을
    때만 재합성 비교를 수행한다. 손상된 프레임도 예외로 전체 검사를 중단하지 않고
    ``missing_files``, ``load_errors``, ``dtype``, ``shape``에 모아 반환한다.
    """
    root = Path(date_dir).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"촬영일 디렉터리가 없다: {root}")
    threshold = float(threshold)
    if not math.isfinite(threshold):
        raise ValueError("threshold는 유한한 실수여야 한다")

    meta = _meta(root)
    schema = codes.schema_of(str(root))
    schema_ok = schema == codes.SCHEMA
    raw_meta_threshold = meta.get("brush", {}).get("threshold") if isinstance(meta.get("brush"), dict) else None
    try:
        meta_threshold = float(raw_meta_threshold)
        if not math.isfinite(meta_threshold):
            meta_threshold = None
    except (TypeError, ValueError):
        meta_threshold = None
    threshold_matches_meta = (
        None if meta_threshold is None else math.isclose(meta_threshold, threshold, rel_tol=0.0, abs_tol=1e-12)
    )

    frames = _frame_names(root)
    file_counts = {
        kind: sum(1 for _ in root.glob(f"IMG_*_{kind}.npy")) for kind in KINDS
    }
    missing_files: dict[str, list[str]] = {}
    load_errors: list[dict[str, str]] = []
    dtype_errors: list[dict[str, Any]] = []
    shape_errors: list[dict[str, Any]] = []
    unknown_by_frame: dict[str, dict[str, list[Any]]] = {}
    unknown_edit: set[Any] = set()
    unknown_label: set[Any] = set()
    edit_counts: Counter[str] = Counter()
    label_counts: Counter[str] = Counter()
    mismatch_by_frame: dict[str, int] = {}
    complete_frames = 0
    total_pixels = valid_pixels = invalid_pixels = 0

    for frame in frames:
        paths = {kind: root / f"{frame}_{kind}.npy" for kind in KINDS}
        missing = [kind for kind in KINDS if not paths[kind].is_file()]
        if missing:
            missing_files[frame] = missing

        arrays: dict[str, np.ndarray] = {}
        for kind, path in paths.items():
            if kind in missing:
                continue
            try:
                arrays[kind] = np.load(path, mmap_mode="r", allow_pickle=False)
            except (OSError, ValueError) as exc:
                load_errors.append({"frame": frame, "array": kind, "error": str(exc)})

        frame_dtype_errors: list[dict[str, Any]] = []
        for kind, array in arrays.items():
            error = _dtype_error(frame, kind, array)
            if error is not None:
                frame_dtype_errors.append(error)
        dtype_errors.extend(frame_dtype_errors)

        frame_shape_errors = _shape_errors(frame, arrays)
        shape_errors.extend(frame_shape_errors)

        edit = arrays.get("edit")
        if edit is not None:
            edit_counts.update(_value_counts(edit))
            values = _unknown_values(edit, LEGAL_EDIT)
            if values:
                unknown_edit.update(values)
                unknown_by_frame.setdefault(frame, {})["edit"] = values

        label = arrays.get("label")
        if label is not None:
            label_counts.update(_value_counts(label))
            values = _unknown_values(label, LEGAL_LABEL)
            if values:
                unknown_label.update(values)
                unknown_by_frame.setdefault(frame, {})["label"] = values

        x = arrays.get("x")
        valid = arrays.get("valid")
        if x is not None and x.ndim == 3 and x.shape[0] == 5:
            total_pixels += int(x.shape[1] * x.shape[2])
        if valid is not None and valid.ndim == 2:
            valid_bool = np.asarray(valid, dtype=bool)
            valid_pixels += int(np.count_nonzero(valid_bool))
            invalid_pixels += int(valid_bool.size - np.count_nonzero(valid_bool))

        structurally_complete = (
            not missing
            and len(arrays) == len(KINDS)
            and not frame_dtype_errors
            and not frame_shape_errors
        )
        if not structurally_complete:
            continue
        complete_frames += 1

        # save_capture와 동일한 자료형·순서: x float32 → NDCI 임계 → edit → invalid 255.
        expected = (_ndci(np.asarray(x, dtype=np.float32)) > threshold).astype(np.uint8)
        codes.apply_edit(expected, np.asarray(edit))
        expected[~np.asarray(valid, dtype=bool)] = codes.IGNORE
        mismatch_pixels = int(np.count_nonzero(expected != np.asarray(label)))
        if mismatch_pixels:
            mismatch_by_frame[frame] = mismatch_pixels

    meta_captures = meta.get("captures")
    capture_count_matches_meta = (
        len(frames) == meta_captures if isinstance(meta_captures, int) else None
    )
    mismatch_pixels = int(sum(mismatch_by_frame.values()))
    unknown_values = {
        "edit": sorted(unknown_edit, key=lambda value: (str(type(value)), str(value))),
        "label": sorted(unknown_label, key=lambda value: (str(type(value)), str(value))),
    }
    counts = {
        "frames": len(frames),
        "complete_frames": complete_frames,
        "files": file_counts,
        "pixels": total_pixels,
        "valid_pixels": valid_pixels,
        "invalid_pixels": invalid_pixels,
        "mismatch_frames": len(mismatch_by_frame),
        "mismatch_pixels": mismatch_pixels,
        "edit_values": dict(sorted(edit_counts.items(), key=lambda item: item[0])),
        "label_values": dict(sorted(label_counts.items(), key=lambda item: item[0])),
    }
    integrity_ok = not (
        missing_files
        or load_errors
        or dtype_errors
        or shape_errors
        or unknown_edit
        or unknown_label
    )
    metadata_ok = schema_ok and threshold_matches_meta is not False and capture_count_matches_meta is not False
    ok = integrity_ok and metadata_ok and mismatch_pixels == 0

    return {
        "ok": ok,
        "date_dir": str(root),
        "threshold": threshold,
        "meta_threshold": meta_threshold,
        "threshold_matches_meta": threshold_matches_meta,
        "schema": schema,
        "expected_schema": codes.SCHEMA,
        "schema_ok": schema_ok,
        "meta_captures": meta_captures if isinstance(meta_captures, int) else None,
        "capture_count_matches_meta": capture_count_matches_meta,
        "mismatch_frames": list(mismatch_by_frame),
        "mismatch_by_frame": mismatch_by_frame,
        "mismatch_pixels": mismatch_pixels,
        "unknown_values": unknown_values,
        "unknown_by_frame": unknown_by_frame,
        "missing_files": missing_files,
        "load_errors": load_errors,
        "dtype": {"ok": not dtype_errors, "errors": dtype_errors},
        "shape": {"ok": not shape_errors, "errors": shape_errors},
        "counts": counts,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="x/valid/edit에서 label을 재합성해 저장 라벨의 무결성을 읽기 전용 검사"
    )
    parser.add_argument("date_dir", help="검사할 dataset/<촬영일> 디렉터리")
    parser.add_argument(
        "--threshold",
        "--thresh",
        dest="threshold",
        type=float,
        required=True,
        help="NDCI 녹조 임계값 (예: 0.03)",
    )
    args = parser.parse_args(argv)
    try:
        result = validate_date(args.date_dir, args.threshold)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
