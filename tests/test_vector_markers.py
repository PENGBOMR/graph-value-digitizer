"""Known coordinates from the original plotting inputs, never the recognizer output."""

import csv
import json
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from matplotlib.figure import Figure
from PIL import Image

from graph_digitizer import extract_pdf_vector_plot
from graph_digitizer.batch import run_batch
from graph_digitizer.cli import main
from graph_digitizer.mcp_server import extract_graph_data, pdf_extract_vector_plot


def _axes():
    fig = Figure(figsize=(6, 4))
    ax = fig.subplots()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    return fig, ax


@pytest.mark.parametrize(
    "mark,shape",
    [
        ("o", "circle"),
        ("s", "square"),
        ("D", "diamond"),
        ("d", "diamond"),
        ("^", "triangle-up"),
        ("v", "triangle-down"),
        (">", "triangle-right"),
        ("<", "triangle-left"),
    ],
)
def test_scatter_symbols_separate_from_fit_and_legend(tmp_path, mark, shape):
    fig, ax = _axes()
    x = [1.25, 4.5, 7.12]
    y = [2, 5.69, 8.2]
    ax.scatter(x, y, marker=mark, s=[28, 60, 95], color="#08729d", label="Soil C")
    ax.plot([0, 10], [1, 9], color="black")
    ax.legend(loc="upper left")
    f = tmp_path / "fit.pdf"
    fig.savefig(f)
    res = extract_pdf_vector_plot(
        f,
        1,
        chart_type="scatter",
        config={"series_list": [{"name": "C", "color": [8, 114, 157], "shape": shape}], "expected_count": 3},
    )
    assert res["success"] and res["record_count"] == 3, res
    assert all(r["series"] == "C" and r["shape"] == shape for r in res["records"])
    np.testing.assert_allclose([[p["x"], p["y"]] for p in res["records"]], np.array([x, y]).T, atol=1.0e-5)
    assert len(res["exclude_boxes"]) == 1
    assert res["records"][0]["diameter_pt"] < res["records"][-1]["diameter_pt"]


@pytest.mark.parametrize("reverse", [True, False])
def test_log_scatter_with_xy_errors(tmp_path, reverse):
    fig, ax = _axes()
    ax.set(xlim=(0.1, 100), ylim=(0.1, 100), xscale="log", yscale="log")
    if reverse:
        ax.invert_yaxis()
        ax.invert_xaxis()
    ax.errorbar(
        [1, 10],
        [10, 1],
        xerr=[[0.5, 1], [0.6, 3]],
        yerr=[[3, 0.25], [1, 0.75]],
        capsize=4,
        fmt="o",
        mfc="white",
    )
    f = tmp_path / "with-errors.pdf"
    fig.savefig(f)
    verify = tmp_path / "overlay.png"
    table = tmp_path / "values.csv"
    cfg = {"error_axes": "xy", "expected_count": 2}
    res = pdf_extract_vector_plot(
        str(f), 1, chart_type="scatter", config=cfg, output_csv=str(table), verify_image=str(verify)
    )
    assert res["success"] and verify.is_file()
    rows = sorted(res["records"], key=lambda r: r["x"])
    assert all(r["hollow"] for r in rows)
    assert list(csv.DictReader(table.read_text("utf-8").splitlines()))[0]["y_low"]
    for key, vals in {
        "x_low": [0.5, 9],
        "x_high": [1.6, 13],
        "y_low": [7, 0.75],
        "y_high": [11, 1.75],
    }.items():
        np.testing.assert_allclose([r[key] for r in rows], vals, rtol=2e-5)


def _shared_axis_plot(path):
    with pymupdf.open() as doc:
        page = doc.new_page(width=360, height=270)
        # The crop starts at (90, 54) PDF points. It has no embedded tick labels.
        path_group = page.new_shape()
        for x, y in ((130, 104), (190, 144), (240, 184)):
            path_group.draw_circle((x, y), 3)
        path_group.finish(color=(0, 0, 0.8), fill=(0, 0, 0.8))
        path_group.commit()
        for x, y in ((130, 104), (190, 144), (240, 184)):
            page.draw_line((x, y - 6), (x, y + 6), color=(0, 0, 0.8))
        doc.save(path)
    return {
        "image_size": [360, 324],
        "calibration": {
            "x_ticks": [[20, 0], [180, 4], [340, 8]],
            "y_ticks": [[20, 15], [300, 1]],
            "y_check_ticks": [[120, 10]],
        },
        "exclude_boxes": [[176, 161, 216, 205]],
        "error_axes": "y",
        "expected_count": 2,
    }


def test_shared_axes_compound_circles_mask_and_batch(tmp_path):
    path = tmp_path / "shared.pdf"
    cfg = _shared_axis_plot(path)
    rect = [0.25, 0.2, 0.75, 0.8]
    manifest = tmp_path / "jobs.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "jobs": [
                    {
                        "id": "a",
                        "source": path.name,
                        "page": 1,
                        "rect": rect,
                        "dpi": 144,
                        "type": "pdf-vector",
                        "config": {"chart_type": "scatter", **cfg},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    result = run_batch(manifest, out)
    assert result["success"], result
    folder = out / "panel-0001"
    data = json.loads((folder / "result.json").read_text("utf-8"))
    assert data["calibration_source"] == "manual"
    assert data["image_size"] == [360, 324] and data["record_count"] == 2
    with Image.open(folder / "panel.png") as panel, Image.open(folder / "verify.png") as overlay:
        assert panel.size == overlay.size == (360, 324)
        assert overlay.getpixel((80, 100)) != panel.getpixel((80, 100))
    assert [r["x"] for r in data["records"]] == pytest.approx([1.5, 7])
    assert [r["y"] for r in data["records"]] == pytest.approx([11, 3])
    assert [r["y_high"] for r in data["records"]] == pytest.approx([11.6, 3.6])
    with pytest.raises(ValueError, match="image_size"):
        extract_pdf_vector_plot(path, 1, rect_norm=rect, dpi=300, chart_type="scatter", config=cfg)


def test_unknown_axis_never_fakes_coordinates(tmp_path):
    path = tmp_path / "shared.pdf"
    _shared_axis_plot(path)
    res = extract_pdf_vector_plot(path, 1, chart_type="scatter")
    assert not res["success"]


def test_one_sided_whisker_and_repeated_paint(tmp_path):
    fig, ax = _axes()
    ax.errorbar([3, 7], [4, 6], yerr=[[0, 1.5], [2, 0]], fmt="o", capsize=4)
    ax.scatter([1, 1], [1, 1], color="red")
    ax.axhline(4, color="black")
    f = tmp_path / "repeated.pdf"
    fig.savefig(f)
    r = extract_pdf_vector_plot(f, 1, chart_type="scatter", config={"error_axes": "y"})
    assert r["record_count"] == 3
    p = sorted(r["records"], key=lambda v: v["x"])
    assert p[0]["path_count"] == 2
    assert p[0]["y_low"] is p[0]["y_high"] is None
    assert p[1]["y_low"] is p[2]["y_high"] is None
    assert p[1]["y_high"] == pytest.approx(6)
    assert p[2]["y_low"] == pytest.approx(4.5)
    assert any("coincident" in w for w in r["warnings"])


def test_count_mismatch_missing_series_and_cli_config(tmp_path):
    fig, ax = _axes()
    ax.plot([1, 2, 3], [3, 4, 8], "o-")
    f = tmp_path / "series.pdf"
    fig.savefig(f)
    c = tmp_path / "config.json"
    c.write_text(
        json.dumps(
            {
                "chart_type": "scatter",
                "expected_count": 4,
                "series_list": [{"name": "a", "shape": "circle"}, {"name": "b", "shape": "square"}],
            }
        )
    )
    report = tmp_path / "result.json"
    assert main(["pdf-vector", str(f), "--page", "1", "--config", str(c), "--json-out", str(report)]) == 0
    result = json.loads(report.read_text("utf-8"))
    auto = extract_pdf_vector_plot(f, 1)
    assert any("--type scatter" in w for w in auto["warnings"])
    assert result["record_count"] == 3 and not result["success"]
    assert any("No markers for b" in w for w in result["warnings"])
    with pytest.raises(SystemExit):
        main(["pdf-vector", str(f), "--page", "1", "--type", "auto", "--config", str(c)])


def test_mcp_legacy_single_curve_still_writes_overlay(tmp_path):
    path = tmp_path / "line.png"
    im = np.full((110, 110, 3), 255, dtype=np.uint8)
    im[50:53, 10:90, :] = [200, 0, 0]
    Image.fromarray(im).save(path)
    verify = tmp_path / "overlay.png"
    result = extract_graph_data(
        str(path),
        {"x_ticks": [[10, 0], [90, 4]], "y_ticks": [[90, 0], [10, 4]]},
        color=[200, 0, 0],
        samples=5,
        verify_image=str(verify),
    )
    assert Path(result["verify_image"]).is_file()
    assert result["point_count"] == 5


@pytest.mark.parametrize(
    "bad",
    [
        dict(expected_count=0),
        dict(error_axes="both"),
        dict(min_marker_pt=0),
        dict(image_size=[1, 1]),
        dict(min_markr_pt=1),
    ],
)
def test_bad_options_are_not_silent(tmp_path, bad):
    fig, ax = _axes()
    ax.scatter([1, 3], [3, 5])
    f = tmp_path / "axes.pdf"
    fig.savefig(f)
    with pytest.raises(ValueError):
        extract_pdf_vector_plot(f, 1, chart_type="scatter", config=bad)
