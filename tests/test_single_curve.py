"""Single-curve and multi-curve readers must agree on missing columns."""

import csv
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from graph_digitizer.core import AxisCalibration, extract_curve_points, write_points_csv
from graph_digitizer.extractors import extract_multi_curves
from graph_digitizer.mcp_server import extract_graph_data

RED = [220, 50, 50]


def example():
    image = np.full((160, 220, 3), 255, dtype=np.uint8)
    image[29:32, 10:71] = RED
    image[119:122, 131:211] = RED
    return image


@pytest.mark.parametrize("samples", [None, 201, 101, 7, 2])
@pytest.mark.parametrize("reversed_axis", [True, False])
@pytest.mark.parametrize("track", [True, False])
def test_disconnected_runs_match_all_entry_points(samples, reversed_axis, track):
    image = example()
    left, right = (100, 1) if reversed_axis else (1, 100)
    axis = AxisCalibration(10, 210, 10, 150, left, right, 0, 140, x_scale="log")
    simple = extract_curve_points(
        image, axis, color=RED, tolerance=1, samples=samples, track_continuity=track
    )
    multi = extract_multi_curves(
        image,
        axis,
        [dict(color=RED, tolerance=1, name="A")],
        samples=samples,
        frame_inset=0,
        color_space="rgb",
        track_continuity=track,
    )
    assert simple == [{k: v for k, v in row.items() if k != "series"} for row in multi]
    assert {p["segment_id"] for p in simple} == {1, 2}
    assert all(row["y"] == pytest.approx(120 if row["segment_id"] == 1 else 30) for row in simple)
    for p in simple:
        x, _ = axis.data_to_pixel(p["x"], p["y"])
        assert x <= 70.00000001 or x >= 130.99999999


def test_one_column_is_one_reading():
    image = example()
    image[:] = 255
    image[30, 10] = RED
    points = extract_curve_points(
        image, AxisCalibration(10, 210, 10, 150, 0, 200, 0, 140), color=RED, samples=200
    )
    assert len(points) == 1 and points[0]["x"] == 0 and "segment_id" not in points[0]


def test_explicit_short_gap_only_respects_length(tmp_path):
    image = example()
    image[29:32, 35:37] = 255
    src = tmp_path / "line.png"
    Image.fromarray(image).save(src)
    axis = AxisCalibration(10, 210, 10, 150, 0, 200, 0, 140)
    for gap, expected in ((0, 3), (1, 3), (2, 2)):
        dest = tmp_path / f"gap{gap}.csv"
        overlay = tmp_path / f"gap{gap}.png"
        r = extract_graph_data(
            str(src),
            axis.to_dict(),
            color=RED,
            samples=201,
            max_gap=gap,
            output_csv=str(dest),
            verify_image=str(overlay),
        )
        assert r["success"] and r["segment_count"] == expected and r["warnings"]
        assert all(p["x"] < 61 or p["x"] >= 121 for p in r["points"])
        assert any(abs(p["x"] - 25) < 0.01 for p in r["points"]) == (gap == 2)
        with dest.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == r["point_count"] and {int(row["segment_id"]) for row in rows} == set(
            range(1, expected + 1)
        )
        with Image.open(overlay) as img:
            # No line across the empty center, even on a steep change in Y.
            assert np.asarray(img)[68:83, 94:105, :].min() == 255


def test_mcp_contiguous_output_still_has_two_columns_and_blank_is_flagged(tmp_path):
    pic = tmp_path / "a.png"
    Image.fromarray(example()).save(pic)
    axis = AxisCalibration(10, 210, 10, 150, 0, 200, 0, 140)
    cfg = dict(image_path=str(pic), calibration=axis.to_dict(), samples=4, roi=[0, 0, 74, 150])
    a = extract_graph_data(**cfg, color=RED)
    assert a["point_count"] == 4 and a["segment_count"] == 1 and not a["warnings"]
    path = write_points_csv(iter(a["points"]), tmp_path / "reading.csv")
    assert Path(path).read_text("utf-8").splitlines()[0] == "x,y"
    blank = extract_graph_data(**cfg, color=[0, 150, 250])
    assert not blank["success"] and not blank["point_count"] and blank["warnings"]


@pytest.mark.parametrize(
    "inputs",
    [
        dict(max_gap=-1),
        dict(max_gap=True),
        dict(max_gap=0.5),
        dict(samples=1),
        dict(samples=3.5),
        dict(samples=True),
    ],
)
def test_invalid_sampling_request(inputs):
    with pytest.raises(ValueError):
        extract_curve_points(
            example(), AxisCalibration(10, 210, 10, 150, 0, 200, 0, 140), color=RED, **inputs
        )


def test_original_image_cannot_be_its_own_output(tmp_path):
    src = tmp_path / "source.png"
    Image.fromarray(example()).save(src)
    before = src.read_bytes()
    with pytest.raises(ValueError, match="distinct"):
        extract_graph_data(
            str(src),
            AxisCalibration(10, 210, 10, 150, 0, 200, 0, 140).to_dict(),
            color=RED,
            output_csv=str(src),
        )
    assert src.read_bytes() == before
