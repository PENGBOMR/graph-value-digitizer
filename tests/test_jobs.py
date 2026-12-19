"""Numeric and integration tests for calibration, job validation and batch artifacts."""

import csv
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image, ImageDraw
import pymupdf
import pytest

from graph_digitizer import AxisCalibration, calibrate_axes, load_image_rgb
from graph_digitizer.batch import run_batch
from graph_digitizer.cli import main
from graph_digitizer.core import _normalise_roi
from graph_digitizer.jobs import run_chart
from graph_digitizer.mcp_server import digitize_agent_intervals, digitize_batch, extract_chart_series


def test_many_ticks_reversed_and_independent_checks():
    # Reference pixels have zero net offset but a 1 px inner residual.
    axis, diag = calibrate_axes({
        "x_ticks": [[90, 0], [11, 8], [49, 4]], "x_check_ticks": [[70, 2]],
        "y_ticks": [[15, 0.01], [95, 100], [55, 1]], "y_scale": "log",
        "y_check_ticks": [[35, 0.1], [75, 10]],
    })
    assert diag["x"]["tick_count"] == 3
    assert diag["x"]["check_count"] == 1
    assert diag["y"]["factor_per_pixel"] == pytest.approx(10 ** (1 / 20))
    assert diag["x"]["max_residual_px"] == pytest.approx(1)
    assert diag["x"]["units_per_pixel"] == pytest.approx(8 / 79)
    assert axis.pixel_to_data(50, 35) == pytest.approx((4, 0.1))
    assert axis.data_to_pixel(2, 10) == pytest.approx((69.75, 75))
    assert AxisCalibration.from_dict(axis.to_dict()) == axis


CAL = {"x_ticks": [[10, 0.1], [50, 1], [90, 10]], "x_scale": "log",
       "y_ticks": [[10, 1], [90, 3]], "y_check_ticks": [[50, 2]]}
INTERVAL = {"calibration": CAL, "pixel_intervals": [
    {"label": "A", "x_pixel": 50, "y_pixel": 30, "start_pixel": 30, "end_pixel": 60},
    {"label": "B", "x_pixel": 70, "y_pixel": 70, "start_pixel": 55},
]}
POINTS = {"calibration": CAL, "pixel_points": [{"x_pixel": 50, "y_pixel": 50}]}


@pytest.mark.parametrize("options", [
    {"x_ticks": [[10, 0.1], [10, 10]]},
    {"y_ticks": [[10, 1], [90, 1]]},
    {"y_ticks": [[10, 1], [50, 3], [90, 2]]},
    {"x_ticks": [[10, 0.1], [40, 1], [90, 10]]},
    {"y_check_ticks": [[40, 2]]},
    {"y_check_ticks": [[10, 1]]},
    {"x_scale": "linear"},
    {"x_ticks": [[0, 0], [90, 10]]},
    {"max_residual_px": float("nan")},
    {"x_ticks": [[0, float("inf")], [90, 10]]},
    {"y_ticks": []},
])
def test_wrong_calibration_rejected(options):
    with pytest.raises(ValueError):
        AxisCalibration.from_dict({**CAL, **options})


def test_transparent_png_and_roi(tmp_path):
    path = tmp_path / "alpha.png"
    im = Image.new("RGBA", (11, 11), (0, 0, 0, 0))
    im.putpixel((3, 5), (0, 0, 255, 128))
    im.save(path)
    img = load_image_rgb(path)
    assert list(img[0, 0]) == [255, 255, 255]
    assert list(img[5, 3]) == [127, 127, 255]
    assert _normalise_roi([12, 12, -5, -5], 11, 11) == (0, 0, 10, 10)
    with pytest.raises(ValueError):
        _normalise_roi([-10, 2, -1, 8], 11, 11)


@pytest.fixture()
def plot(tmp_path):
    path = tmp_path / "图.png"
    im = Image.new("RGB", (101, 101), "white")
    draw = ImageDraw.Draw(im)
    draw.line([(30, 30), (60, 30)], fill="black")
    draw.line([(55, 70), (70, 70)], fill="black")
    draw.line([(15, 50), (85, 50)], fill="red", width=3)
    im.save(path)
    return path


def test_interval_mcp_cli_match(plot, tmp_path):
    job = tmp_path / "job.json"
    job.write_text(json.dumps(INTERVAL), encoding="utf-8-sig")
    image, table, report = [tmp_path / f"out.{ext}" for ext in ("png", "csv", "json")]
    assert main(["extract", str(plot), "--type", "interval", "--config", str(job),
                 "--out-csv", str(table), "--verify", str(image), "--json-out", str(report)]) == 0
    data = json.loads(report.read_text("utf-8"))
    mcp = digitize_agent_intervals(str(plot), **INTERVAL)
    assert data["records"] == mcp["records"]
    assert data["records"][0]["low"] == pytest.approx(math.sqrt(0.1))
    assert data["records"][0]["high"] == pytest.approx(10 ** 0.25)
    assert data["records"][1]["high"] is None
    assert data["one_pixel_ranges"][0]["estimate"] == pytest.approx([10 ** -0.025, 10 ** 0.025])
    assert "high" not in data["one_pixel_ranges"][1]
    assert data["warnings"] and data["review_required"]
    assert not np.array_equal(load_image_rgb(plot), load_image_rgb(image))
    assert list(csv.DictReader(table.read_text(encoding="utf-8").splitlines()))[1]["high"] == ""


def test_series_and_partial_results(plot):
    cfg = dict(calibration=CAL, samples=7, series_list=[
        {"name": "red", "color": [255, 0, 0]}, {"name": "blue", "color": [0, 0, 255]}])
    result = run_chart(plot, "curve", cfg)
    assert result["records"] == extract_chart_series(str(plot), "curve", **cfg)["records"]
    assert not result["success"] and result["record_count"] == 7
    assert any("blue" in w for w in result["warnings"])
    assert all(r["y"] == pytest.approx(2) for r in result["records"])
    assert not run_chart(plot, "points", dict(POINTS, expected_count=2))["success"]


def test_mask_off_image_and_bad_options_are_not_silent(plot):
    for kind, cfg in [
        ("points", dict(POINTS, calibration=dict(CAL, y_sacle="log"))),
        ("points", dict(POINTS, exclude_boxes=[[45, 45, 55, 55]])),
        ("interval", dict(INTERVAL, pixel_intervals=[dict(INTERVAL["pixel_intervals"][0], end_pixel=110)])),
        ("curve", {"calibration": CAL, "series_list": [{"tolernce": 17}]}),
        ("points", dict(POINTS, pixel_points=[{"x_pixel": -1, "y_pixel": 5}])),
        ("bar", {"calibration": CAL, "series_list": [{}], "detect_error_bars": "false"}),
    ]:
        with pytest.raises(ValueError):
            run_chart(plot, kind, cfg)
    original = plot.read_bytes()
    with pytest.raises(ValueError):
        run_chart(plot, "points", POINTS, output_csv=plot)
    assert plot.read_bytes() == original


def test_batch_mixed_failure_and_pdf_crop(tmp_path, plot, monkeypatch):
    with pymupdf.open() as doc:
        page = doc.new_page(width=101, height=101)
        page.insert_image(page.rect, filename=str(plot))
        doc.save(tmp_path / "image.pdf")
    jobs = [
        {"id": "../<script>", "type": "interval", "source": plot.name, "config": INTERVAL},
        {"id": "scan", "type": "pdf-vector", "source": "image.pdf", "page": 1},
        {"id": "absent", "type": "points", "source": "missing.png", "config": POINTS},
        {"id": "cropped", "type": "points", "source": "image.pdf", "page": 1, "dpi": 72,
         "config": POINTS, "metadata": {"unit": "g"}},
    ]
    manifest, output = tmp_path / "panels.json", tmp_path / "review"
    manifest.write_text(json.dumps({"version": 1, "jobs": jobs}), encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)
    assert main(["batch", str(manifest), "--out-dir", str(output)]) == 1
    summary = json.loads((output / "summary.json").read_text("utf-8"))
    assert summary["incomplete_count"] == 2
    assert [p["success"] for p in summary["panels"]] == [True, False, False, True]
    assert "<script>" not in (output / "review.html").read_text("utf-8")
    assert (output / "panel-0004" / "panel.png").is_file()
    assert (output / "panel-0001" / "verify.png").is_file()
    final = json.loads((output / "panel-0004" / "result.json").read_text("utf-8"))
    assert final["metadata"]["unit"] == "g" and final["records"][0]["y"] == pytest.approx(2)
    assert final["source_sha256"] == hashlib.sha256((tmp_path / "image.pdf").read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="empty"):
        run_batch(manifest, output)
    manifest.write_text(json.dumps({"version": 1, "jobs": [jobs[0], jobs[0]]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        run_batch(manifest, tmp_path / "new")
    manifest.write_text(json.dumps({"version": 1, "jobs": [jobs[0]]}), encoding="utf-8")
    assert digitize_batch(str(manifest), str(tmp_path / "new"))["success"]


def test_auto_interval_cli_and_mcp(tmp_path):
    path = tmp_path / "interval.png"
    image = Image.new("RGB", (101, 101), "white")
    d = ImageDraw.Draw(image)
    d.line((20, 50, 70, 50), fill="red")
    for x in (20, 70):
        d.line((x, 45, x, 55), fill="red")
    d.rectangle((46, 46, 54, 54), fill="red")
    image.save(path)
    cfg = {"calibration": CAL, "interval_style": {"color": [255, 0, 0], "labels": ["A"]}}
    job = tmp_path / "job.json"
    report = tmp_path / "report.json"
    job.write_text(json.dumps(cfg), encoding="utf-8")
    assert main(["extract", str(path), "--type", "interval", "--config", str(job),
                 "--json-out", str(report)]) == 0
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["success"] and result["record_count"] == 1
    assert result == digitize_agent_intervals(str(path), **cfg)
    assert result["records"][0]["estimate"] == pytest.approx(1)
    assert result["records"][0]["high"] == pytest.approx(math.sqrt(10))


def test_bar_count_mismatch_cannot_shift_category_labels(tmp_path):
    path = tmp_path / "bar.png"
    image = Image.new("RGB", (101, 101), "white")
    ImageDraw.Draw(image).rectangle((60, 40, 75, 90), fill="red")
    image.save(path)
    cfg = {"calibration": {"x_ticks": [[10, 0], [90, 2]], "y_ticks": [[10, 10], [90, 0]]},
           "series_list": [{"color": [255, 0, 0]}], "category_labels": ["A", "B"]}
    result = run_chart(path, "bar", cfg)
    assert not result["success"] and result["record_count"] == 1
    assert result["records"][0]["category"] is None


def test_documented_raster_examples(tmp_path):
    folder = Path(__file__).resolve().parents[1] / "references"
    text = (folder / "chart-jobs.md").read_text(encoding="utf-8")
    examples = re.findall(r"```json\n(.*?)\n```", text, re.S)
    image = tmp_path / "example.png"
    Image.new("RGB", (960, 640), "white").save(image)
    for raw, kind in zip(examples, ("interval", "curve", "bar", "ribbon", "points"), strict=True):
        result = run_chart(image, kind, json.loads(raw))
        assert result["success"] == (kind in {"points", "interval"})
