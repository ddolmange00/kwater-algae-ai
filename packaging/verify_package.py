#!/usr/bin/env python3
"""Verify that a demo package is portable and contains no operational samples."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _active_model() -> Path:
    """배포에 든 모델 하나 — 이름을 박지 않고 `runs/active.txt` 가 가리키는 것을 본다.

    예전에는 `runs/unet2/best.pt` 를 박아 뒀는데, 그 2-클래스 모델이 없어지면서
    검사가 통째로 실패했다. 걸린 모델이 바뀔 때마다 여기도 같이 고쳐야 하는 구조였다.
    """
    p = ROOT / "runs" / "active.txt"
    if p.is_file():
        raw = p.read_text(encoding="utf-8").strip()
        if raw:
            m = Path(raw)
            if not m.is_absolute():
                m = ROOT / raw
            return m
    return ROOT / "runs" / "best.pt"          # 없으면 아래에서 「없음」으로 걸린다


MODEL = _active_model()
ALLOWED_MODEL = MODEL.resolve()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fail(msg: str) -> None:
    print(f"[FAIL] {msg}")
    raise SystemExit(1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--installed", action="store_true")
    a = ap.parse_args()

    if not MODEL.is_file():
        fail("걸린 모델이 없습니다 (runs/active.txt → %s)"
             % MODEL.relative_to(ROOT) if MODEL.is_relative_to(ROOT) else MODEL)
    # 모델은 여럿이어도 된다 — 다만 **runs 아래에만** 있어야 한다. 학습 중간 산출물이나
    # 데이터셋에 딸린 체크포인트가 섞여 들어가는 것을 막는 것이 이 검사의 목적이다.
    pts = [p for p in ROOT.rglob("*.pt") if ".venv" not in p.parts]
    stray = [p for p in pts if "runs" not in p.relative_to(ROOT).parts[:1]]
    if stray:
        fail("runs 밖의 모델이 들어 있습니다: "
             + ", ".join(str(p.relative_to(ROOT)) for p in stray))
    if not pts:
        fail("모델이 하나도 없습니다")
    if ALLOWED_MODEL not in {p.resolve() for p in pts}:
        fail("걸린 모델이 안 들어 있습니다: %s" % MODEL)

    forbidden_dirs = ("dataset", "dataset_all", "dataset_pending", "dataset_archive")
    bad_dirs = [p for p in ROOT.iterdir() if p.is_dir() and p.name.lower() in forbidden_dirs]
    if bad_dirs:
        fail("training dataset included: " + ", ".join(p.name for p in bad_dirs))

    runtime_data = ROOT / "greenalgae" / "data"
    bad_data = []
    if runtime_data.exists():
        bad_data = [p for p in runtime_data.rglob("*") if p.is_file() and p.stat().st_size]
    if bad_data:
        fail("runtime/sample data included: " + ", ".join(str(p.relative_to(ROOT)) for p in bad_data[:10]))

    members = ROOT / "greenalgae" / "data" / "ai" / "members"
    if members.exists() and any(members.iterdir()):
        fail("members directory must be empty")

    region_file = ROOT / "config" / "regions.json"
    try:
        cfg = json.loads(region_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"invalid config/regions.json: {exc}")
    for region in cfg.get("regions", []):
        if region.get("algae"):
            fail("region config contains sample algae records")
        for key in ("raw", "sfm", "out", "data", "fixed"):
            value = str(region.get(key) or "")
            if value and (os.path.isabs(value) or ":\\" in value):
                fail(f"region config contains absolute path: {key}={value}")
        for value in region.get("dataset") or []:
            if os.path.isabs(str(value)) or ":\\" in str(value):
                fail(f"region config contains absolute dataset path: {value}")

    if a.installed:
        required = ("torch", "numpy", "PIL", "rasterio", "cv2", "pyproj", "tifffile", "imagecodecs", "scipy", "matplotlib")
        for name in required:
            __import__(name)
        import torch
        try:
            torch.load(MODEL, map_location="cpu", weights_only=False)
        except TypeError:
            torch.load(MODEL, map_location="cpu")
        print(f"[OK] Python {sys.version.split()[0]}, torch {torch.__version__}, CPU model load")

    result = {"model": str(MODEL.relative_to(ROOT)), "bytes": MODEL.stat().st_size, "sha256": sha256(MODEL)}
    print("[OK] " + json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
