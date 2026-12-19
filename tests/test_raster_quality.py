"""Pixel fixtures with known coordinates for raster readout and overlays."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from graph_digitizer.core import AxisCalibration
from graph_digitizer.extractors import (
    extract_bar_chart,
    extract_curve_band,
    extract_multi_curves,
    extract_scatter_points,
    render_verification_overlay,
)

BLUE = [31, 119, 180]
SPEC = [{"name": "data", "color": BLUE}]
AXES = AxisCalibration(0, 100, 0, 100, 0, 100, 0, 100)


def _canvas() -> np.ndarray:
    return np.full((101, 101, 3), 255, dtype=np.uint8)


@pytest.mark.parametrize("horizontal", [False, True])
def test_reversed_axis_asymmetric_errors(horizontal: bool) -> None:
    image = _canvas()
    image[10:61, 35:66] = BLUE
    image[40:76, 50] = 0
    image[[40, 75], 44:57] = 0
    if horizontal:
        # Reflection and transposition put the zero baseline at the right.
        image = np.ascontiguousarray(image[::-1].transpose(1, 0, 2))
        axes = AxisCalibration(0, 100, 0, 100, 100, 0, 0, 100)
        pixels = {"err_left_pixel": 25, "err_right_pixel": 60}
    else:
        axes = AxisCalibration(0, 100, 0, 100, 0, 100, 100, 0)
        pixels = {"err_top_pixel": 40, "err_bottom_pixel": 75}

    (bar,) = extract_bar_chart(
        image, axes, SPEC, orientation="horizontal" if horizontal else "vertical", baseline_data=10
    )
    assert bar["value"] == pytest.approx(60)
    assert bar["err_high"] == pytest.approx(75)
    assert bar["err_low"] == pytest.approx(40)
    assert bar["err_plus"] == pytest.approx(15)
    assert bar["err_minus"] == pytest.approx(20)
    for key, pixel in pixels.items():
        assert bar[key] == pixel


def test_scatter_one_sided_error_reversed_log_axis() -> None:
    image = _canvas()
    image[25:51, 50] = 0
    image[47:54, 47:54] = BLUE
    axes = AxisCalibration(0, 100, 0, 100, 0, 100, 100, 1, y_scale="log")
    (point,) = extract_scatter_points(image, axes, SPEC, detect_error_bars=True)
    assert point["y"] == pytest.approx(10)
    assert point["err_top_pixel"] == 25
    assert point["err_low"] == pytest.approx(10**0.5)
    assert "err_high" not in point


def test_masked_error_cap_does_not_turn_into_a_shorter_error() -> None:
    image = _canvas()
    image[20:76, 50] = 0
    image[47:54, 47:54] = BLUE
    (point,) = extract_scatter_points(
        image, AXES, SPEC, detect_error_bars=True, exclude_boxes=[[45, 10, 55, 30]]
    )
    assert point["err_low"] == pytest.approx(25)
    assert "err_high" not in point
    assert "err_top_pixel" not in point


@pytest.mark.parametrize("band", [False, True])
@pytest.mark.parametrize("masked", [False, True])
def test_resampling_respects_broken_or_masked_traces(tmp_path: Path, band: bool, masked: bool) -> None:
    image = _canvas()
    image[45:56 if band else 46, 10:91] = BLUE
    masks = [[40, 38, 60, 65]] if masked else None
    if not masked:
        image[:, 40:61] = 255
    extractor = extract_curve_band if band else extract_multi_curves
    # Explicit gap filling must still respect a mask.
    series = [{"color": BLUE, "max_gap": 50 if masked else 0}]
    rows = extractor(image, AXES, series, samples=81, exclude_boxes=masks)
    np.testing.assert_allclose([r["x"] for r in rows], np.r_[10:40, 61:91])
    assert [r["segment_id"] for r in rows] == [1] * 30 + [2] * 30
    args = {"ribbons" if band else "curves": rows}
    path = render_verification_overlay(image, AXES, tmp_path / "overlay.png", exclude_boxes=masks, **args)
    with Image.open(path) as overlay:
        # The centre of the gap should have no connecting stroke or fill.
        assert overlay.getpixel((50, 45)) != (0, 220, 255)
        if not masked:
            assert overlay.getpixel((50, 50)) == (255, 255, 255)


@pytest.mark.parametrize("band", [False, True])
def test_tracking_can_restart_at_a_different_level_after_gap(band: bool) -> None:
    image = _canvas()
    image[10:16, 10:40] = BLUE
    image[85:91, 61:91] = BLUE
    extractor = extract_curve_band if band else extract_multi_curves
    rows = extractor(image, AXES, SPEC, samples=None)
    assert rows[-1]["x"] == pytest.approx(90)
    assert rows[-1]["y_mid" if band else "y"] == pytest.approx(12.5)


@pytest.mark.parametrize("band", [False, True])
def test_opt_in_interpolation_is_limited_to_short_gaps(band: bool) -> None:
    image = _canvas()
    image[45:56, 10:91] = BLUE
    image[:, 25:28] = 255
    image[:, 60:64] = 255
    extractor = extract_curve_band if band else extract_multi_curves
    rows = extractor(image, AXES, [{"color": BLUE, "max_gap": 3}], samples=81)
    np.testing.assert_allclose([r["x"] for r in rows], np.r_[10:60, 64:91])


def test_partially_occluded_band_does_not_change_a_bound() -> None:
    image = _canvas()
    image[30:71, 10:91] = BLUE
    rows = extract_curve_band(image, AXES, SPEC, samples=None, exclude_boxes=[[40, 10, 60, 42]])
    np.testing.assert_allclose([r["x"] for r in rows], np.r_[10:40, 61:91])
    np.testing.assert_allclose([r["y_high"] for r in rows], 70)
    np.testing.assert_allclose([r["y_low"] for r in rows], 30)


@pytest.mark.parametrize("gap", [0, 12])
def test_text_outside_ribbon_cannot_extend_bounds_or_move_center(gap: int) -> None:
    image = _canvas()
    image[35:66, 10:91] = BLUE
    image[50, 10:91] = 0
    image[28, 40:61] = 0
    rows = extract_curve_band(
        image, AXES, [{"color": BLUE, "line_color": [0, 0, 0], "max_internal_gap": gap}], samples=3
    )
    assert len(rows) == 3
    for row in rows:
        np.testing.assert_allclose([row["y_low"], row["y_mid"], row["y_high"]], [35, 50, 65])


@pytest.mark.parametrize("with_stem", [False, True])
@pytest.mark.parametrize("circle", [False, True])
def test_black_marker_is_not_its_own_error_bar(with_stem: bool, circle: bool) -> None:
    image = _canvas()
    if circle:
        ys, xs = np.ogrid[:101, :101]
        image[(ys - 50) ** 2 + (xs - 50) ** 2 <= 25] = 0
    else:
        image[45:56, 45:56] = 0
    if with_stem:
        image[20:71, 50] = 0
        image[[20, 70], 45:56] = 0
    (point,) = extract_scatter_points(image, AXES, [{"color": [0, 0, 0]}], detect_error_bars=True)
    assert point["y"] == pytest.approx(50)
    if with_stem:
        assert point["err_high"] == pytest.approx(80)
        assert point["err_low"] == pytest.approx(30)
    else:
        assert "err_high" not in point
        assert "err_low" not in point


def test_partially_masked_markers_and_bars_do_not_move() -> None:
    image = _canvas()
    image[45:56, 45:56] = BLUE
    image[45:56, 75:86] = BLUE
    (point,) = extract_scatter_points(image, AXES, SPEC, exclude_boxes=[[30, 10, 50, 80]])
    assert point["x"] == pytest.approx(80)
    image[35:99, 40:61] = BLUE
    image[35:99, 70:91] = BLUE
    (bar,) = extract_bar_chart(image, AXES, SPEC, exclude_boxes=[[20, 10, 65, 45]])
    assert bar["x"] == pytest.approx(80)
    assert bar["value"] == pytest.approx(65)


def test_log_baseline_is_checked_only_on_the_value_axis() -> None:
    image = _canvas()
    image[50:99, 40:61] = BLUE
    log_y = AxisCalibration(0, 100, 0, 100, 0, 100, 1, 100, y_scale="log")
    with pytest.raises(ValueError, match="baseline_data"):
        extract_bar_chart(image, log_y, SPEC)
    (bar,) = extract_bar_chart(image, log_y, SPEC, baseline_data=1)
    assert bar["value"] == pytest.approx(10)
    log_x = AxisCalibration(0, 100, 0, 100, 1, 100, 0, 100, x_scale="log")
    with np.errstate(divide="raise", invalid="raise"):
        (bar,) = extract_bar_chart(image, log_x, SPEC)
    assert bar["value"] == pytest.approx(50)


@pytest.mark.parametrize("gap", [True, -1, 0.5])
def test_gap_must_be_nonnegative_integer_pixels(gap: object) -> None:
    with pytest.raises(ValueError, match="max_gap"):
        extract_multi_curves(_canvas(), AXES, [{"color": BLUE, "max_gap": gap}])
