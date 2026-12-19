"""Check that resolution and memory improvements preserve the original calculations."""

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from graph_digitizer import AxisCalibration, detect_plot_box, detect_plot_palette, extract_bar_chart
from graph_digitizer.core import color_distance_map
from graph_digitizer.extractors import _estimate_plot_background_rgb


@pytest.mark.parametrize("space", ["rgb", "lab"])
@pytest.mark.parametrize("target", [[255, 255, 255], [1, 22, 243], [156.3, 13.1, 185.6]])
def test_color_distance_against_direct_formula(space, target):
    rng = np.random.default_rng(52)
    crop = rng.integers(0, 256, (90, 128, 3), dtype=np.uint8)[:, 1:100]
    original = crop.copy()
    if space == "rgb":
        delta = crop.astype(np.float32) - np.asarray(target, dtype=np.float32)
    else:
        c = cv2.cvtColor(crop, cv2.COLOR_RGB2Lab).astype(np.float32)
        t = cv2.cvtColor(np.array(target, dtype=np.uint8).reshape(1, 1, 3), cv2.COLOR_RGB2Lab).astype(
            np.float32
        )
        delta = c - t
        delta[:, :, 0] *= 100 / 255
    np.testing.assert_array_equal(color_distance_map(crop, target, space), np.sqrt((delta**2).sum(axis=2)))
    np.testing.assert_array_equal(crop, original)


@pytest.mark.parametrize("bg", [(255, 255, 255), (235, 235, 235), (121, 138, 126), (0, 4, 10)])
def test_dominant_background_packing_matches_lexical_bins(bg):
    rng = np.random.default_rng(49)
    im = rng.integers(0, 256, (120, 167, 3), dtype=np.uint8)
    im[:60, :] = bg
    im[60:78, :] = np.clip(np.array(bg) - 6, 0, 255)
    px = im.reshape(-1, 3).astype(np.int16)
    neutral = px[px.max(axis=1) - px.min(axis=1) <= 24]
    palette, counts = np.unique((neutral // 8) * 8, axis=0, return_counts=True)
    best = palette[counts.argmax()]
    ref = np.median(neutral[np.all(np.abs(neutral - best) <= 8, axis=1)], axis=0)
    np.testing.assert_array_equal(_estimate_plot_background_rgb(im), ref)


@pytest.mark.parametrize("stroke", [5, 7, 11])
@pytest.mark.parametrize("reverse", [False, True])
def test_thick_white_border_is_not_a_second_error_endpoint(stroke, reverse):
    im = Image.new("RGB", (360, 360), "white")
    d = ImageDraw.Draw(im)
    d.line([(92, 310), (92, 110), (211, 110), (211, 310)], width=stroke, fill="black")
    d.line((151, 110, 151, 68), width=3, fill="black")
    d.line((127, 68, 175, 68), width=5, fill="black")
    if reverse:
        im = im.transpose(Image.Transpose.ROTATE_180)
    axis = AxisCalibration(5, 355, 5, 355, 0, 350, 0, 350)
    data = extract_bar_chart(
        np.asarray(im),
        axis,
        [{"name": "C", "color": [255] * 3, "bar_mode": "outlined"}],
        baseline_data=306 if reverse else 45,
    )
    assert len(data) == 1
    r = data[0]
    assert ("err_high" if reverse else "err_low") not in r
    assert r["err_top_pixel" if not reverse else "err_bottom_pixel"] == pytest.approx(
        291 if reverse else 68, abs=0.5
    )


@pytest.mark.parametrize("faint_side", [False, True])
def test_page_border_does_not_hide_grayscale_plot(faint_side):
    image = Image.new("RGB", (800, 600), "white")
    d = ImageDraw.Draw(image)
    d.rectangle((6, 5, 793, 593), outline=(115, 115, 115))
    if faint_side:
        d.line((793, 5, 793, 593), fill=(205, 205, 205))
    d.rectangle((134, 81, 740, 522), outline="black", width=2)
    d.rectangle((180, 280, 245, 522), fill=(149, 153, 158), outline=(60, 60, 60), width=3)
    d.rectangle((345, 215, 415, 522), fill=(213, 217, 220), outline=(60, 60, 60), width=3)
    source = np.asarray(image)
    box = detect_plot_box(source)["plot_box"]
    np.testing.assert_allclose(box, [134, 81, 740, 522], atol=2)
    fills = [v["rgb"] for v in detect_plot_palette(source, roi=box) if v["kind"] == "gray_fill"]
    assert [149, 153, 158] in fills and [213, 217, 220] in fills
