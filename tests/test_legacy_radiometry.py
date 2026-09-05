import numpy as np

from greenalgae.learn.make_algae_labels import to_reflectance
from greenalgae.reflect.radiometry import (
    SENSITIVITY_Q32,
    normalize_legacy_radiometry,
)
from greenalgae.reflect.v1 import to_reflectance as runtime_to_reflectance


def test_normal_radiometry_is_unchanged():
    assert normalize_legacy_radiometry(47.6, 0.51) == (47.6, 0.51)


def test_q32_and_centi_irradiance_are_decoded_together():
    E, sensitivity = normalize_legacy_radiometry(0.5299873948, 1794287948.693168)
    assert abs(E - 52.99873948) < 1e-8
    assert abs(sensitivity - 1794287948.693168 / SENSITIVITY_Q32) < 1e-12


def test_decoded_20230814_like_reflectance_is_finite_float16_range():
    band = {
        "E": 0.5299873948,
        "sens": 1794287948.693168,
        "iso": 200,
        "te": 0.001103,
        "bl": 4800,
        "dn": np.array([[19840]], np.float32),
    }
    reflectance = to_reflectance(band)
    assert np.isfinite(reflectance).all()
    assert 0.4 < float(reflectance[0, 0]) < 0.7
    assert float(reflectance[0, 0]) < np.finfo(np.float16).max
    np.testing.assert_allclose(runtime_to_reflectance(band), reflectance)
