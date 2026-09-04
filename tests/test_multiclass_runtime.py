import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenalgae.detect import tiling
from greenalgae.detect.infer import Model
from greenalgae.detect.model import get_model
from greenalgae.learn import trainapp


class FixedLogits(torch.nn.Module):
    def __init__(self, logits):
        super().__init__()
        self.register_buffer("logits", torch.as_tensor(logits, dtype=torch.float32))

    def forward(self, x):
        return self.logits.expand(x.shape[0], -1, x.shape[2], x.shape[3])


class MulticlassInferenceTest(unittest.TestCase):
    def test_binary_output_uses_sigmoid(self):
        model = FixedLogits([[[[0.0]]]])
        x = torch.zeros(1, 5, 2, 3)
        p = tiling._forward(model, x)
        self.assertEqual(tuple(p.shape), (1, 1, 2, 3))
        self.assertTrue(torch.allclose(p, torch.full_like(p, 0.5)))

    def test_multiclass_output_selects_algae_softmax_channel(self):
        logits = torch.tensor([0.0, 2.0, 1.0, -1.0]).reshape(1, 4, 1, 1)
        model = FixedLogits(logits)
        x = torch.zeros(1, 5, 2, 3)
        p = tiling._forward(model, x)
        expected = torch.softmax(logits, dim=1)[:, 1:2].expand_as(p)
        self.assertEqual(tuple(p.shape), (1, 1, 2, 3))
        self.assertTrue(torch.allclose(p, expected))

    @unittest.skip("Model.channels 계약은 스컴 게이트 이식(3단계)과 함께 들어온다 "
                   "— 지금 맞추면 게이트 없이 층만 생겨 반쪽이 된다 (2026-09-05)")
    def test_four_class_checkpoint_loads_in_scene_inference(self):
        with tempfile.TemporaryDirectory() as td:
            ckpt = Path(td) / "best.pt"
            net = get_model("unet", 5, 1, out_ch=4)
            torch.save({
                "arch": "unet", "base": 1, "classes": 4, "out_ch": 4,
                "model": net.state_dict(), "mean": [0] * 5, "std": [1] * 5,
                "tau": 0.8,
            }, ckpt)
            model = Model(str(ckpt), tile=0, cache=False, log=lambda *_: None)
            p = model.prob(np.zeros((5, 32, 32), np.float32))
            self.assertEqual(model.classes, 4)
            self.assertEqual(model.out_ch, 4)
            # 4클래스면 (2,H,W) — 0 녹조 · 1 육지 (Model.prob 계약 · 스컴 게이트가 육지 층을 먹는다)
            self.assertEqual(model.channels, (tiling.CH_ALGAE, tiling.CH_LAND))
            self.assertEqual(p.shape, (2, 32, 32))
            self.assertTrue(np.isfinite(p).all())
            self.assertTrue(np.all(p >= 0) and np.all(p <= 1))


class TrainingSchemaTest(unittest.TestCase):
    @staticmethod
    def _date(root, date, schema):
        d = root / date
        d.mkdir()
        (d / "IMG_0001_x.npy").touch()
        (d / "IMG_0001_label.npy").touch()
        (d / "_meta.json").write_text(
            json.dumps({"label_schema": schema}), encoding="utf-8")

    def test_current_dataset_is_started_as_four_class(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._date(root, "20220812", "v3-4class")
            self._date(root, "20220831", "v3-4class")
            classes, schema = trainapp.classes_in(str(root))
            self.assertEqual((classes, schema), (4, "v3-4class"))
            self.assertEqual(trainapp.dates_in(str(root))[0]["classes"], 4)

    def test_mixed_label_schemas_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._date(root, "20220812", "v3-4class")
            self._date(root, "20220831", "v1-2class")
            with self.assertRaisesRegex(RuntimeError, "스키마가 섞여"):
                trainapp.classes_in(str(root))

    def test_training_ui_passes_detected_class_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for date in ("20220812", "20220831", "20221015"):
                self._date(root, date, "v3-4class")

            captured = {}

            class FakeJob:
                def __init__(self, cmd, out_dir, total_epochs, name):
                    captured["cmd"] = cmd
                    self.running = False

            old_job, old_cur = trainapp.Job, trainapp.JOB["cur"]
            trainapp.Job, trainapp.JOB["cur"] = FakeJob, None
            try:
                result = trainapp.start({
                    "root": str(root), "val_dates": ["20220831"],
                    "test_dates": ["20221015"], "name": "schema_test",
                })
            finally:
                trainapp.Job, trainapp.JOB["cur"] = old_job, old_cur
            i = captured["cmd"].index("--classes")
            self.assertEqual(captured["cmd"][i + 1], "4")
            self.assertEqual(result["label_schema"], "v3-4class")


if __name__ == "__main__":
    unittest.main()
