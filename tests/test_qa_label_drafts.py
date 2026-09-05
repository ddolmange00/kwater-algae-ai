# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from greenalgae.learn import codes
from greenalgae.learn.propagate_labels import compose_label
from greenalgae.learn.qa_label_drafts import inspect_date, qa_label_drafts


DATE = "20220819"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_frame(dataset: Path, capture_id: str, shape: tuple[int, int] = (20, 24)):
    date_dir = dataset / DATE
    date_dir.mkdir(parents=True, exist_ok=True)
    y, x_grid = np.mgrid[: shape[0], : shape[1]]
    x = np.zeros((5, *shape), np.float32)
    x[0] = 0.08 + x_grid * 0.001
    x[1] = 0.10 + y * 0.001
    x[2] = 0.20
    x[3] = 0.20  # NDCI=0 -> automatic water
    x[4] = 0.04
    valid = np.ones(shape, bool)
    np.save(date_dir / f"{capture_id}_x.npy", x)
    np.save(date_dir / f"{capture_id}_valid.npy", valid)
    return x, valid


def _draft_frame(
    dataset: Path,
    stage: Path,
    capture_id: str,
    edit: np.ndarray | None = None,
):
    x, valid = _source_frame(dataset, capture_id)
    if edit is None:
        edit = np.zeros(valid.shape, np.uint8)
    label = compose_label(x, valid, edit, 0.03)
    date_stage = stage / DATE
    date_stage.mkdir(parents=True, exist_ok=True)
    np.save(date_stage / f"{capture_id}_edit.npy", edit)
    np.save(date_stage / f"{capture_id}_label.npy", label)
    return edit, label


class QaLabelDraftsTest(unittest.TestCase):
    def test_nonfinite_source_is_a_hard_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset, stage = root / "dataset", root / "stage"
            _draft_frame(dataset, stage, "IMG_0001")
            x_path = dataset / DATE / "IMG_0001_x.npy"
            x = np.load(x_path)
            x[0, 0, 0] = np.inf
            np.save(x_path, x)
            result = inspect_date(dataset, stage, DATE)
            self.assertFalse(result["ok"])
            self.assertIn("x_nonfinite", {issue["kind"] for issue in result["issues"]})

    def test_inspect_flags_count_shape_dtype_codes_and_composition(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset, stage = root / "dataset", root / "stage"

            _, label1 = _draft_frame(dataset, stage, "IMG_0001")
            label1[0, 0] = codes.LABEL_ALGAE
            np.save(stage / DATE / "IMG_0001_label.npy", label1)

            _draft_frame(dataset, stage, "IMG_0002")
            np.save(stage / DATE / "IMG_0002_edit.npy", np.zeros((20, 24), np.int16))
            np.save(stage / DATE / "IMG_0002_label.npy", np.zeros((19, 24), np.uint8))

            _, label3 = _draft_frame(dataset, stage, "IMG_0003")
            label3[1, 1] = 99
            np.save(stage / DATE / "IMG_0003_label.npy", label3)

            _source_frame(dataset, "IMG_0004")  # staging pair intentionally absent
            np.save(stage / DATE / "IMG_9999_edit.npy", np.zeros((20, 24), np.uint8))

            result = inspect_date(dataset, stage, DATE)
            kinds = {issue["kind"] for issue in result["issues"]}
            self.assertFalse(result["ok"])
            self.assertEqual(result["counts"]["expected"], 4)
            self.assertEqual(result["counts"]["staged_edit"], 4)
            self.assertEqual(result["counts"]["staged_label"], 3)
            self.assertTrue(
                {
                    "composition_mismatch",
                    "edit_dtype",
                    "label_shape",
                    "label_codes",
                    "missing_edit",
                    "missing_label",
                    "extra_edit",
                }.issubset(kinds)
            )

    def test_outliers_are_in_contact_sheet_and_inputs_remain_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset, stage, report_dir = root / "dataset", root / "stage", root / "report"
            for number in range(1, 8):
                capture_id = f"IMG_{number:04d}"
                edit = np.zeros((20, 24), np.uint8)
                if number == 4:
                    edit[:15] = codes.EDIT_LAND
                _draft_frame(dataset, stage, capture_id, edit)

            input_paths = sorted(dataset.rglob("*.npy")) + sorted(stage.rglob("*.npy"))
            before = {str(path): _sha256(path) for path in input_paths}
            before_names = sorted(str(path) for path in dataset.rglob("*")) + sorted(
                str(path) for path in stage.rglob("*")
            )
            report = qa_label_drafts(
                dataset,
                stage,
                [DATE],
                report_dir,
                evenly_spaced=3,
                panel_width=80,
            )
            after = {str(path): _sha256(path) for path in input_paths}

            self.assertTrue(report["ok"])
            self.assertTrue(report["has_outliers"])
            date_result = report["dates"][DATE]
            self.assertIn("IMG_0004", date_result["outlier_captures"])
            self.assertIn("IMG_0004", date_result["contact_sheet_captures"])
            self.assertTrue(
                any(
                    flag.startswith("spatial_land")
                    for flag in next(
                        frame["flags"]
                        for frame in date_result["frames"]
                        if frame["capture"] == "IMG_0004"
                    )
                )
            )
            self.assertTrue(
                any(
                    flag.startswith("temporal_land")
                    for frame in date_result["frames"]
                    for flag in frame["flags"]
                )
            )
            self.assertEqual(before, after)
            self.assertEqual(
                before_names,
                sorted(str(path) for path in dataset.rglob("*"))
                + sorted(str(path) for path in stage.rglob("*")),
            )
            sheet = report_dir / f"{DATE}_contact_sheet.png"
            self.assertTrue(sheet.exists())
            self.assertIsNotNone(cv2.imdecode(np.fromfile(sheet, np.uint8), cv2.IMREAD_COLOR))
            payload = json.loads((report_dir / "qa_label_drafts.json").read_text(encoding="utf-8"))
            self.assertTrue(payload["ok"])

    def test_report_directory_must_be_outside_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset, stage = root / "dataset", root / "stage"
            _draft_frame(dataset, stage, "IMG_0001")
            with self.assertRaisesRegex(ValueError, "dataset"):
                qa_label_drafts(dataset, stage, [DATE], dataset / "qa")
            with self.assertRaisesRegex(ValueError, "staging"):
                qa_label_drafts(dataset, stage, [DATE], stage / "qa")

    def test_staging_threshold_wins_and_source_meta_only_warns(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset, stage, report_dir = root / "dataset", root / "stage", root / "report"
            _draft_frame(dataset, stage, "IMG_0001")  # composed at +0.03
            (dataset / DATE / "_meta.json").write_text(
                json.dumps({"brush": {"threshold": -0.03}}), encoding="utf-8"
            )
            stage.mkdir(parents=True, exist_ok=True)
            (stage / "manifest.json").write_text(
                json.dumps({"threshold": 0.03}), encoding="utf-8"
            )

            report = qa_label_drafts(dataset, stage, [DATE], report_dir, evenly_spaced=1)
            date_result = report["dates"][DATE]
            self.assertTrue(report["ok"])
            self.assertEqual(report["threshold"], 0.03)
            self.assertEqual(report["threshold_source"], "staging_manifest")
            self.assertFalse(
                any(issue["kind"] == "composition_mismatch" for issue in date_result["issues"])
            )
            self.assertEqual(
                [warning["kind"] for warning in date_result["warnings"]],
                ["source_meta_threshold_mismatch"],
            )

            (stage / "manifest.json").write_text(
                json.dumps({"threshold": -0.03}), encoding="utf-8"
            )
            explicit = qa_label_drafts(
                dataset,
                stage,
                [DATE],
                root / "report_explicit",
                threshold=0.03,
                evenly_spaced=1,
            )
            self.assertTrue(explicit["ok"])
            self.assertEqual(explicit["threshold"], 0.03)
            self.assertEqual(explicit["threshold_source"], "argument")


if __name__ == "__main__":
    unittest.main()
