from pathlib import Path

import numpy as np
from PIL import Image

from graph_digitizer.core import (
    AxisCalibration,
    extract_curve_pixels,
    extract_curve_points,
    write_points_csv,
    write_points_json,
)


def test_linear_calibration_round_trip() -> None:
    calibration = AxisCalibration(10, 90, 20, 80, 0, 100, 0, 1)
    x, y = calibration.pixel_to_data(np.array([10, 90]), np.array([80, 20]))
    np.testing.assert_allclose(x, [0, 100])
    np.testing.assert_allclose(y, [0, 1])
    px, py = calibration.data_to_pixel(x, y)
    np.testing.assert_allclose(px, [10, 90])
    np.testing.assert_allclose(py, [80, 20])


def test_log_calibration() -> None:
    calibration = AxisCalibration(0, 100, 0, 100, 1, 1000, 1, 100, x_scale="log", y_scale="log")
    x, y = calibration.pixel_to_data(50, 50)
    np.testing.assert_allclose([x, y], [31.6227766, 10], rtol=1e-6)


def test_extract_red_curve_and_resample() -> None:
    image = np.full((100, 120, 3), 255, dtype=np.uint8)
    for x in range(10, 111):
        y = 80 - int(round((x - 10) * 0.5))
        image[max(0, y - 1) : min(100, y + 2), x] = [220, 20, 20]
    pixels = extract_curve_pixels(image, color=[220, 20, 20], tolerance=5, roi=[10, 20, 110, 82])
    assert pixels.shape[0] == 101
    calibration = AxisCalibration(10, 110, 30, 80, 0, 100, 0, 100)
    points = extract_curve_points(image, calibration, color=[220, 20, 20], tolerance=5, roi=[10, 20, 110, 82], samples=11)
    assert len(points) == 11
    assert points[0]["x"] == 0
    assert points[-1]["x"] == 100
    assert points[0]["y"] < points[-1]["y"]


def test_exporters(tmp_path: Path) -> None:
    points = [{"x": 1.0, "y": 2.0}, {"x": 2.0, "y": 3.0}]
    csv_path = write_points_csv(points, tmp_path / "data.csv")
    json_path = write_points_json(points, tmp_path / "data.json")
    assert csv_path.read_text(encoding="utf-8").splitlines() == ["x,y", "1.0,2.0", "2.0,3.0"]
    assert '"x": 1.0' in json_path.read_text(encoding="utf-8")


def test_loadable_image_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "image.png"
    Image.fromarray(np.zeros((4, 5, 3), dtype=np.uint8)).save(path)
    from graph_digitizer.core import load_image_rgb

    loaded = load_image_rgb(path)
    assert loaded.shape == (4, 5, 3)
