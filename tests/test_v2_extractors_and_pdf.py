"""End-to-end accuracy and integration tests for V0.2 agent-vision & PDF extraction."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
import pymupdf

from graph_digitizer.cli import main as cli_main
from graph_digitizer.core import AxisCalibration, detect_plot_box, detect_plot_palette, load_image_rgb
from graph_digitizer.extractors import (
    crop_region_zoom,
    digitize_pixel_points,
    extract_bar_chart,
    extract_multi_curves,
    extract_scatter_points,
    prepare_calibration_view,
    render_verification_overlay,
)
from graph_digitizer.pdf_extract import crop_pdf_region, extract_pdf_vector_plot, inspect_pdf_figures


def _make_sample_paper_pdf(pdf_path: Path) -> Path:
    """Create a realistic 3-page journal-style PDF with vector bar+err, vector curves, and a table."""
    with PdfPages(pdf_path) as pdf:
        # Page 1: Vector grouped bar chart with error bars + Figure 1 caption
        fig, ax = plt.subplots(figsize=(6.5, 4.5))
        cats = ["Forest", "Grassland", "Wetland"]
        x = np.arange(len(cats))
        w = 0.34
        y_ctrl = [25.0, 48.0, 62.0]
        e_ctrl = [4.0, 5.0, 6.0]
        y_warm = [38.0, 56.0, 78.0]
        e_warm = [5.0, 6.0, 7.0]
        ax.bar(x - w / 2, y_ctrl, width=w, yerr=e_ctrl, capsize=4, color="#1f77b4", ecolor="black", label="Control")
        ax.bar(x + w / 2, y_warm, width=w, yerr=e_warm, capsize=4, color="#d62728", ecolor="black", label="Warming")
        ax.set_xticks(x)
        ax.set_xticklabels(cats)
        ax.set_ylim(0, 100)
        ax.set_yticks([0, 20, 40, 60, 80, 100])
        ax.set_ylabel("Soil respiration (g C m-2)")
        ax.legend()
        fig.subplots_adjust(bottom=0.22)
        fig.text(0.08, 0.04, "Figure 1. Soil respiration responses to warming across three ecosystems (mean ± SD).", fontsize=9)
        pdf.savefig(fig)
        plt.close(fig)

        # Page 2: Vector two-curve line chart + Figure 2 caption
        fig, ax = plt.subplots(figsize=(6.5, 4.5))
        xs = np.linspace(0, 100, 41)
        ax.plot(xs, 15.0 + 0.65 * xs, color="#1f77b4", linewidth=2.2, label="Site A")
        ax.plot(xs, 85.0 - 0.50 * xs, color="#d62728", linewidth=2.2, label="Site B")
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 100)
        ax.set_xticks([0, 20, 40, 60, 80, 100])
        ax.set_yticks([0, 20, 40, 60, 80, 100])
        ax.set_xlabel("Time (days)")
        ax.set_ylabel("Cumulative flux (mg m-2)")
        ax.legend()
        fig.subplots_adjust(bottom=0.22)
        fig.text(0.08, 0.04, "Figure 2. Seasonal trajectories of cumulative flux at two field sites.", fontsize=9)
        pdf.savefig(fig)
        plt.close(fig)

    # Append Page 3 with a native vector text table using PyMuPDF
    doc = pymupdf.open(pdf_path)
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 70), "Table 1. Summary soil properties across three ecosystems.", fontsize=11)
    rows = [
        ["Ecosystem", "SOC_g_kg", "TN_g_kg", "pH"],
        ["Forest", "42.5", "3.1", "5.8"],
        ["Grassland", "28.4", "2.3", "6.9"],
        ["Wetland", "68.2", "4.8", "6.2"],
    ]
    x_cols = [50, 170, 290, 410, 510]
    y_rows = [100, 126, 152, 178, 204]
    for y in y_rows:
        page.draw_line((x_cols[0], y), (x_cols[-1], y), color=(0, 0, 0), width=0.8)
    for x in x_cols:
        page.draw_line((x, y_rows[0]), (x, y_rows[-1]), color=(0, 0, 0), width=0.8)
    for r_i, row in enumerate(rows):
        for c_i, val in enumerate(row):
            page.insert_text((x_cols[c_i] + 8, y_rows[r_i] + 17), val, fontsize=10)
    tmp_out = pdf_path.with_suffix(".tmp.pdf")
    doc.save(tmp_out)
    doc.close()
    tmp_out.replace(pdf_path)
    return pdf_path


def test_tick_point_calibration_linear_and_log() -> None:
    cal = AxisCalibration.from_dict(
        {
            "x_ticks": [[150, 20], [550, 100]],
            "y_ticks": [[420, 0], [120, 60]],
        }
    )
    x, y = cal.pixel_to_data(250, 270)
    np.testing.assert_allclose([x, y], [40.0, 30.0], atol=1e-6)

    cal_log = AxisCalibration.from_dict(
        {
            "x_ticks": [[100, 1], [300, 100]],
            "y_ticks": [[400, 10], [200, 1000]],
            "x_scale": "log",
            "y_scale": "log",
        }
    )
    xl, yl = cal_log.pixel_to_data(200, 300)
    np.testing.assert_allclose([xl, yl], [10.0, 100.0], rtol=1e-5)


def test_raster_multi_curve_and_calibration_view(tmp_path: Path) -> None:
    img_path = tmp_path / "two_curves.png"
    fig, ax = plt.subplots(figsize=(6.0, 4.2), dpi=180)
    xs = np.linspace(0, 100, 200)
    ax.plot(xs, 20.0 + 0.55 * xs, color=(0.12, 0.47, 0.71), linewidth=2.6)
    ax.plot(xs, 85.0 - 0.50 * xs, color=(0.84, 0.15, 0.16), linewidth=2.6)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.grid(True, color="#dddddd", linewidth=0.8)
    fig.savefig(img_path, dpi=180)
    plt.close(fig)

    img_rgb = load_image_rgb(img_path)
    box_info = detect_plot_box(img_rgb)
    assert box_info["confidence"] >= 0.75
    box = box_info["plot_box"]

    palette = detect_plot_palette(img_rgb, roi=box)
    assert len(palette) >= 2

    calib_view = prepare_calibration_view(img_path, tmp_path / "calib_view.png")
    assert Path(calib_view["calibration_view_path"]).is_file()

    zoom = crop_region_zoom(img_path, [box[0] - 20, box[3] - 20, box[0] + 40, box[3] + 20], tmp_path / "zoom.png")
    assert Path(zoom["zoom_path"]).is_file()

    cal = AxisCalibration(box[0], box[2], box[1], box[3], 0, 100, 0, 100)
    rows = extract_multi_curves(
        img_rgb,
        cal,
        series_list=[
            {"name": "blue", "color": [31, 119, 180], "tolerance": 25},
            {"name": "red", "color": [214, 39, 40], "tolerance": 25},
        ],
        samples=51,
        color_space="lab",
    )
    blue_rows = [r for r in rows if r["series"] == "blue"]
    red_rows = [r for r in rows if r["series"] == "red"]
    assert len(blue_rows) >= 40 and len(red_rows) >= 40

    blue_err = np.sqrt(np.mean([(r["y"] - (20.0 + 0.55 * r["x"])) ** 2 for r in blue_rows]))
    red_err = np.sqrt(np.mean([(r["y"] - (85.0 - 0.50 * r["x"])) ** 2 for r in red_rows]))
    assert blue_err < 2.0, f"Blue curve RMSE too high: {blue_err}"
    assert red_err < 2.0, f"Red curve RMSE too high: {red_err}"

    verify = render_verification_overlay(img_rgb, cal, tmp_path / "curves_verify.png", curves=rows)
    assert verify.is_file()


def test_raster_bar_chart_with_error_bars_and_scatter(tmp_path: Path) -> None:
    # 1. Grouped bar chart + error bars
    bar_img = tmp_path / "bars.png"
    fig, ax = plt.subplots(figsize=(6.0, 4.2), dpi=180)
    x = np.arange(3)
    w = 0.34
    y1, e1 = [24.0, 50.0, 68.0], [5.0, 6.0, 7.0]
    y2, e2 = [36.0, 60.0, 82.0], [6.0, 7.0, 8.0]
    ax.bar(x - w / 2, y1, width=w, yerr=e1, capsize=4, color=(0.12, 0.47, 0.71), ecolor="black")
    ax.bar(x + w / 2, y2, width=w, yerr=e2, capsize=4, color=(0.84, 0.15, 0.16), ecolor="black")
    ax.set_ylim(0, 100)
    fig.savefig(bar_img, dpi=180)
    plt.close(fig)

    rgb = load_image_rgb(bar_img)
    box = detect_plot_box(rgb)["plot_box"]
    cal = AxisCalibration(box[0], box[2], box[1], box[3], 0, 3, 0, 100)
    bars = extract_bar_chart(
        rgb,
        cal,
        series_list=[
            {"name": "Control", "color": [31, 119, 180], "tolerance": 25},
            {"name": "Warming", "color": [214, 39, 40], "tolerance": 25},
        ],
        detect_error_bars=True,
        category_labels=["A", "B", "C"],
    )
    ctrl = [b for b in bars if b["series"] == "Control"]
    warm = [b for b in bars if b["series"] == "Warming"]
    assert len(ctrl) == 3 and len(warm) == 3
    np.testing.assert_allclose([b["value"] for b in ctrl], y1, atol=2.0)
    np.testing.assert_allclose([b["value"] for b in warm], y2, atol=2.0)
    assert all("err_plus" in b for b in ctrl)
    np.testing.assert_allclose([b["err_plus"] for b in ctrl], e1, atol=2.5)
    assert render_verification_overlay(rgb, cal, tmp_path / "bars_verify.png", bars=bars).is_file()

    # 2. Scatter plot + manual point digitization
    sc_img = tmp_path / "scatter.png"
    fig, ax = plt.subplots(figsize=(5.5, 4.0), dpi=180)
    sx = [15.0, 35.0, 55.0, 75.0, 90.0]
    sy = [20.0, 42.0, 61.0, 73.0, 88.0]
    ax.scatter(sx, sy, s=75, color=(0.17, 0.63, 0.17))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    fig.savefig(sc_img, dpi=180)
    plt.close(fig)

    srgb = load_image_rgb(sc_img)
    sbox = detect_plot_box(srgb)["plot_box"]
    scal = AxisCalibration(sbox[0], sbox[2], sbox[1], sbox[3], 0, 100, 0, 100)
    pts = extract_scatter_points(srgb, scal, series_list=[{"name": "obs", "color": [44, 160, 44], "tolerance": 28}])
    assert len(pts) == 5
    np.testing.assert_allclose([p["x"] for p in pts], sx, atol=2.0)
    np.testing.assert_allclose([p["y"] for p in pts], sy, atol=2.0)

    manual = digitize_pixel_points([{"label": "M1", "x_pixel": pts[0]["x_pixel"], "y_pixel": pts[0]["y_pixel"]}], scal)
    assert abs(manual[0]["x"] - 15.0) < 2.0
    assert render_verification_overlay(srgb, scal, tmp_path / "scatter_verify.png", scatters=pts).is_file()


def test_pdf_end_to_end_discovery_tables_and_vector_extraction(tmp_path: Path) -> None:
    pdf_path = _make_sample_paper_pdf(tmp_path / "sample_paper.pdf")

    # 1. Inspect entire PDF: discover 2 figures + captions + 1 table CSV
    report = inspect_pdf_figures(pdf_path, tmp_path / "pdf_out", dpi=220, extract_tables=True)
    assert report["page_count"] == 3
    assert report["figure_count"] >= 2
    assert any("Figure 1" in f["caption"] for f in report["figures"])
    assert any("Figure 2" in f["caption"] for f in report["figures"])
    assert report["table_count"] >= 1
    tbl_csv = Path(report["tables"][0]["csv_path"])
    assert tbl_csv.is_file()
    assert "Wetland" in tbl_csv.read_text(encoding="utf-8")

    # 2. High-DPI panel crop + auto calibration view
    crop = crop_pdf_region(pdf_path, 1, [0.05, 0.05, 0.95, 0.85], tmp_path / "p1_crop.png", dpi=250)
    assert Path(crop["image_path"]).is_file()
    assert Path(crop["calibration_view_path"]).is_file()

    # 3. Direct vector extraction on Page 1 (grouped bar chart + error bars)
    vec_bar = extract_pdf_vector_plot(
        pdf_path,
        page_number=1,
        output_csv=tmp_path / "vec_bars.csv",
        verify_image=tmp_path / "vec_bars_verify.png",
    )
    assert vec_bar["success"] is True
    assert vec_bar["y_fit_r2"] >= 0.999
    assert vec_bar["bar_count"] == 6
    assert Path(vec_bar["output_csv"]).is_file()
    assert Path(vec_bar["verify_image"]).is_file()
    got_vals = sorted(b["value"] for b in vec_bar["bars"])
    exp_vals = sorted([25.0, 48.0, 62.0, 38.0, 56.0, 78.0])
    np.testing.assert_allclose(got_vals, exp_vals, atol=0.35)
    got_err_plus = sorted(b["err_plus"] for b in vec_bar["bars"] if "err_plus" in b)
    assert len(got_err_plus) == 6
    np.testing.assert_allclose(got_err_plus, sorted([4.0, 5.0, 6.0, 5.0, 6.0, 7.0]), atol=0.35)

    # 4. Direct vector extraction on Page 2 (two curves)
    vec_curve = extract_pdf_vector_plot(
        pdf_path,
        page_number=2,
        output_csv=tmp_path / "vec_curves.csv",
        verify_image=tmp_path / "vec_curves_verify.png",
    )
    assert vec_curve["success"] is True
    assert vec_curve["y_fit_r2"] >= 0.999 and vec_curve["x_fit_r2"] >= 0.999
    assert vec_curve["curve_point_count"] >= 40
    # Check accuracy of extracted vector vertices against true equations
    by_s: dict[str, list[dict]] = {}
    for row in vec_curve["curves"]:
        by_s.setdefault(row["series"], []).append(row)
    assert len(by_s) == 2
    for s_rows in by_s.values():
        err_a = np.sqrt(np.mean([(r["y"] - (15.0 + 0.65 * r["x"])) ** 2 for r in s_rows]))
        err_b = np.sqrt(np.mean([(r["y"] - (85.0 - 0.50 * r["x"])) ** 2 for r in s_rows]))
        assert min(err_a, err_b) < 0.35

    # 5. CLI smoke test
    rc = cli_main(["pdf-inspect", str(pdf_path), "--out-dir", str(tmp_path / "cli_out"), "--pages", "1"])
    assert rc == 0
    assert (tmp_path / "cli_out" / "page_01_fig_01.png").is_file()
