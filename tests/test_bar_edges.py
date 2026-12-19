"""Independent pixel coordinates for thick outlined filled bars."""

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from graph_digitizer import AxisCalibration, extract_bar_chart


def _example(width, horizontal=False, smooth=False, extend_down=False):
    image = Image.new("RGB", (241, 241), "white")
    d = ImageDraw.Draw(image)
    box = (80, 65, 150, 215)
    d.rectangle(box, fill=(157, 174, 192))
    d.line([(80, 215), (80, 65), (150, 65), (150, 215)], width=width, fill=(32, 32, 32))
    d.line([(115, 65), (115, 36)], width=3, fill=(32, 32, 32))
    d.line([(101, 36), (129, 36)], width=5, fill=(32, 32, 32))
    if smooth:
        image = image.filter(ImageFilter.GaussianBlur(1.1))
    if extend_down:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if horizontal:
        image = image.transpose(Image.Transpose.TRANSPOSE)
    start = 215 if extend_down else 25
    return np.asarray(image), start


@pytest.mark.parametrize("width", [3, 5, 9])
@pytest.mark.parametrize("smooth", [True, False])
@pytest.mark.parametrize("horizontal", [True, False])
@pytest.mark.parametrize("extend_down", [True, False])
def test_rim_center_and_cap_center(horizontal, extend_down, width, smooth):
    image, base = _example(width, horizontal, smooth, extend_down)
    axis = AxisCalibration(0, 240, 0, 240, 0, 240, 0, 240)
    bars = extract_bar_chart(
        image,
        axis,
        [dict(name="A", color=[157, 174, 192], tolerance=17)],
        baseline_data=240 - base if horizontal else base,
        orientation="horizontal" if horizontal else "vertical",
        color_space="rgb",
        error_bar_color=(32, 32, 32),
        error_bar_tolerance=115,
    )
    assert len(bars) == 1
    row = bars[0]
    expected = 175 if extend_down else 65
    assert row["tip_pixel"] == pytest.approx(expected, abs=0.65), row
    side = "err_high" if horizontal == extend_down else "err_low"
    other = "err_low" if side == "err_high" else "err_high"
    assert row[side] == pytest.approx(204 if side == "err_high" else 36, abs=0.6), row
    assert other not in row


@pytest.mark.parametrize("smooth", [0.8, 1.25, 1.7])
def test_adjacent_darker_bar_does_not_change_this_rim(smooth):
    im = Image.new("RGB", (450, 280), "white")
    d = ImageDraw.Draw(im)
    for center, y, color, rim in [(95, 45, 255, 0), (213, 111, 215, 50), (331, 150, 140, 0)]:
        d.rectangle((center - 54, y, center + 54, 260), fill=(color,) * 3)
        d.line(
            [(center - 54, 260), (center - 54, y), (center + 54, y), (center + 54, 260)],
            width=4,
            fill=(rim,) * 3,
        )
    im = im.filter(ImageFilter.GaussianBlur(smooth))
    axis = AxisCalibration(5, 445, 10, 260, 0, 10, 0, 250)
    spec = dict(name="Middle", color=[215] * 3, tolerance=15, bar_mode="filled")
    bars = extract_bar_chart(np.asarray(im), axis, [spec], color_space="rgb", detect_error_bars=False)
    assert len(bars) == 1
    assert bars[0]["tip_pixel"] == pytest.approx(111.5, abs=0.8)
    fill = extract_bar_chart(
        np.asarray(im), axis, [dict(spec, edge_mode="fill")], color_space="rgb", detect_error_bars=False
    )
    assert fill[0]["tip_pixel"] > bars[0]["tip_pixel"] + 1


def test_gridline_without_side_walls_is_not_an_outline():
    image = Image.new("RGB", (241, 241), "white")
    d = ImageDraw.Draw(image)
    d.line((2, 62, 238, 62), fill="black", width=5)
    d.rectangle((80, 65, 150, 215), fill=(157, 174, 192))
    bars = extract_bar_chart(
        np.asarray(image),
        AxisCalibration(0, 240, 0, 240, 0, 240, 0, 240),
        [dict(name="A", color=[157, 174, 192], tolerance=10)],
        baseline_data=25,
        detect_error_bars=False,
    )
    assert len(bars) == 1 and bars[0]["tip_pixel"] == 65
