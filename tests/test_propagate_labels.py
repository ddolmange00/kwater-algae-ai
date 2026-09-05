import numpy as np
import json
import tempfile
from pathlib import Path

from greenalgae.learn import codes
from greenalgae.learn.generate_label_drafts import publish_stage, validate_stage
from greenalgae.learn.propagate_labels import build_edit, compose_label, fuse_land_probability


def test_compose_label_matches_threshold_edit_and_validity():
    x = np.zeros((5, 3, 4), dtype=np.float32)
    x[2] = 1.0
    x[3, 0, 0] = 2.0  # NDCI = 1/3 -> algae
    valid = np.ones((3, 4), bool)
    valid[2, 3] = False
    edit = np.zeros((3, 4), np.uint8)
    edit[0, 1] = codes.EDIT_LAND
    edit[1, 1] = codes.EDIT_SHADOW
    edit[1, 2] = codes.EDIT_IGNORE

    label = compose_label(x, valid, edit, threshold=0.03)

    assert label[0, 0] == codes.LABEL_ALGAE
    assert label[0, 1] == codes.LABEL_LAND
    assert label[1, 1] == codes.LABEL_SHADOW
    assert label[1, 2] == codes.IGNORE
    assert label[2, 3] == codes.IGNORE


def test_compose_label_rejects_nonfinite_source():
    x = np.zeros((5, 2, 2), np.float32)
    x[0, 0, 0] = np.inf
    try:
        compose_label(x, np.ones((2, 2), bool), np.zeros((2, 2), np.uint8), 0.03)
    except ValueError as exc:
        assert "NaN/inf" in str(exc)
    else:
        raise AssertionError("비유한 source x가 차단되지 않음")


def test_fuse_land_probability_uses_model_where_atlas_missing():
    model = np.array([[0.2, 0.8]], np.float32)
    atlas = np.array([[1.0, np.nan]], np.float32)
    fused = fuse_land_probability(model, atlas, model_weight=0.5, atlas_weight=0.5)
    np.testing.assert_allclose(fused, [[0.6, 0.8]], atol=1e-6)


def test_build_edit_gives_ignore_priority_over_land_and_shadow():
    valid = np.ones((40, 40), bool)
    valid[0, 0] = False
    land = np.zeros((40, 40), np.float32)
    land[8:32, 8:32] = 0.95
    shadow = np.zeros((40, 40), np.float32)
    shadow[2:6, 2:6] = 0.9
    edit, diagnostics = build_edit(
        valid,
        land,
        shadow,
        boundary_radius=2,
        min_land_area=1,
    )

    assert edit[20, 20] == codes.EDIT_LAND
    assert edit[3, 3] == codes.EDIT_SHADOW
    assert edit[8, 20] == codes.EDIT_IGNORE  # 육지 경계 X가 육지보다 우선
    assert edit[0, 0] == codes.EDIT_IGNORE
    assert sum(diagnostics[k] for k in ("auto", "land", "shadow", "ignore")) == edit.size


def test_build_edit_resolves_land_shadow_overlap_by_threshold_margin():
    valid = np.ones((40, 40), bool)
    land = np.zeros((40, 40), np.float32)
    shadow = np.zeros((40, 40), np.float32)
    land[10:30, 10:30] = 0.60      # land margin 0.02
    shadow[10:30, 10:30] = 0.90    # shadow margin 0.28
    edit, _ = build_edit(
        valid,
        land,
        shadow,
        land_threshold=0.58,
        shadow_threshold=0.62,
        boundary_radius=0,
        min_land_area=1,
    )
    assert np.all(edit[12:28, 12:28] == codes.EDIT_SHADOW)


def test_stage_validation_and_publish_are_complete_and_non_overwriting():
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        dataset = root / "dataset"
        stage = root / "stage"
        date = "20220819"
        source = dataset / date
        staged = stage / date
        source.mkdir(parents=True)
        staged.mkdir(parents=True)
        x = np.zeros((5, 3, 4), np.float32)
        valid = np.ones((3, 4), bool)
        edit = np.zeros((3, 4), np.uint8)
        edit[:, -1] = codes.EDIT_LAND
        label = compose_label(x, valid, edit, 0.03)
        np.save(source / "IMG_0001_x.npy", x)
        np.save(source / "IMG_0001_valid.npy", valid)
        np.save(staged / "IMG_0001_edit.npy", edit)
        np.save(staged / "IMG_0001_label.npy", label)

        report = validate_stage(stage, dataset, [date], 0.03)
        assert report["ok"]
        publish_stage(stage, dataset, [date], 0.03)
        assert np.array_equal(np.load(source / "IMG_0001_edit.npy"), edit)
        assert np.array_equal(np.load(source / "IMG_0001_label.npy"), label)
        assert json.loads((source / "_meta.json").read_text(encoding="utf-8"))["label_schema"] == codes.SCHEMA
        labels_meta = json.loads((source / "_labels.json").read_text(encoding="utf-8"))
        assert set(labels_meta) == {"0001"}

        try:
            publish_stage(stage, dataset, [date], 0.03)
        except FileExistsError:
            pass
        else:
            raise AssertionError("기존 edit/label을 덮어쓰려는 publish가 차단되지 않음")
