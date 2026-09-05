# -*- coding: utf-8 -*-
"""정합 atlas + 4클래스 확률로 5개 날짜 라벨 초안을 staging에 생성한다.

기본 동작은 staging 쓰기뿐이다. ``--publish`` 를 명시해도 모든 캡처가 검증되고
대상 폴더에 기존 edit/label이 하나도 없을 때만 운영 날짜 폴더에 반영한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from greenalgae.learn import codes
from greenalgae.learn.label_transfer import (
    _extract_features,
    _frame_id,
    _gps_distance_m,
    _gps_for_paths,
    _load_green,
    _raw_green_index,
    _register_features,
    warp_edit,
)
from greenalgae.learn.propagate_labels import (
    DEFAULT_THRESHOLD,
    build_edit,
    compose_label,
    fuse_land_probability,
    stage_capture,
)


TARGET_DATES = ("20220819", "20220812", "20230831", "20230816", "20230814")
REFERENCE_DATE = "20221015"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _capture_id(x_path: Path) -> str:
    suffix = "_x.npy"
    if not x_path.name.endswith(suffix):
        raise ValueError(f"x 파일 이름 오류: {x_path.name}")
    return x_path.name[: -len(suffix)]


def _warp_evidence(
    reference_edit: np.ndarray,
    reference_valid: np.ndarray,
    registration: Any,
    target_shape: tuple[int, int],
) -> tuple[np.ndarray, np.ndarray]:
    """reference X/무효는 투표에서 빼고 육지와 관측 가능 영역을 각각 warp한다."""
    evidence = np.asarray(reference_valid, bool) & (
        np.asarray(reference_edit, np.uint8) != codes.EDIT_IGNORE
    )
    land = np.asarray(reference_edit, np.uint8) == codes.EDIT_LAND
    land_warped = warp_edit(land.astype(np.uint8), registration, target_shape).astype(bool)
    h, w = target_shape
    evidence_warped = cv2.warpPerspective(
        evidence.astype(np.uint8),
        registration.homography,
        (w, h),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    ).astype(bool)
    return land_warped & evidence_warped, evidence_warped


class LandAtlas:
    """GPS 후보를 Green-band로 검증하여 기준일 육지를 대상 프레임에 투표한다."""

    def __init__(
        self,
        dataset_root: Path,
        raw_root: Path,
        *,
        reference_date: str = REFERENCE_DATE,
        gps_candidates: int = 4,
        max_registrations: int = 2,
        refine_ecc: bool = True,
    ) -> None:
        self.dataset_root = Path(dataset_root)
        self.raw_root = Path(raw_root)
        self.reference_date = reference_date
        self.gps_candidates = int(gps_candidates)
        self.max_registrations = int(max_registrations)
        self.refine_ecc = bool(refine_ecc)

        ref_dir = self.dataset_root / reference_date
        ref_paths = sorted(ref_dir.glob("IMG_*_x.npy"))
        if not ref_paths:
            raise FileNotFoundError(f"기준 x.npy 없음: {ref_dir}")
        self.ref_x = {_capture_id(path): path for path in ref_paths}
        raw_index = _raw_green_index(self.raw_root, reference_date)
        missing = sorted(set(self.ref_x) - set(raw_index))
        if missing:
            raise FileNotFoundError(f"기준 raw Green 없음: {missing[:5]}")
        self.ref_raw = {capture_id: raw_index[capture_id] for capture_id in self.ref_x}
        self.ref_gps = _gps_for_paths(self.ref_raw.values())
        self.ref_features: dict[str, Any] = {}

    def target_context(self, date: str) -> tuple[dict[str, Path], dict[str, tuple[float, float]]]:
        target_paths = sorted((self.dataset_root / date).glob("IMG_*_x.npy"))
        target_x = {_capture_id(path): path for path in target_paths}
        raw_index = _raw_green_index(self.raw_root, date)
        missing = sorted(set(target_x) - set(raw_index))
        if missing:
            raise FileNotFoundError(f"{date} raw Green 없음: {missing[:5]}")
        target_raw = {capture_id: raw_index[capture_id] for capture_id in target_x}
        return target_x, _gps_for_paths(target_raw.values())

    def probability(
        self,
        target_x_path: Path,
        target_gps: tuple[float, float],
    ) -> tuple[np.ndarray, list[dict[str, Any]]]:
        target_green = _load_green(target_x_path)
        target_features = _extract_features(target_green)
        nearest = sorted(
            self.ref_x,
            key=lambda capture_id: _gps_distance_m(target_gps, self.ref_gps[capture_id]),
        )[: self.gps_candidates]
        registrations: list[tuple[str, Any]] = []
        attempts: list[dict[str, Any]] = []
        for rank, ref_id in enumerate(nearest, 1):
            if ref_id not in self.ref_features:
                self.ref_features[ref_id] = _extract_features(_load_green(self.ref_x[ref_id]))
            registration = _register_features(
                self.ref_features[ref_id], target_features, refine_ecc=self.refine_ecc
            )
            item = {
                "reference": ref_id,
                "gps_rank": rank,
                "gps_distance_m": round(_gps_distance_m(target_gps, self.ref_gps[ref_id]), 3),
                "accepted": registration is not None,
            }
            if registration is not None:
                item.update(
                    inliers=registration.inliers,
                    inlier_ratio=round(registration.inlier_ratio, 6),
                    coverage=round(registration.coverage, 6),
                    score=round(registration.score, 6),
                    ecc_correlation=(
                        round(registration.ecc_correlation, 6)
                        if registration.ecc_correlation is not None
                        else None
                    ),
                )
                registrations.append((ref_id, registration))
            attempts.append(item)

        shape = target_green.shape
        numerator = np.zeros(shape, np.float32)
        denominator = np.zeros(shape, np.float32)
        support = np.zeros(shape, np.uint8)
        selected = sorted(
            registrations, key=lambda pair: pair[1].score, reverse=True
        )[: self.max_registrations]
        for ref_id, registration in selected:
            ref_stem = self.dataset_root / self.reference_date / ref_id
            edit = np.load(str(ref_stem) + "_edit.npy", mmap_mode="r")
            valid = np.load(str(ref_stem) + "_valid.npy", mmap_mode="r")
            land, evidence = _warp_evidence(edit, valid, registration, shape)
            weight = max(float(registration.score), 0.01)
            numerator += weight * land
            denominator += weight * evidence
            support += evidence.astype(np.uint8)
        atlas = np.full(shape, np.nan, np.float32)
        # 약한 단일 정합은 score가 분자/분모에서 상쇄되어 0/1 확신처럼 보인다.
        # 서로 독립인 기준 프레임 2개가 같은 화소를 관측한 곳만 atlas 증거로 쓴다.
        np.divide(numerator, denominator, out=atlas, where=(denominator > 0) & (support >= 2))
        return atlas, attempts


def _load_decision(prob_root: Path, date: str) -> dict[str, Any]:
    decision: dict[str, Any] = {}
    for candidate in (
        prob_root / date / "manifest.json",
        prob_root / "manifest.json",
        prob_root.parent / "best.json",
        prob_root.parent / "candidate.json",
    ):
        if not candidate.exists():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(payload.get("decision"), dict):
                decision.update(payload["decision"])
        except (OSError, ValueError):
            continue
    return decision


def _validate_prediction_manifest(
    probability_root: Path,
    date: str,
    target_x: dict[str, Path],
) -> dict[str, Any]:
    prob_date = probability_root / date
    path = prob_date / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"확률 manifest 없음: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    expected_files = {f"{capture_id}_prob.npy" for capture_id in target_x}
    declared_files = set(payload.get("files") or [])
    actual_files = {item.name for item in prob_date.glob("IMG_*_prob.npy")}
    if declared_files != expected_files or actual_files != expected_files:
        raise ValueError(
            f"{date} 확률 파일 집합 불일치: expected={len(expected_files)}, "
            f"declared={len(declared_files)}, actual={len(actual_files)}"
        )
    if int(payload.get("count", -1)) != len(target_x):
        raise ValueError(f"{date} manifest count 불일치")
    if payload.get("dtype") != "float16":
        raise ValueError(f"{date} 확률 dtype 계약 오류: {payload.get('dtype')}")
    if payload.get("classes") != ["water", "algae", "land", "shadow"]:
        raise ValueError(f"{date} 확률 class 순서 오류: {payload.get('classes')}")
    softmax = payload.get("softmax")
    if not (softmax is True or (isinstance(softmax, dict) and softmax.get("enabled") is True)):
        raise ValueError(f"{date} softmax manifest 오류: {softmax}")
    source_validation = payload.get("source_validation")
    if isinstance(source_validation, dict) and source_validation.get("usable") is not True:
        raise ValueError(f"{date} source_validation.usable != true")
    checkpoint_hash = str(payload.get("checkpoint_sha256") or "")
    checkpoint_text = payload.get("checkpoint")
    if not checkpoint_hash or not checkpoint_text:
        raise ValueError(f"{date} 체크포인트 provenance 누락")
    checkpoint_path = (prob_date / str(checkpoint_text)).resolve()
    if not checkpoint_path.exists() or _sha256(checkpoint_path) != checkpoint_hash:
        raise ValueError(f"{date} 체크포인트 SHA-256 불일치")
    return payload


def generate_date(
    date: str,
    dataset_root: Path,
    probability_root: Path,
    stage_root: Path,
    atlas: LandAtlas,
    *,
    threshold: float,
    atlas_dates: set[str] | None = None,
    resume: bool = True,
) -> dict[str, Any]:
    date_dir = dataset_root / date
    stage_date = stage_root / date
    prob_date = probability_root / date
    use_atlas = date in (atlas_dates or set())
    if use_atlas:
        target_x, target_gps = atlas.target_context(date)
    else:
        paths = sorted(date_dir.glob("IMG_*_x.npy"))
        target_x = {_capture_id(path): path for path in paths}
        target_gps = {}
    prediction_manifest = _validate_prediction_manifest(probability_root, date, target_x)
    decision = _load_decision(probability_root, date)
    land_threshold = float(decision.get("land_threshold", 0.58))
    shadow_threshold = float(decision.get("shadow_threshold", 0.62))
    land_info = decision.get("land") if isinstance(decision.get("land"), dict) else {}
    shadow_info = decision.get("shadow") if isinstance(decision.get("shadow"), dict) else {}
    land_uncertain = (
        float(land_info.get("uncertainty_low", min(land_threshold, 0.42))),
        float(land_info.get("uncertainty_high", max(land_threshold, 0.58))),
    )
    shadow_uncertain = (
        float(shadow_info.get("uncertainty_low", min(shadow_threshold, 0.45))),
        float(shadow_info.get("uncertainty_high", max(shadow_threshold, 0.62))),
    )
    counts = {"captures": 0, "auto": 0, "land": 0, "shadow": 0, "ignore": 0}
    accepted_frames = 0

    for capture_id, x_path in target_x.items():
        staged_edit = stage_date / f"{capture_id}_edit.npy"
        staged_label = stage_date / f"{capture_id}_label.npy"
        metrics_path = stage_date / f"{capture_id}_metrics.json"
        if staged_edit.exists() or staged_label.exists() or metrics_path.exists():
            raise FileExistsError(
                f"기존 staging 산출물 발견: {capture_id} — stale 재사용 없이 새 stage를 사용"
            )
        else:
            probability_path = prob_date / f"{capture_id}_prob.npy"
            if not probability_path.exists():
                raise FileNotFoundError(f"확률 캐시 없음: {probability_path}")
            probability = np.load(probability_path).astype(np.float32)
            x = np.load(x_path, mmap_mode="r")
            valid = np.load(str(x_path)[: -len("_x.npy")] + "_valid.npy").astype(bool)
            if not np.all(np.isfinite(x)):
                raise ValueError(f"source x에 NaN/inf: {x_path}")
            if not np.all(np.isfinite(probability)):
                raise ValueError(f"확률에 NaN/inf: {probability_path}")
            if float(probability.min()) < -1e-4 or float(probability.max()) > 1.0001:
                raise ValueError(f"확률 범위가 [0,1] 밖: {probability_path}")
            if probability.shape != (codes.N_CLASS, *valid.shape):
                raise ValueError(
                    f"확률 shape 오류 {probability_path}: {probability.shape}, expected "
                    f"{(codes.N_CLASS, *valid.shape)}"
                )
            sums = probability.sum(axis=0)
            if float(np.max(np.abs(sums - 1.0))) > 0.02:
                raise ValueError(f"softmax 확률 무결성 오류: {probability_path}")

            if use_atlas:
                atlas_probability, attempts = atlas.probability(x_path, target_gps[capture_id])
            else:
                atlas_probability = None
                attempts = []
            land_probability = fuse_land_probability(probability[codes.LABEL_LAND], atlas_probability)
            edit, diagnostics = build_edit(
                valid,
                land_probability,
                probability[codes.LABEL_SHADOW],
                land_threshold=land_threshold,
                shadow_threshold=shadow_threshold,
                land_uncertain=land_uncertain,
                shadow_uncertain=shadow_uncertain,
            )
            label = compose_label(x, valid, edit, threshold)
            metrics = {
                "date": date,
                "capture": capture_id,
                "threshold": threshold,
                "land_threshold": land_threshold,
                "shadow_threshold": shadow_threshold,
                "land_uncertain": list(land_uncertain),
                "shadow_uncertain": list(shadow_uncertain),
                "pixels": diagnostics,
                "registrations": attempts,
            }
            stage_capture(stage_date, capture_id, edit, label, metrics)
        counts["captures"] += 1
        for key in ("auto", "land", "shadow", "ignore"):
            counts[key] += int(diagnostics[key])
        if any(bool(item.get("accepted")) for item in metrics["registrations"]):
            accepted_frames += 1

    counts["alignment_accepted_frames"] = accepted_frames
    counts["alignment_rate"] = accepted_frames / max(counts["captures"], 1)
    counts["checkpoint_sha256"] = prediction_manifest["checkpoint_sha256"]
    return counts


def validate_stage(
    stage_root: Path,
    dataset_root: Path,
    dates: Sequence[str],
    threshold: float,
) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": True, "dates": {}}
    for date in dates:
        source = dataset_root / date
        stage = stage_root / date
        x_paths = sorted(source.glob("IMG_*_x.npy"))
        errors: list[str] = []
        mismatch_pixels = 0
        expected_ids = {_capture_id(path) for path in x_paths}
        staged_label_ids = {
            path.name[: -len("_label.npy")] for path in stage.glob("IMG_*_label.npy")
        }
        staged_edit_ids = {
            path.name[: -len("_edit.npy")] for path in stage.glob("IMG_*_edit.npy")
        }
        if staged_label_ids != expected_ids:
            errors.append(
                f"label ID 집합 불일치: missing={sorted(expected_ids-staged_label_ids)[:5]}, "
                f"extra={sorted(staged_label_ids-expected_ids)[:5]}"
            )
        if staged_edit_ids != expected_ids:
            errors.append(
                f"edit ID 집합 불일치: missing={sorted(expected_ids-staged_edit_ids)[:5]}, "
                f"extra={sorted(staged_edit_ids-expected_ids)[:5]}"
            )
        for x_path in x_paths:
            capture_id = _capture_id(x_path)
            edit_path = stage / f"{capture_id}_edit.npy"
            label_path = stage / f"{capture_id}_label.npy"
            if not edit_path.exists() or not label_path.exists():
                errors.append(f"{capture_id}: staging 파일 누락")
                continue
            x = np.load(x_path, mmap_mode="r")
            valid = np.load(str(x_path)[: -len("_x.npy")] + "_valid.npy").astype(bool)
            edit = np.load(edit_path)
            label = np.load(label_path)
            if edit.dtype != np.uint8 or label.dtype != np.uint8:
                errors.append(
                    f"{capture_id}: dtype 오류 edit={edit.dtype}, label={label.dtype}"
                )
                continue
            if edit.shape != valid.shape or label.shape != valid.shape:
                errors.append(
                    f"{capture_id}: shape 오류 valid={valid.shape}, edit={edit.shape}, label={label.shape}"
                )
                continue
            bad_edit = set(np.unique(edit).tolist()) - set(codes.EDIT2LABEL) - {codes.EDIT_AUTO}
            bad_label = set(np.unique(label).tolist()) - set(codes.CLASSES) - {codes.IGNORE}
            if bad_edit or bad_label:
                errors.append(
                    f"{capture_id}: 코드 오류 edit={sorted(bad_edit)}, label={sorted(bad_label)}"
                )
                continue
            try:
                expected = compose_label(x, valid, edit, threshold)
            except Exception as exc:  # 검사 보고서에 캡처별 원인을 보존한다.
                errors.append(f"{capture_id}: {exc}")
                continue
            mismatch = int(np.count_nonzero(label != expected))
            mismatch_pixels += mismatch
            if mismatch:
                errors.append(f"{capture_id}: 합성 불일치 {mismatch}px")
        date_ok = not errors and len(x_paths) > 0
        result["dates"][date] = {
            "ok": date_ok,
            "captures": len(x_paths),
            "staged_labels": len(staged_label_ids),
            "staged_edits": len(staged_edit_ids),
            "mismatch_pixels": mismatch_pixels,
            "errors": errors,
        }
        result["ok"] = result["ok"] and date_ok
    return result


def publish_stage(
    stage_root: Path,
    dataset_root: Path,
    dates: Sequence[str],
    threshold: float,
) -> None:
    validation = validate_stage(stage_root, dataset_root, dates, threshold)
    if not validation["ok"]:
        raise RuntimeError("staging 검증 실패 — publish 중단")
    for date in dates:
        date_dir = dataset_root / date
        existing = list(date_dir.glob("IMG_*_edit.npy")) + list(date_dir.glob("IMG_*_label.npy"))
        if existing:
            raise FileExistsError(f"{date}: 기존 edit/label {len(existing)}개 — 덮어쓰기 중단")

    now = dt.datetime.now().replace(microsecond=0).isoformat()
    for date in dates:
        date_dir = dataset_root / date
        stage_date = stage_root / date
        x_paths = sorted(date_dir.glob("IMG_*_x.npy"))
        for x_path in x_paths:
            capture_id = _capture_id(x_path)
            for suffix in ("edit.npy", "label.npy"):
                source = stage_date / f"{capture_id}_{suffix}"
                temporary = date_dir / f".{capture_id}_{suffix}.tmp"
                with source.open("rb") as src, temporary.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                    dst.flush()
                    os.fsync(dst.fileno())
                os.replace(temporary, date_dir / f"{capture_id}_{suffix}")

        meta_path = date_dir / "_meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        meta.setdefault("brush", {})["threshold"] = round(float(threshold), 4)
        meta["label_schema"] = codes.SCHEMA
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        labels = {
            _capture_id(path).removeprefix("IMG_"): {"by": "AI 초안", "at": now}
            for path in x_paths
        }
        (date_dir / "_labels.json").write_text(
            json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8"
        )


def main(argv: Sequence[str] | None = None) -> int:
    repo = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="5개 날짜 라벨 초안 staging 생성")
    parser.add_argument("--dataset", type=Path, default=repo / "dataset")
    parser.add_argument(
        "--raw", type=Path, default=repo / "data" / "raw_kwater" / "daecheong_hoenam_2022"
    )
    parser.add_argument(
        "--prob-root", type=Path,
        default=repo / "runs" / "label4_20221015" / "predictions",
    )
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--dates", nargs="+", default=list(TARGET_DATES))
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--gps-candidates", type=int, default=4)
    parser.add_argument(
        "--atlas-dates", nargs="*", default=[],
        help="2개 이상 정합 합의가 확인된 날짜만 명시 (기본은 모델 단독)",
    )
    parser.add_argument("--no-ecc", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args(argv)

    atlas = LandAtlas(
        args.dataset,
        args.raw,
        gps_candidates=args.gps_candidates,
        refine_ecc=not args.no_ecc,
    )
    summary: dict[str, Any] = {
        "created_at": dt.datetime.now().replace(microsecond=0).isoformat(),
        "threshold": args.threshold,
        "reference_date": REFERENCE_DATE,
        "dates": {},
    }
    args.stage.mkdir(parents=True, exist_ok=True)
    for date in args.dates:
        summary["dates"][date] = generate_date(
            date,
            args.dataset,
            args.prob_root,
            args.stage,
            atlas,
            threshold=args.threshold,
            atlas_dates=set(args.atlas_dates),
            resume=False,
        )
        print(json.dumps({date: summary["dates"][date]}, ensure_ascii=False))
    summary["validation"] = validate_stage(args.stage, args.dataset, args.dates, args.threshold)
    summary["ok"] = bool(summary["validation"]["ok"])
    (args.stage / "manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not summary["ok"]:
        return 1
    if args.publish:
        publish_stage(args.stage, args.dataset, args.dates, args.threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
