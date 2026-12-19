"""Calibrated box summaries, discontinuous bands and user-supplied x locations."""

import csv
import inspect
import json

import numpy as np
from PIL import Image, ImageDraw
import pymupdf
import pytest
from matplotlib.figure import Figure
from matplotlib.ticker import FixedLocator, NullLocator

from graph_digitizer import extract_pdf_vector_plot
from graph_digitizer.jobs import run_chart
from graph_digitizer.mcp_server import extract_chart_series
from graph_digitizer.cli import main


def _boxplot(path, *, horizontal=False, reverse=False, log=False, patch=True):
    fig = Figure(figsize=(5, 4))
    ax = fig.subplots()
    keys = ("whislo", "q1", "med", "q3", "whishi")
    groups = {"A": [0.75, 1.5, 1.8, 3, 3.5], "B": [2.25, 3, 3.3, 4.5, 5], "C": [5.25, 6, 6.3, 7.5, 8]}
    values = [
        dict(**dict(zip(keys, v)), label=name, mean=v[2] + 0.3, fliers=[v[4] + 1.5])
        for name, v in groups.items()
    ]
    # Matplotlib 3.10 introduced orientation and deprecated vert.
    direction = (
        {"orientation": "horizontal" if horizontal else "vertical"}
        if "orientation" in inspect.signature(ax.bxp).parameters
        else {"vert": not horizontal}
    )
    ax.bxp(values, showmeans=True, patch_artist=patch, **direction)
    if log:
        if horizontal:
            ax.set_xscale("log")
            ax.set_xlim(0.7, 10.1)
        else:
            ax.set_yscale("log")
            ax.set_ylim(0.7, 10.1)
    if reverse:
        if horizontal:
            ax.invert_xaxis()
        else:
            ax.invert_yaxis()
    fig.savefig(path)
    return groups


@pytest.mark.parametrize("horizontal", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("log", [True, False])
@pytest.mark.parametrize("patch", [True, False])
def test_box_whiskers_never_use_outliers(tmp_path, horizontal, reverse, log, patch):
    pdf = tmp_path / "box.pdf"
    groups = _boxplot(pdf, horizontal=horizontal, reverse=reverse, log=log, patch=patch)
    image = tmp_path / "verify.png"
    table = tmp_path / "boxes.csv"
    result = extract_pdf_vector_plot(
        pdf,
        1,
        chart_type="box",
        config={"orientation": "horizontal" if horizontal else "vertical", "expected_count": 3},
        verify_image=image,
        output_csv=table,
        dpi=132,
    )
    assert result["success"], result
    assert image.is_file() and table.is_file()
    if log:
        info = result["axis_diagnostics"]["x" if horizontal else "y"]
        assert info["scale"] == "log" and info["interior_marks"] == 8
    by_name = {r["category"]: r for r in result["records"]}
    assert set(by_name) == set(groups)
    for label, expected in groups.items():
        row = by_name[label]
        np.testing.assert_allclose(
            [row[k] for k in ("whisker_low", "q1", "median", "q3", "whisker_high")], expected, atol=0.00002
        )


def test_boxes_ambiguous_and_single_whisker(tmp_path):
    f = tmp_path / "boxes.pdf"
    cfg = {
        "calibration": {"x_ticks": [[20, 0], [220, 2]], "y_ticks": [[180, 0], [20, 8]]},
        "image_size": [240, 200],
        "category_labels": ["A", "B"],
    }
    with pymupdf.open() as doc:
        page = doc.new_page(width=240, height=200)
        for x in [70, 170]:
            page.draw_rect((x - 10, 60, x + 10, 120))
            page.draw_line((x - 10, 90), (x + 10, 90))
            page.draw_line((x, 60), (x, 40))
            page.draw_line((x - 5, 40), (x + 5, 40))
        page.draw_line((160, 100), (180, 100))
        doc.save(f)
    result = extract_pdf_vector_plot(f, 1, chart_type="box", config=cfg, dpi=72)
    assert not result["success"]
    assert result["record_count"] == 1
    row = result["records"][0]
    assert row["whisker_low"] is row["category"] is None
    assert (row["q1"], row["median"], row["q3"], row["whisker_high"]) == pytest.approx((3, 4.5, 6, 7))


@pytest.mark.parametrize("scale", ["log", "linear"])
def test_two_positive_labels_need_more_evidence(tmp_path, scale):
    f = tmp_path / "two.pdf"
    fig = Figure()
    ax = fig.subplots()
    ax.set_yscale(scale)
    ax.set_ylim(1, 10)
    ax.yaxis.set_major_locator(FixedLocator([1, 10]))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.scatter([1, 2, 3], [3, 4, 6])
    fig.savefig(f)
    res = extract_pdf_vector_plot(f, 1, chart_type="scatter")
    assert not res["success"] and res["axis_diagnostics"]["y"]["ambiguous_scale"]


def test_even_minor_ticks_are_not_logarithmic(tmp_path):
    fig = Figure()
    ax = fig.subplots()
    ax.set_ylim(1, 10)
    ax.yaxis.set_major_locator(FixedLocator([1, 10]))
    ax.yaxis.set_minor_locator(FixedLocator(range(2, 10)))
    ax.scatter([1, 2, 3], [3, 4, 6])
    pdf = tmp_path / "regular.pdf"
    fig.savefig(pdf)
    r = extract_pdf_vector_plot(pdf, 1, chart_type="scatter")
    assert r["success"] and r["y_scale"] == "linear"
    assert [p["y"] for p in r["records"]] == pytest.approx([3, 4, 6], abs=0.00001)


def _ribbon(tmp_path, reverse=False):
    f = tmp_path / "bands.pdf"
    fig = Figure(figsize=(5, 4))
    ax = fig.subplots()
    ax.set(xlim=(0, 12), ylim=(0, 10))
    for xs in [np.array([1, 3, 5]), np.array([7, 8, 10])]:
        y = 1 + xs * 0.5
        ax.fill_between(xs, y - 0.25, y + 1, color="#1a91a5", alpha=0.35)
        ax.plot(xs, y, color="#124579")
    if reverse:
        ax.invert_xaxis()
        ax.invert_yaxis()
    fig.savefig(f)
    return f


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("with_line", [True, False])
def test_ribbon_does_not_infer_mean_or_bridge_gaps(tmp_path, reverse, with_line):
    f = _ribbon(tmp_path, reverse)
    spec = {"name": "A", "color": [26, 145, 165]}
    if with_line:
        spec.update(line_color=[18, 69, 121])
    result = extract_pdf_vector_plot(
        f,
        1,
        chart_type="ribbon",
        config={"series_list": [spec], "x_values": [1, 2, 5, 6, 7, 9, 10, 11]},
        verify_image=tmp_path / "check.png",
        output_csv=tmp_path / "band.csv",
    )
    assert not result["success"] and result["record_count"] == 6
    assert result["x_coverage"]["A"]["missing_x"] == ([11.0, 6.0] if reverse else [6.0, 11.0])
    assert len({r["segment_id"] for r in result["records"]}) == 2
    for r in result["records"]:
        value = 1 + r["x"] * 0.5
        assert [r["y_low"], r["y_high"]] == pytest.approx([value - 0.25, value + 1], abs=1e-5)
        if with_line:
            assert r["y_mid"] == pytest.approx(value, abs=1e-5)
        else:
            assert r["y_mid"] is None


def test_missing_center_line_remains_missing_inside_continuous_band(tmp_path):
    fig = Figure(figsize=(5, 4))
    ax = fig.subplots()
    ax.fill_between([1, 2, 9], [2, 2, 2], [4, 4, 4], color="red")
    ax.plot([1, 3], [3, 3], color="blue")
    ax.plot([7, 9], [3, 3], color="blue")
    f = tmp_path / "line_gap.pdf"
    fig.savefig(f)
    result = extract_pdf_vector_plot(
        f,
        1,
        chart_type="ribbon",
        config={
            "series_list": [{"name": "A", "color": [255, 0, 0], "line_color": [0, 0, 255]}],
            "x_values": [2, 4, 6, 8],
        },
    )
    assert result["record_count"] == 4
    y = [p["y_mid"] for p in result["records"]]
    assert y[0] == pytest.approx(3) and y[3] == pytest.approx(3)
    assert y[1] is y[2] is None


def test_vector_query_respects_interior_mask(tmp_path):
    f = tmp_path / "mask.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=200, height=100)
        page.draw_line((20, 70), (180, 30), color=(1, 0, 0))
        doc.save(f)
    cfg = {
        "image_size": [200, 100],
        "calibration": {"x_ticks": [[0, 0], [200, 20]], "y_ticks": [[0, 10], [100, 0]]},
        "series_list": [{"name": "A", "color": [255, 0, 0]}],
        "x_values": [4, 10, 14],
        "exclude_boxes": [[80, 10, 120, 90]],
    }
    result = extract_pdf_vector_plot(f, 1, chart_type="curve", dpi=72, config=cfg)
    assert result["x_coverage"]["A"]["missing_x"] == [10]
    assert [row["y"] for row in result["records"]] == pytest.approx([3.5, 6])
    assert all(row["sample_method"] == "interpolated" for row in result["records"])


def test_curve_at_requested_position_log_display(tmp_path):
    f = tmp_path / "log.pdf"
    fig = Figure(figsize=(5, 4))
    ax = fig.subplots()
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.plot([1, 10, 100], [1, 100, 10000], color="#234e8c")
    fig.savefig(f)
    cfg = {"series_list": [{"name": "A", "color": [35, 78, 140]}], "x_values": [1, 2, 10, 30, 100]}
    result = extract_pdf_vector_plot(f, 1, chart_type="curve", config=cfg)
    assert result["success"] and result["record_count"] == 5
    np.testing.assert_allclose([r["y"] for r in result["records"]], [1, 4, 100, 900, 10000], rtol=2e-5)
    assert result["records"][1]["sample_method"] == "interpolated"


def test_coincident_lines_no_arbitrary_selection(tmp_path):
    fig = Figure(figsize=(5, 4))
    ax = fig.subplots()
    ax.plot([0, 4, 6], [2, 4, 6], color="red")
    ax.plot([3, 6, 9], [9, 7, 5], color="red")
    f = tmp_path / "overlap.pdf"
    fig.savefig(f)
    result = extract_pdf_vector_plot(
        f,
        1,
        chart_type="curve",
        config={"series_list": [{"name": "A", "color": [255, 0, 0]}], "x_values": [1, 4, 7]},
    )
    assert not result["success"]
    assert result["x_coverage"]["A"]["ambiguous_x"] == [4]
    assert [r["x"] for r in result["records"]] == [1, 7]


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("band", [True, False])
def test_raster_coordinates_no_bridge_and_log_x(tmp_path, reverse, band):
    im = Image.new("RGB", (121, 101), "white")
    draw = ImageDraw.Draw(im)
    for x in range(10, 111):
        if 54 <= x <= 63:
            continue
        y = 20 + x // 2
        if band:
            draw.line((x, y - 9, x, y + 14), fill=(130, 210, 220))
        draw.point((x, y), fill=(10, 70, 110))
    path = tmp_path / "a.png"
    im.save(path)
    cal = {"x_ticks": [[10, 1], [60, 10], [110, 100]], "x_scale": "log", "y_ticks": [[0, 100], [100, 0]]}
    if reverse:
        cal["x_ticks"] = [[10, 100], [60, 10], [110, 1]]
    cfg = {
        "calibration": cal,
        "series_list": [dict(name="a", color=[10, 70, 110], tolerance=2)],
        "x_values": [1, 10, 100, 1000],
    }
    if band:
        cfg["series_list"][0].update(color=[130, 210, 220], line_color=[10, 70, 110])
    kind = "ribbon" if band else "curve"
    r = run_chart(path, kind, cfg)
    assert not r["success"] and r["record_count"] == 2
    assert set(r["x_coverage"]["a"]["missing_x"]) == {10, 1000}
    assert [row["y_mid" if band else "y"] for row in r["records"]] == pytest.approx([75, 25])
    if band:
        assert all(row["mid_source"] == "line" for row in r["records"])
    other = extract_chart_series(str(path), kind, **cfg)
    assert other["records"] == r["records"]


def test_raster_band_geometric_center_explicit(tmp_path):
    im = Image.new("RGB", (100, 100), "white")
    ImageDraw.Draw(im).rectangle([10, 15, 90, 70], fill="#82d2dc")
    f = tmp_path / "band.png"
    im.save(f)
    cfg = {
        "calibration": {"x_ticks": [[0, 0], [99, 99]], "y_ticks": [[0, 100], [99, 1]]},
        "series_list": [{"name": "a", "color": [130, 210, 220]}],
        "x_values": [20, 44.5],
    }
    c = tmp_path / "job.json"
    c.write_text(json.dumps(cfg))
    data = tmp_path / "read.csv"
    assert main(["extract", str(f), "--type", "ribbon", "--config", str(c), "--out-csv", str(data)]) == 0
    rows = list(csv.DictReader(data.read_text().splitlines()))
    assert [row["mid_source"] for row in rows] == ["geometric", "geometric"]


@pytest.mark.parametrize("invalid", [[], [2, 2], [0], [-2, 2], [True], [float("inf")], ["2"]])
def test_invalid_sample_locations(tmp_path, invalid):
    f = tmp_path / "empty.png"
    Image.new("RGB", (100, 100), "white").save(f)
    with pytest.raises(ValueError):
        run_chart(
            f,
            "curve",
            {
                "calibration": {
                    "x_ticks": [[0, 1], [99, 100]],
                    "x_scale": "log",
                    "y_ticks": [[0, 0], [99, 1]],
                },
                "series_list": [{"color": [0, 0, 0]}],
                "x_values": invalid,
            },
        )
