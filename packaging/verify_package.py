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
MODEL = ROOT / "runs" / "unet2" / "best.pt"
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
        fail("runs/unet2/best.pt is missing")
    pts = [p for p in ROOT.rglob("*.pt") if ".venv" not in p.parts]
    if len(pts) != 1 or pts[0].resolve() != ALLOWED_MODEL:
        fail("exactly one model is required: " + ", ".join(str(p.relative_to(ROOT)) for p in pts))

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
