import unittest

import numpy as np

from apps.fp_marker import run as subject


class ValidCoverageStatsTest(unittest.TestCase):
    def test_nan_model_pixels_are_excluded_from_each_denominator(self):
        old_load = subject._load
        old_marks = subject._load_marks
        old_judges = subject.judges
        old_judge_arr = subject.judge_arr
        old_cache = subject._cache
        subject._cache = {
            "shape": (2, 2),
            "water": np.ones((2, 2), bool),
            "m2": np.zeros((2, 2), bool),
            "chla": None,
            "vwater": None,
        }
        subject._load = lambda *_args, **_kwargs: None
        subject._load_marks = lambda *_args, **_kwargs: np.array(
            [[1, 1], [6, 6]], dtype=np.uint8)
        subject.judges = lambda: [{"key": "new", "이름": "새 모델", "tau": 0.5}]
        subject.judge_arr = lambda *_args, **_kwargs: np.array(
            [[np.nan, 1.0], [np.nan, 1.0]], dtype=np.float32)
        try:
            stats = subject.stats("20220831")
        finally:
            subject._load = old_load
            subject._load_marks = old_marks
            subject.judges = old_judges
            subject.judge_arr = old_judge_arr
            subject._cache = old_cache

        self.assertEqual(stats["평가화소"]["새 모델"], {"오탐": 1, "정답": 1})
        self.assertEqual(stats["오탐"]["새 모델"], 100.0)
        self.assertEqual(stats["정답률"]["새 모델"], 100.0)


if __name__ == "__main__":
    unittest.main()
