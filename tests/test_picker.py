"""Portable calibration view and round trip of jobs with source pixel checks."""

from __future__ import annotations

from base64 import b64decode
from html.parser import HTMLParser
import hashlib
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, PngImagePlugin
import pytest

from graph_digitizer import __version__, prepare_calibration_view
from graph_digitizer.batch import run_batch
from graph_digitizer.cli import main
from graph_digitizer.core import load_image_rgb
from graph_digitizer.jobs import run_chart
from graph_digitizer.mcp_server import (
    chart_calibration_view,
    digitize_agent_points,
    digitize_agent_intervals,
    extract_chart_series,
)
from graph_digitizer.picker import pixel_identity
from graph_digitizer.receipts import verify_run


def plot(tmp_path):
    picture = tmp_path / "同位素 & 读数.png"
    rgb = np.full((160, 240, 3), 255, dtype=np.uint8)
    rgb[20:141, 20:22] = 0
    rgb[138:141, 20:221] = 0
    rgb[48:53, 50:190] = [5, 65, 133]
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Note", "not part of chart")
    Image.fromarray(rgb).save(picture, pnginfo=meta)
    return picture, rgb


class Preview(HTMLParser):
    def __init__(self):
        super().__init__()
        self.metadata = False
        self.data = ""
        self.images = []
        self.external = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        k = dict(attrs)
        if "id" in k:
            assert k["id"] not in self.ids
            self.ids.add(k["id"])
        if tag == "img":
            self.images.append(k["src"])
        if tag == "script" and k.get("id") == "source-info":
            self.metadata = True
        for key in ("href", "src"):
            if key in k and not k[key].startswith("data:"):
                self.external.append(k[key])

    def handle_endtag(self, tag):
        if tag == "script":
            self.metadata = False

    def handle_data(self, text):
        if self.metadata:
            self.data += text


def test_picker_contains_original_rgb_not_rulers_paths_or_embedded_metadata(tmp_path):
    src, rgb = plot(tmp_path)
    out = tmp_path / "pick" / "sample.html"
    ruler = tmp_path / "ruled.png"
    info = chart_calibration_view(str(src), str(ruler), picker_html=str(out))
    assert (
        info["picker_html"] == str(out.resolve())
        and info["rgb_sha256"] == hashlib.sha256(rgb.tobytes()).hexdigest()
    )
    doc = out.read_text(encoding="utf-8")
    inspect = Preview()
    inspect.feed(doc)
    assert not inspect.external and len(inspect.images) == 1
    assert str(tmp_path) not in doc and str(tmp_path.resolve()) not in doc
    assert "default-src 'none'" in doc
    assert all(
        w not in doc for w in ("__CROP_METADATA__", "__IMAGE_BYTES__", "/*MAIN*/", "/*MATH*/", "/*STYLE*/")
    )
    assert {"stage", "view", "lens", "download", "entry", "xp", "yp", "held", "restoreFile"} <= inspect.ids
    assert "PickMath" in doc and "getImageData" in doc
    assert json.loads(inspect.data) == dict(name=src.name, version=__version__, **pixel_identity(rgb))
    with Image.open(BytesIO(b64decode(inspect.images[0].split(",")[1]))) as image:
        assert "Note" not in image.info
        np.testing.assert_array_equal(rgb, np.asarray(image))
    with Image.open(ruler) as image:
        assert image.size[0] > rgb.shape[1]


def test_original_api_uses_no_extra_output(tmp_path):
    src, rgb = plot(tmp_path)
    dst = tmp_path / "view.png"
    out = prepare_calibration_view(src, dst)
    assert "picker_html" not in out
    assert set(tmp_path.iterdir()) == {src, dst}


def base(rgb, kind):
    return {
        "calibration": {
            "x_ticks": [[20, 1], [220, 100]],
            "x_scale": "log",
            "x_check_ticks": [[120, 10]],
            "y_ticks": [[20, 10], [140, 0]],
            "y_scale": "linear",
        },
        "source_check": {"chart_type": kind, **pixel_identity(rgb)},
        "metadata": {"x_unit": "days", "y_unit": "mg/L"},
    }


def test_round_trip_marker_csv_cli_and_mcp(tmp_path, capsys):
    src, rgb = plot(tmp_path)
    html = tmp_path / "panel.html"
    assert main(["calib-view", str(src), "--out", str(tmp_path / "grid.png"), "--picker", str(html)]) == 0
    result = json.loads(capsys.readouterr().out)
    spec = base(rgb, "points")
    spec["pixel_points"] = [dict(label="Group A", x_pixel=120, y_pixel=50)]
    spec["expected_count"] = 1
    job = tmp_path / "points.json"
    job.write_text(json.dumps(spec), encoding="utf8")
    assert (
        main(
            [
                "extract",
                str(src),
                "--type",
                "points",
                "--config",
                str(job),
                "--verify",
                str(tmp_path / "overlay.png"),
                "--strict",
            ]
        )
        == 0
    )
    cli = json.loads(capsys.readouterr().out)
    direct = digitize_agent_points(str(src), **spec)
    assert result["rgb_sha256"] == cli["source_check"]["rgb_sha256"]
    assert cli["success"] and direct["records"] == cli["records"]
    assert direct["records"][0]["x"] == pytest.approx(10) and direct["records"][0]["y"] == pytest.approx(7.5)
    assert Path(cli["verify_image"]).exists()


def test_interval_preserves_single_end_and_decreasing_axis(tmp_path):
    src, rgb = plot(tmp_path)
    cfg = base(rgb, "interval")
    cfg["calibration"]["x_ticks"] = [[20, 100], [220, 1]]
    cfg.update(
        orientation="horizontal",
        expected_count=2,
        pixel_intervals=[
            {"label": "A", "x_pixel": 120, "y_pixel": 50, "start_pixel": 170},
            {"label": "B", "x_pixel": 120, "y_pixel": 90, "start_pixel": 80, "end_pixel": 170},
        ],
    )
    a, b = digitize_agent_intervals(str(src), **cfg)["records"]
    assert a["estimate"] == pytest.approx(10) and a["high"] is None
    assert a["low"] == pytest.approx(10**0.5)
    assert b["low"] < b["estimate"] < b["high"]


def test_selected_color_works_in_mcp_and_batches(tmp_path):
    src, rgb = plot(tmp_path)
    cfg = base(rgb, "curve")
    cfg["series_list"] = [{"name": "blue", "color": [5, 65, 133]}]
    cfg["samples"] = 7
    out = extract_chart_series(str(src), "curve", **cfg)
    assert out["success"] and all(abs(r["y"] - 7.5) < 0.02 for r in out["records"])
    other = tmp_path / "lossless.png"
    Image.fromarray(rgb).save(other)
    assert other.read_bytes() != src.read_bytes()
    manifest = tmp_path / "jobs.json"
    jobs = [dict(id="r", source=other.name, type="curve", config=cfg)]
    manifest.write_text(json.dumps(dict(version=1, jobs=jobs)), encoding="utf8")
    dest = tmp_path / "review"
    assert run_batch(manifest, dest)["success"] and verify_run(dest, manifest)["success"]
    rgb[0, 0] = 0
    Image.fromarray(rgb).save(other)
    change = run_batch(manifest, tmp_path / "changed", reuse_from=dest)
    assert not change["success"] and change["reused_count"] == 0
    assert "pixels changed" in change["panels"][0]["warnings"][0]


@pytest.mark.parametrize(
    "override,problem",
    [
        ({"chart_type": "interval"}, "chart type"),
        ({"image_size": [180, 220]}, "dimensions"),
        ({"rgb_sha256": "0" * 64}, "pixels"),
        ({"other": "x"}, "source_check"),
    ],
)
def test_incorrect_source_rejected_before_outputs(tmp_path, override, problem):
    src, rgb = plot(tmp_path)
    cfg = base(rgb, "points")
    cfg.update(pixel_points=[dict(label="P", x_pixel=55, y_pixel=30)])
    cfg["source_check"].update(override)
    dest = tmp_path / "out.csv"
    with pytest.raises(ValueError, match=problem):
        run_chart(src, "points", cfg, output_csv=dest)
    assert not dest.exists()


@pytest.mark.parametrize("bad_step", [0, -2, 2.3, False])
def test_calibration_ruler_requires_a_positive_step(tmp_path, bad_step):
    src, _ = plot(tmp_path)
    with pytest.raises(ValueError, match="grid_step"):
        prepare_calibration_view(src, tmp_path / "ruler.png", grid_step=bad_step)


def test_picker_is_not_allowed_to_replace_the_source_or_ruler(tmp_path):
    src, _ = plot(tmp_path)
    old = src.read_bytes()
    dst = tmp_path / "view.png"
    with pytest.raises(ValueError, match="distinct"):
        prepare_calibration_view(src, src)
    for path in (src, dst):
        with pytest.raises(ValueError, match="distinct"):
            prepare_calibration_view(src, dst, picker_html=path)
    with pytest.raises(ValueError, match="html"):
        prepare_calibration_view(src, dst, picker_html=tmp_path / "bad.txt")
    assert not dst.exists() and src.read_bytes() == old


def test_one_pixel_change_stops_old_job_even_at_same_size(tmp_path):
    src, rgb = plot(tmp_path)
    cfg = base(rgb, "points")
    cfg.update(pixel_points=[dict(label="P", x_pixel=55, y_pixel=30)])
    rgb[-1, -1, 1] -= 1
    other = tmp_path / "changed.png"
    Image.fromarray(rgb).save(other)
    with pytest.raises(ValueError, match="pixels changed"):
        run_chart(other, "points", cfg)
    assert load_image_rgb(src).shape == load_image_rgb(other).shape


def test_picker_matches_decoded_transparent_image(tmp_path):
    rgba = np.zeros((100, 120, 4), dtype=np.uint8)
    rgba[43:56, 51:69] = [1, 30, 140, 128]
    src = tmp_path / "alpha.png"
    Image.fromarray(rgba).save(src)
    data = load_image_rgb(src)
    result = prepare_calibration_view(src, tmp_path / "ruler.png", picker_html=tmp_path / "app.htm")
    assert result["rgb_sha256"] == pixel_identity(data)["rgb_sha256"]
    assert result["rgb_sha256"] != pixel_identity(rgba[:, :, :3])["rgb_sha256"]
