import json
from pathlib import Path

import numpy as np

from greenalgae.learn import codes
from greenalgae.learn.validate_labels import main, validate_date


def _write_frame(date_dir: Path, frame: str, *, mismatch: bool = False) -> np.ndarray:
    x = np.zeros((5, 2, 4), np.float32)
    x[2] = 1.0
    x[3] = np.array(
        [[2.0, 0.5, 2.0, 0.5], [0.5, 2.0, 0.5, 2.0]], dtype=np.float32
    )
    valid = np.ones((2, 4), bool)
    valid[1, 3] = False
    edit = np.array(
        [
            [codes.EDIT_AUTO, codes.EDIT_LAND, codes.EDIT_SHADOW, codes.EDIT_IGNORE],
            [codes.EDIT_WATER, codes.EDIT_ALGAE, codes.EDIT_AUTO, codes.EDIT_AUTO],
        ],
        dtype=np.uint8,
    )

    label = np.array(
        [
            [codes.LABEL_ALGAE, codes.LABEL_LAND, codes.LABEL_SHADOW, codes.IGNORE],
            [codes.LABEL_WATER, codes.LABEL_ALGAE, codes.LABEL_WATER, codes.IGNORE],
        ],
        dtype=np.uint8,
    )
    if mismatch:
        label[0, 0] = codes.LABEL_WATER

    prefix = date_dir / frame
    np.save(str(prefix) + "_x.npy", x)
    np.save(str(prefix) + "_valid.npy", valid)
    np.save(str(prefix) + "_edit.npy", edit)
    np.save(str(prefix) + "_label.npy", label)
    return label


def _write_meta(date_dir: Path, schema: str = codes.SCHEMA, threshold: float = 0.03) -> None:
    (date_dir / "_meta.json").write_text(
        json.dumps(
            {"label_schema": schema, "brush": {"threshold": threshold}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_validate_date_recomposes_labels_and_never_writes(tmp_path):
    date_dir = tmp_path / "20221015"
    date_dir.mkdir()
    _write_meta(date_dir)
    _write_frame(date_dir, "IMG_0001")
    _write_frame(date_dir, "IMG_0002", mismatch=True)

    before = {p.name: p.read_bytes() for p in date_dir.iterdir()}
    result = validate_date(date_dir, 0.03)
    after = {p.name: p.read_bytes() for p in date_dir.iterdir()}

    assert before == after
    assert result["schema"] == codes.SCHEMA
    assert result["schema_ok"] is True
    assert result["mismatch_frames"] == ["IMG_0002"]
    assert result["mismatch_by_frame"] == {"IMG_0002": 1}
    assert result["mismatch_pixels"] == 1
    assert result["unknown_values"] == {"edit": [], "label": []}
    assert result["dtype"]["ok"] is True
    assert result["shape"]["ok"] is True
    assert result["counts"]["frames"] == 2
    assert result["counts"]["complete_frames"] == 2
    assert result["counts"]["label_values"][str(codes.LABEL_LAND)] == 2
    assert result["counts"]["invalid_pixels"] == 2
    assert result["ok"] is False


def test_validate_date_reports_unknown_values_dtype_shape_and_missing_files(tmp_path):
    date_dir = tmp_path / "broken"
    date_dir.mkdir()
    _write_meta(date_dir, schema=codes.SCHEMA_OLD)

    x = np.zeros((5, 2, 3), np.float64)
    valid = np.ones((2, 3), np.uint8)
    edit = np.zeros((2, 3), np.int16)
    edit[0, 0] = 9
    label = np.zeros((3, 2), np.uint16)
    label[0, 0] = 7
    np.save(date_dir / "IMG_0001_x.npy", x)
    np.save(date_dir / "IMG_0001_valid.npy", valid)
    np.save(date_dir / "IMG_0001_edit.npy", edit)
    np.save(date_dir / "IMG_0001_label.npy", label)
    np.save(date_dir / "IMG_0002_x.npy", np.zeros((5, 2, 3), np.float32))

    result = validate_date(date_dir, 0.03)

    assert result["schema"] == codes.SCHEMA_OLD
    assert result["schema_ok"] is False
    assert result["unknown_values"] == {"edit": [9], "label": [7]}
    assert {item["array"] for item in result["dtype"]["errors"]} == {
        "x",
        "valid",
        "edit",
        "label",
    }
    assert result["shape"]["ok"] is False
    assert result["missing_files"] == {
        "IMG_0002": ["valid", "edit", "label"]
    }
    assert result["counts"]["frames"] == 2
    assert result["counts"]["complete_frames"] == 0
    assert result["ok"] is False


def test_cli_prints_json_and_returns_nonzero_for_mismatch(tmp_path, capsys):
    date_dir = tmp_path / "20221015"
    date_dir.mkdir()
    _write_meta(date_dir)
    _write_frame(date_dir, "IMG_0001", mismatch=True)

    before = {p.name: p.read_bytes() for p in date_dir.iterdir()}
    exit_code = main([str(date_dir), "--threshold", "0.03"])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert payload["mismatch_pixels"] == 1
    assert before == {p.name: p.read_bytes() for p in date_dir.iterdir()}
