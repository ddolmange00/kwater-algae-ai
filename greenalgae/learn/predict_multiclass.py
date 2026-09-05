# -*- coding: utf-8 -*-
"""승인된 다클래스 체크포인트로 날짜별 softmax 확률 캐시를 만든다.

    python greenalgae/learn/predict_multiclass.py \
      --checkpoint runs/label4_20221015/best.pt --data dataset \
      --dates 20230814 20230816 \
      --out runs/label4_20221015/predictions \
      --decision runs/label4_20221015/decision.json \
      --expected-count 20230814=204 20230816=204 --overwrite

날짜의 모든 ``_x.npy``를 먼저 검사하므로 하나라도 NaN/inf이면 그 날짜 출력은
전혀 건드리지 않는다. 완성된 날짜 staging 디렉터리만 최종 경로로 교체한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import torch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from greenalgae.detect.model import get_model


CLASSES = ("water", "algae", "land", "shadow")


def sha256_file(path: Path, chunk_size: int = 8 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def source_files(data_root: Path, date: str) -> List[Path]:
    return sorted((data_root / date).glob("IMG_*_x.npy"))


def validate_sources(files: Sequence[Path], expected_count: Optional[int] = None,
                     expected_shape: Optional[Tuple[int, int, int]] = (5, 880, 1200)) -> dict:
    """날짜 전체 입력을 읽어 shape와 finite 불변식을 검증한다."""
    if not files:
        raise ValueError("입력 _x.npy가 없다")
    if expected_count is not None and len(files) != expected_count:
        raise ValueError(f"입력 수가 다르다: {len(files)} != {expected_count}")

    combined = hashlib.sha256()
    shapes = set()
    dtypes = set()
    for path in files:
        x = np.load(path, mmap_mode="r", allow_pickle=False)
        shape = tuple(int(v) for v in x.shape)
        shapes.add(shape)
        dtypes.add(str(x.dtype))
        if expected_shape is not None and shape != expected_shape:
            raise ValueError(f"입력 shape 오류: {path} {shape} != {expected_shape}")
        bad = int((~np.isfinite(x)).sum())
        if bad:
            raise ValueError(f"입력 비유한값: {path} nonfinite={bad}/{x.size}")
        combined.update(path.name.encode("utf-8"))
        combined.update(bytes.fromhex(sha256_file(path)))

    return {
        "checked_count": len(files),
        "nonfinite_value_count": 0,
        "usable": True,
        "shapes": [list(v) for v in sorted(shapes)],
        "dtypes": sorted(dtypes),
        "combined_sha256": combined.hexdigest(),
    }


def validate_probability(prob: np.ndarray, shape: Tuple[int, int, int]) -> dict:
    if prob.shape != shape:
        raise ValueError(f"확률 shape 오류: {prob.shape} != {shape}")
    if prob.dtype != np.float16:
        raise ValueError(f"확률 dtype 오류: {prob.dtype} != float16")
    if not np.isfinite(prob).all():
        raise ValueError("확률에 NaN/inf가 있다")
    lo, hi = float(prob.min()), float(prob.max())
    if lo < 0.0 or hi > 1.0:
        raise ValueError(f"확률 범위 오류: [{lo}, {hi}]")
    max_sum_error = float(np.abs(prob.astype(np.float32).sum(0) - 1.0).max())
    if max_sum_error > 0.002:
        raise ValueError(f"softmax 합 오류: max |sum-1|={max_sum_error}")
    return {"min": lo, "max": hi, "max_sum_error": max_sum_error}


def parse_expected(values: Iterable[str]) -> Dict[str, int]:
    out = {}
    for value in values:
        try:
            date, count = value.split("=", 1)
            out[date] = int(count)
        except Exception as e:
            raise argparse.ArgumentTypeError(
                f"--expected-count는 DATE=COUNT 형식이어야 한다: {value}") from e
    return out


def _safe_remove_cache_dir(path: Path, output_root: Path) -> None:
    resolved = path.resolve()
    root = output_root.resolve()
    if resolved.parent != root or not path.name.startswith("."):
        raise RuntimeError(f"임시 캐시 경로만 지울 수 있다: {resolved}")
    shutil.rmtree(resolved)


def _publish_date(staging: Path, target: Path, output_root: Path,
                  overwrite: bool) -> None:
    if not target.exists():
        os.replace(staging, target)
        return
    if not overwrite:
        raise FileExistsError(f"출력이 이미 있다: {target} (--overwrite 필요)")

    backup = output_root / f".{target.name}.old.{uuid.uuid4().hex}"
    os.replace(target, backup)
    try:
        os.replace(staging, target)
    except Exception:
        os.replace(backup, target)
        raise
    _safe_remove_cache_dir(backup, output_root)


def predict_date(model, device: str, amp_dtype: torch.dtype,
                 mean: np.ndarray, std: np.ndarray, files: Sequence[Path],
                 output_root: Path, date: str, checkpoint: Path,
                 checkpoint_hash: str, decision: dict, source_validation: dict,
                 overwrite: bool = False) -> Path:
    staging = output_root / f".{date}.staging.{uuid.uuid4().hex}"
    target = output_root / date
    staging.mkdir(parents=True, exist_ok=False)
    outputs = []
    prob_shape = None
    max_sum_error = 0.0
    try:
        with torch.no_grad():
            for i, path in enumerate(files, 1):
                x = np.asarray(np.load(path, mmap_mode="r", allow_pickle=False), np.float32)
                # validate_sources가 날짜 전체를 먼저 통과했으므로 조용한 치환은 하지 않는다.
                tx = torch.from_numpy(np.ascontiguousarray((x - mean) / std))[None].to(device)
                with torch.autocast(device, dtype=amp_dtype, enabled=(device == "cuda")):
                    prob = torch.softmax(model(tx).float(), 1)[0].half().cpu().numpy()
                expected = (4, x.shape[1], x.shape[2])
                check = validate_probability(prob, expected)
                max_sum_error = max(max_sum_error, check["max_sum_error"])
                prob_shape = expected
                name = path.name[:-len("_x.npy")] + "_prob.npy"
                tmp = staging / (name + ".tmp.npy")
                final = staging / name
                np.save(tmp, prob, allow_pickle=False)
                os.replace(tmp, final)
                outputs.append(name)
                if i % 25 == 0 or i == len(files):
                    print(f"{date} {i}/{len(files)}", flush=True)

        manifest = {
            "date": date,
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "producer": "greenalgae/learn/predict_multiclass.py",
            "checkpoint": os.path.relpath(checkpoint, staging),
            "checkpoint_sha256": checkpoint_hash,
            "count": len(outputs),
            "shape": list(prob_shape),
            "dtype": "float16",
            "layout": "C,H,W",
            "classes": list(CLASSES),
            "softmax": {"enabled": True, "max_sum_error": max_sum_error},
            "decision": decision,
            "source_validation": source_validation,
            "files": outputs,
        }
        with (staging / "manifest.json").open("w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        _publish_date(staging, target, output_root, overwrite)
    except Exception:
        if staging.exists():
            _safe_remove_cache_dir(staging, output_root)
        raise
    return target


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True, type=Path)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--dates", nargs="+", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--decision", required=True, type=Path)
    ap.add_argument("--expected-count", nargs="*", default=[])
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args()

    expected = parse_expected(a.expected_count)
    checkpoint = a.checkpoint.resolve()
    output_root = a.out.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    with a.decision.open(encoding="utf-8") as f:
        decision_doc = json.load(f)
    checkpoint_hash = sha256_file(checkpoint)
    if decision_doc.get("checkpoint_sha256") != checkpoint_hash:
        raise SystemExit("decision.json의 체크포인트 SHA-256이 실제 파일과 다르다")

    ck = torch.load(checkpoint, map_location="cpu", weights_only=False)
    if ck.get("out_ch") != 4 or ck.get("classes") != 4 or not ck.get("accepted"):
        raise SystemExit("승인된 4클래스 체크포인트가 아니다")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = get_model(ck["arch"], 5, ck["base"], out_ch=4)
    model.load_state_dict(ck["model"])
    model.to(device).eval()
    amp_dtype = (torch.bfloat16 if device == "cuda" and torch.cuda.is_bf16_supported()
                 else torch.float16)
    mean = np.asarray(ck["mean"], np.float32).reshape(5, 1, 1)
    std = np.maximum(np.asarray(ck["std"], np.float32), 1e-6).reshape(5, 1, 1)

    # 어느 날짜도 쓰기 전에 요청된 모든 날짜의 입력을 먼저 검증한다.
    checked = {}
    for date in a.dates:
        files = source_files(a.data, date)
        checked[date] = (files, validate_sources(files, expected.get(date)))
        print(f"{date} source finite 검증 통과: {len(files)}장", flush=True)

    for date in a.dates:
        files, source_validation = checked[date]
        predict_date(model, device, amp_dtype, mean, std, files, output_root, date,
                     checkpoint, checkpoint_hash, decision_doc["decision"],
                     source_validation, overwrite=a.overwrite)
    print(f"완료: {sum(len(v[0]) for v in checked.values())}장 → {output_root}")


if __name__ == "__main__":
    main()
