import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "analysis"))

import add_new_model as subject
import build_baseline24


class GeoAlignmentTest(unittest.TestCase):
    @staticmethod
    def _tif(path, data, transform):
        path.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(
            path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1],
            count=1, dtype="float32", crs="EPSG:4326", transform=transform,
        ) as ds:
            ds.write(np.asarray(data, np.float32), 1)

    def test_geotiff_is_reprojected_to_reference_bounds(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            date = "20220831"
            raw = root / "raw"
            ref = raw / date / "Analysis" / "All.tif"
            src = root / "prediction.tif"
            self._tif(ref, np.zeros((4, 4)), from_origin(0, 4, 1, 1))
            self._tif(src, np.array([[1, 2], [3, 4]]), from_origin(0, 4, 2, 2))
            old_raw = subject.RAW
            subject.RAW = str(raw)
            try:
                aligned, info = subject.align_raster(str(src), date, 4, 4)
            finally:
                subject.RAW = old_raw
            np.testing.assert_array_equal(
                aligned,
                np.array([[1, 1, 2, 2], [1, 1, 2, 2],
                          [3, 3, 4, 4], [3, 3, 4, 4]], np.float32),
            )
            self.assertEqual(info["방법"], "GeoTIFF 좌표 재투영")
            self.assertEqual(info["유효비율%"], 100.0)

    def test_png_is_marked_as_coordinate_unverified(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.png"
            Image.fromarray(np.array([[0, 255]], np.uint8)).save(p)
            aligned, info = subject.align_raster(str(p), "20220831", 2, 2)
            self.assertEqual(aligned.shape, (2, 2))
            self.assertIn("좌표 미확인", info["방법"])


class BaselineCompletenessTest(unittest.TestCase):
    def test_missing_continuous_layer_is_not_complete(self):
        with tempfile.TemporaryDirectory() as td:
            old_out = build_baseline24.OUT
            build_baseline24.OUT = td
            try:
                d = Path(td) / "20220831"
                d.mkdir()
                for name in ("rgb.png", "water.png", "m2.png"):
                    (d / name).write_bytes(b"x")
                (d / "honam.f16").write_bytes(b"\0" * 8)
                meta = {"격자": [2, 2], "레이어": {"chla": None}}
                self.assertFalse(build_baseline24.complete("20220831", meta))
                (d / "ndci.f16").write_bytes(b"\0" * 8)
                self.assertTrue(build_baseline24.complete("20220831", meta))
            finally:
                build_baseline24.OUT = old_out


if __name__ == "__main__":
    unittest.main()
