import csv
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

from graph_digitizer.core import AxisCalibration, write_records_csv
from graph_digitizer.intervals import detect_intervals, digitize_intervals, draw_intervals


AXIS = AxisCalibration(0, 200, 0, 100, -10, 10, 0, 50)
MARKER = {"label": "研究甲", "group": "森林", "x_pixel": 120, "y_pixel": 40}


def test_asymmetric_interval_and_missing_limit_exports(tmp_path):
    rows = digitize_intervals([
        {**MARKER, "start_pixel": 180, "end_pixel": 90},
        {**MARKER, "label": "研究乙", "end_pixel": 0},
    ], AXIS)
    a, b = rows
    assert a["label"] == "研究甲" and a["group"] == "森林"
    assert (a["x"], a["y"]) == pytest.approx((2, 30))
    assert (a["low"], a["estimate"], a["high"]) == pytest.approx((-1, 2, 8))
    assert (a["start_pixel"], a["end_pixel"]) == (180, 90)
    assert b["start_pixel"] is None and b["end_pixel"] == 0
    assert b["low"] == -10 and b["high"] is None
    assert json.loads(json.dumps(rows, allow_nan=False)) == rows
    with write_records_csv(rows, tmp_path / "intervals.csv").open(encoding="utf-8") as f:
        first, second = csv.DictReader(f)
    assert first["group"] == "森林"
    assert second["high"] == "" and second["start_pixel"] == ""


def test_vertical_linear_interval_preserves_subpixel_precision():
    row = {**MARKER, "y_pixel": 35.5, "start_pixel": 85.5, "end_pixel": 5.5}
    result, = digitize_intervals([row], AXIS, orientation="vertical")
    assert result["y"] == result["estimate"]
    assert (result["low"], result["estimate"], result["high"]) == pytest.approx((7.25, 32.25, 47.25))


@pytest.mark.parametrize("orientation,reverse,expected", [
    ("horizontal", False, (0.1, 1, 100)),
    ("horizontal", True, (0.01, 1, 10)),
    ("vertical", False, (0.01, 1, 10)),
    ("vertical", True, (0.1, 1, 100)),
])
def test_log_limits_follow_data_order(orientation, reverse, expected):
    limits = (100, 0.01) if reverse else (0.01, 100)
    axis = AxisCalibration(0, 200, 0, 200, *limits, *limits, x_scale="log", y_scale="log")
    marker = {**MARKER, "x_pixel": 100, "y_pixel": 100, "start_pixel": 50}
    full, partial = digitize_intervals(
        [{**marker, "end_pixel": 200}, {**marker, "end_pixel": None}], axis, orientation=orientation
    )
    assert (full["low"], full["estimate"], full["high"]) == pytest.approx(expected)
    if expected[0] == 0.1:
        assert partial["low"] == pytest.approx(0.1) and partial["high"] is None
    else:
        assert partial["high"] == pytest.approx(10) and partial["low"] is None


@pytest.mark.parametrize("changes", [
    {"label": " "}, {"x_pixel": float("nan")}, {"y_pixel": -1},
    {"start_pixel": float("inf")}, {"end_pixel": False}, {"start_pixel": None},
    {"start_pixel": 120}, {"end_pixel": 40}, {"end_pixel": 60},
    {"orientation": "vertical"}, {"group": ["nested"]},
])
def test_invalid_inputs_identify_the_row(changes):
    valid = {**MARKER, "start_pixel": 40}
    with pytest.raises(ValueError, match=r"pixel_intervals\[1\]"):
        digitize_intervals([valid, {**valid, **changes}], AXIS)


@pytest.mark.parametrize("orientation,mask,cap,line,missing", [
    ("horizontal", [80, 42, 78, 38], (20, 44), (60, 40), (160, 40)),
    ("vertical", [122, 65, 118, 60], (124, 80), (120, 60), (120, 10)),
])
def test_mask_intersection_and_overlay_only_draws_observed_arm(orientation, mask, cap, line, missing):
    row = {**MARKER, "end_pixel": 20 if orientation == "horizontal" else 80}
    with pytest.raises(ValueError, match="exclude_box"):
        digitize_intervals([row], AXIS, orientation=orientation, exclude_boxes=[mask])
    records = digitize_intervals([row], AXIS, orientation=orientation, exclude_boxes=[[0, 0, 5, 5]])
    image = Image.new("RGB", (201, 101), "white")
    draw_intervals(ImageDraw.Draw(image), records)
    for point in (cap, line, (120, 40)):
        assert image.getpixel(point) != (255, 255, 255)
    assert image.getpixel(missing) == (255, 255, 255)


def test_reject_unknown_orientation():
    with pytest.raises(ValueError, match="orientation"):
        digitize_intervals([{**MARKER, "start_pixel": 50}], AXIS, orientation="diagonal")


INK = (12, 110, 95)
STYLE = {"color": [12, 110, 96], "tolerance": 2}


def _paint(draw, level, shape="square"):
    draw.line((20, level, 155, level), fill=INK, width=3)
    for x in (20, 155):
        draw.line((x, level - 9, x, level + 9), fill=INK, width=3)
    marker = (66, level - 5, 76, level + 5)
    if shape == "square":
        draw.rectangle(marker, fill=INK)
    elif shape == "round":
        draw.ellipse(marker, fill=INK)
    elif shape == "hollow":
        draw.ellipse(marker, outline=INK)


@pytest.mark.parametrize("vertical", [False, True])
def test_detect_intervals_with_roi_and_reversed_log_axis(vertical):
    img = Image.new("RGB", (201, 101), "white")
    draw = ImageDraw.Draw(img)
    _paint(draw, 20, "round")
    _paint(draw, 65)
    _paint(draw, 90)  # Outside requested crop.
    pixels = np.asarray(img)
    roi = (10, 5, 180, 79)
    if vertical:
        pixels = pixels.transpose(1, 0, 2)
        roi = (5, 10, 79, 180)
        axis = AxisCalibration(0, 100, 0, 200, 0, 1, 1, 100, y_scale="log")
    else:
        axis = AxisCalibration(0, 200, 0, 100, 100, 1, 0, 1, x_scale="log")
    rows, warnings = detect_intervals(
        pixels, axis, interval_style={**STYLE, "labels": ["A", "B"]},
        orientation="vertical" if vertical else "horizontal", roi=roi,
    )
    assert not warnings
    assert [r["label"] for r in rows] == ["A", "B"]
    for r, level in zip(rows, (20, 65)):
        assert (r["x_pixel"], r["y_pixel"]) == ((level, 71) if vertical else (71, level))
        assert (r["start_pixel"], r["end_pixel"]) == (20, 155)
        assert (r["low"], r["estimate"], r["high"]) == pytest.approx(
            (10 ** 0.45, 10 ** 1.29, 10 ** 1.8)
        )


@pytest.mark.parametrize("defect", [
    "shaft_only", "no_marker", "hollow", "missing_cap", "masked_cap", "partial_cap",
    "cropped", "gap", "second_marker", "second_segment", "intersection",
])
def test_reject_partial_or_ambiguous_intervals(defect):
    img = Image.new("RGB", (201, 101), "white")
    draw = ImageDraw.Draw(img)
    if defect == "shaft_only":
        draw.line((20, 50, 155, 50), fill=INK, width=3)
    else:
        _paint(draw, 50, defect if defect in {"no_marker", "hollow"} else "square")
    opts = {}
    if defect == "missing_cap":
        draw.rectangle((154, 40, 156, 60), fill="white")
    elif defect == "masked_cap":
        opts["exclude_boxes"] = [[18, 40, 21, 45]]
    elif defect == "partial_cap":
        draw.rectangle((18, 41, 21, 48), fill="white")
    elif defect == "cropped":
        opts["roi"] = [20, 25, 190, 95]
    elif defect == "gap":
        draw.rectangle((119, 42, 121, 52), fill="white")
    elif defect == "second_marker":
        draw.rectangle((110, 45, 120, 55), fill=INK)
    elif defect == "second_segment":
        draw.line((160, 50, 190, 50), fill=INK)
    elif defect == "intersection":
        draw.line((120, 1, 120, 99), fill=INK)
    rows, warnings = detect_intervals(np.asarray(img), AXIS, interval_style=STYLE, **opts)
    assert not rows
    assert any("pixel_intervals" in warning for warning in warnings)


def test_missing_or_incomplete_row_cannot_shift_labels():
    img = Image.new("RGB", (201, 101), "white")
    draw = ImageDraw.Draw(img)
    _paint(draw, 15)
    _paint(draw, 85)
    rows, warnings = detect_intervals(
        np.asarray(img), AXIS, interval_style={**STYLE, "labels": ["A", "B", "C"]}
    )
    assert not rows and warnings
    _paint(draw, 50, "no_marker")
    # Even an equal count is insufficient when an unassigned row remains.
    rows, warnings = detect_intervals(np.asarray(img), AXIS, interval_style={**STYLE, "labels": ["A", "B"]})
    assert not rows and warnings
    rows, warnings = detect_intervals(np.asarray(img), AXIS, interval_style=STYLE)
    assert [r["y_pixel"] for r in rows] == [15, 85]
    assert warnings


@pytest.mark.parametrize("spec", [
    {}, {"color": [0, 255, 256]}, {**STYLE, "labels": "A"}, {**STYLE, "tolerance": -1},
    {**STYLE, "tolerence": 10},
])
def test_reject_invalid_style(spec):
    with pytest.raises(ValueError):
        detect_intervals(np.zeros((20, 20, 3), dtype=np.uint8), AXIS, interval_style=spec)
