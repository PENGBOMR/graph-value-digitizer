"""Comprehensive pure-synthetic V0.3 regression suite for graph-value-digitizer.

All test PNGs and PDFs are generated deterministically inside pytest ``tmp_path``.
Zero copyrighted PDFs or local personal paths are referenced.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pymupdf
import pytest

from graph_digitizer.cli import main as cli_main
from graph_digitizer.core import AxisCalibration, detect_plot_box, detect_plot_palette, load_image_rgb
from graph_digitizer.extractors import (
    digitize_pixel_points,
    extract_bar_chart,
    extract_curve_band,
    extract_multi_curves,
    extract_scatter_points,
    render_verification_overlay,
)
from graph_digitizer.mcp_server import digitize_agent_points, extract_chart_series
from graph_digitizer.pdf_extract import (
    CAPTION_RE,
    FIGURE_CAPTION_RE,
    TABLE_CAPTION_RE,
    _parse_number,
    extract_pdf_vector_plot,
    inspect_pdf_figures,
)


def _find_cjk_font_path() -> Path | None:
    """Locate an installed CJK font for synthetic Chinese PDF rendering when available."""
    candidates = [
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\simsun.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _insert_text_cjk_safe(page: pymupdf.Page, point: tuple[float, float], text: str, fontsize: float = 10.0) -> None:
    """Insert ASCII or CJK text into a synthetic PyMuPDF page portably across Windows/Linux."""
    if text.isascii():
        page.insert_text(point, text, fontsize=fontsize)
        return
    try:
        page.insert_text(point, text, fontsize=fontsize, fontname="china-s")
        return
    except Exception:
        pass
    font_path = _find_cjk_font_path()
    if font_path is not None:
        page.insert_text(point, text, fontsize=fontsize, fontname="cjk", fontfile=str(font_path))
    else:
        page.insert_text(point, text, fontsize=fontsize)


# ---------------------------------------------------------------------------
# 1. Bilingual EN / ZH / Wiley Captions & Prose False-Positive Rejection (F1)
# ---------------------------------------------------------------------------


def test_bilingual_en_zh_wiley_captions_and_prose_rejection(tmp_path: Path) -> None:
    # Direct regex verification across English, Wiley letter-spaced, Chinese, and full-width captions
    valid_fig_captions = [
        "Fig. 1. Soil carbon response.",
        "Figure 2a. Seasonal nitrogen flux.",
        "Extended Data Fig. 2. Regional validation.",
        "Supplementary Fig. S3. Model residuals.",
        "FI G U R E 3 Spatial patterns of organic carbon.",
        "FI G U RE 6. Temporal change across wetlands.",
        "图1 土壤有机碳密度空间分布",
        "图 2. 不同深度全氮含量变化",
        "图２ 湿地土壤容重特征",
        "附图1 补充样点位置图",
    ]
    for line in valid_fig_captions:
        assert FIGURE_CAPTION_RE.match(line), f"Expected figure caption match: {line!r}"
        assert CAPTION_RE.match(line), f"Expected CAPTION_RE match: {line!r}"

    valid_tbl_captions = [
        "Table 1. Summary soil properties.",
        "Supplementary Table S1. Site metadata.",
        "表1 样地土壤理化性质",
        "表 2. 氮素转化速率",
        "表１ 有机碳储量统计",
        "附表1 补充观测指标",
    ]
    for line in valid_tbl_captions:
        assert TABLE_CAPTION_RE.match(line), f"Expected table caption match: {line!r}"
        assert CAPTION_RE.match(line), f"Expected CAPTION_RE match: {line!r}"

    prose_traps = [
        "Figure 5 demonstrates the variation across sampling depths.",
        "Fig. 2 shows a significant decline under warming.",
        "Table 1 summarizes the site characteristics in the study area.",
        "图1中看出土壤有机碳随深度增加显著降低。",
        "图1-b显示了不同土地利用方式下的氮素差异。",
        "表1看出湿地与农田之间存在显著差异。",
        "表2可以看出，TN在各土层中的水平变异性。",
    ]
    for line in prose_traps:
        assert not CAPTION_RE.match(line), f"Prose sentence falsely matched caption regex: {line!r}"

    # End-to-end synthetic PDF caption discovery via inspect_pdf_figures
    pdf_path = tmp_path / "bilingual_captions.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # Draw two vector plot boxes so figures exist on the page
    page.draw_rect(pymupdf.Rect(60, 70, 260, 210), color=(0, 0, 0), width=1.0)
    page.draw_rect(pymupdf.Rect(90, 120, 130, 210), color=(0, 0, 0), fill=(0.2, 0.4, 0.8), width=0.8)
    _insert_text_cjk_safe(page, (60, 228), "图1 湿地土壤有机碳含量变化", fontsize=10)

    page.draw_rect(pymupdf.Rect(310, 70, 520, 210), color=(0, 0, 0), width=1.0)
    page.draw_rect(pymupdf.Rect(340, 110, 380, 210), color=(0, 0, 0), fill=(0.8, 0.2, 0.2), width=0.8)
    page.insert_text((310, 228), "FI G U R E 3. Extended Data Fig. 2 style caption.", fontsize=10)

    # Prose traps in body text below must NOT be returned as captions
    page.insert_text((60, 300), "Figure 5 demonstrates the downward trend in deep layers.", fontsize=10)
    _insert_text_cjk_safe(page, (60, 320), "图1中看出表层土壤有机碳明显高于底层。", fontsize=10)
    _insert_text_cjk_safe(page, (60, 340), "表1看出不同群落间容重变化较小。", fontsize=10)
    page.insert_text((60, 380), "Extended Data Fig. 2. Sensitivity across climate zones.", fontsize=10)
    _insert_text_cjk_safe(page, (60, 410), "表1 不同生态系统土壤基本性质", fontsize=10)
    doc.save(pdf_path)
    doc.close()

    report = inspect_pdf_figures(pdf_path, tmp_path / "inspect_out", dpi=150, extract_tables=False)
    captions = [
        c["text"] if isinstance(c, dict) else str(c)
        for p in report["page_previews"]
        for c in p.get("captions", [])
    ]
    assert any("图1" in t for t in captions), f"Chinese caption missed: {captions}"
    assert any("FI G U R E 3" in t for t in captions), f"Wiley caption missed: {captions}"
    assert any("Extended Data Fig. 2" in t for t in captions), f"Extended Data caption missed: {captions}"
    assert any("表1" in t for t in captions), f"Chinese table caption missed: {captions}"
    assert not any("Figure 5 demonstrates" in t for t in captions), f"EN prose false positive: {captions}"
    assert not any("图1中看出" in t for t in captions), f"ZH fig prose false positive: {captions}"
    assert not any("表1看出" in t for t in captions), f"ZH table prose false positive: {captions}"


# ---------------------------------------------------------------------------
# 2. Borderless Academic Three-Line Tables (F2)
# ---------------------------------------------------------------------------


def test_three_line_academic_table_extraction(tmp_path: Path) -> None:
    pdf_path = tmp_path / "three_line_table.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 80), "Table 1. Soil carbon and nitrogen properties across wetlands.", fontsize=10)

    # Classic three-line table: ONLY 3 horizontal rules, ZERO vertical rules
    page.draw_line((60, 95), (500, 95), color=(0, 0, 0), width=1.2)
    page.draw_line((60, 118), (500, 118), color=(0, 0, 0), width=0.8)
    page.draw_line((60, 196), (500, 196), color=(0, 0, 0), width=1.2)

    cols_x = [65, 175, 285, 395]
    rows = [
        ["Site", "SOC_g_kg", "TN_g_kg", "BD_g_cm3"],
        ["Marsh", "52.4", "4.12", "0.86"],
        ["Meadow", "31.8", "2.75", "1.14"],
        ["Forest", "44.1", "3.40", "0.95"],
    ]
    ys = [110, 138, 162, 186]
    for y, row in zip(ys, rows):
        for x, val in zip(cols_x, row):
            page.insert_text((x, y), val, fontsize=10)

    doc.save(pdf_path)
    doc.close()

    report = inspect_pdf_figures(pdf_path, tmp_path / "tbl_out", dpi=150, extract_tables=True)
    assert report["table_count"] >= 1, "Three-line borderless table was missed"
    t0 = report["tables"][0]
    assert t0["cols"] >= 4
    assert t0["rows"] >= 4
    csv_text = Path(t0["csv_path"]).read_text(encoding="utf-8")
    assert "Marsh" in csv_text and "52.4" in csv_text and "0.86" in csv_text


# ---------------------------------------------------------------------------
# 3. Filled Thin-Rect Axes + White/Gray/Black Vector Bars + Compound/Short/Colored Error Bars (F3, F4, F6)
# ---------------------------------------------------------------------------


def test_filled_thin_rect_axes_grayscale_white_vector_bars_and_compound_colored_error_bars(tmp_path: Path) -> None:
    pdf_path = tmp_path / "vector_gray_bars.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=460, height=320)

    ax_l, ax_r, ax_t, ax_b = 80.0, 400.0, 40.0, 240.0  # y_span = 200 pt for data 0..100 (2 pt per unit)

    def y_to_pt(v: float) -> float:
        return ax_b - (v / 100.0) * (ax_b - ax_t)

    # Axes drawn as FILLED thin rectangles (stroke=None, Origin/Illustrator style!)
    page.draw_rect(pymupdf.Rect(ax_l - 0.5, ax_t, ax_l + 0.5, ax_b), color=None, fill=(0, 0, 0))
    page.draw_rect(pymupdf.Rect(ax_l, ax_b - 0.5, ax_r, ax_b + 0.5), color=None, fill=(0, 0, 0))

    # Y ticks: 0, 20, 40, 60, 80, 100
    for val in (0, 20, 40, 60, 80, 100):
        yp = y_to_pt(val)
        page.draw_line((ax_l - 4, yp), (ax_l, yp), color=(0, 0, 0), width=0.8)
        page.insert_text((ax_l - 28, yp + 3.5), str(val), fontsize=9)

    # 4 bars: White outlined (separate 4-line border + white fill), Light gray, Dark gray, Pure black
    specs = [
        # (cx, val, err, label, mode)
        (130.0, 42.0, 8.0, "Wetland", "white_outlined_compound_tcap"),
        (205.0, 65.0, 1.0, "Upland", "light_gray_short_err"),  # 1.0 unit = 2.0 pt < old 3.0 pt floor!
        (280.0, 50.0, 10.0, "Meadow", "dark_gray_colored_err"),
        (355.0, 74.0, 6.0, "Forest", "black_compound_tcap"),
    ]
    half_w = 18.0

    for cx, val, err, lbl, mode in specs:
        y_top = y_to_pt(val)
        rect = pymupdf.Rect(cx - half_w, y_top, cx + half_w, ax_b)
        if mode == "white_outlined_compound_tcap":
            # White fill rect + separate 4-line dark border (Origin/SigmaPlot pattern)
            page.draw_rect(rect, color=None, fill=(1.0, 1.0, 1.0))
            page.draw_line((rect.x0, rect.y0), (rect.x1, rect.y0), color=(0, 0, 0), width=1.0)
            page.draw_line((rect.x0, rect.y1), (rect.x1, rect.y1), color=(0, 0, 0), width=1.0)
            page.draw_line((rect.x0, rect.y0), (rect.x0, rect.y1), color=(0, 0, 0), width=1.0)
            page.draw_line((rect.x1, rect.y0), (rect.x1, rect.y1), color=(0, 0, 0), width=1.0)
            # Compound multi-segment T-cap error bar in ONE shape/path
            sh = page.new_shape()
            sh.draw_line((cx, y_to_pt(val + err)), (cx, y_to_pt(val - err)))
            sh.draw_line((cx - 5, y_to_pt(val + err)), (cx + 5, y_to_pt(val + err)))
            sh.draw_line((cx - 5, y_to_pt(val - err)), (cx + 5, y_to_pt(val - err)))
            sh.finish(color=(0, 0, 0), width=1.0)
            sh.commit()
        elif mode == "light_gray_short_err":
            page.draw_rect(rect, color=(0, 0, 0), fill=(0.75, 0.75, 0.75), width=0.8)
            # Short upper-only error bar: 2.0 pt tall (< old 3.0 pt hardcoded limit)
            page.draw_line((cx, y_top), (cx, y_to_pt(val + err)), color=(0, 0, 0), width=0.9)
            page.draw_line((cx - 4, y_to_pt(val + err)), (cx + 4, y_to_pt(val + err)), color=(0, 0, 0), width=0.9)
        elif mode == "dark_gray_colored_err":
            page.draw_rect(rect, color=(0, 0, 0), fill=(0.35, 0.35, 0.35), width=0.8)
            # Colored (red) compound T-cap error bar
            sh = page.new_shape()
            sh.draw_line((cx, y_to_pt(val + err)), (cx, y_to_pt(val - err)))
            sh.draw_line((cx - 5, y_to_pt(val + err)), (cx + 5, y_to_pt(val + err)))
            sh.draw_line((cx - 5, y_to_pt(val - err)), (cx + 5, y_to_pt(val - err)))
            sh.finish(color=(0.82, 0.12, 0.12), width=1.0)
            sh.commit()
        else:
            page.draw_rect(rect, color=None, fill=(0.0, 0.0, 0.0))
            sh = page.new_shape()
            sh.draw_line((cx, y_top), (cx, y_to_pt(val + err)))
            sh.draw_line((cx - 5, y_to_pt(val + err)), (cx + 5, y_to_pt(val + err)))
            sh.finish(color=(0, 0, 0), width=1.0)
            sh.commit()

        page.insert_text((cx - 16, ax_b + 16), lbl, fontsize=9)

    doc.save(pdf_path)
    doc.close()

    res = extract_pdf_vector_plot(
        pdf_path,
        page_number=1,
        output_csv=tmp_path / "gray_bars.csv",
        verify_image=tmp_path / "gray_bars_verify.png",
    )
    assert res["success"] is True, res
    assert res["bar_count"] == 4, f"Expected 4 bars (incl. white & black), got {res['bar_count']}: {res['bars']}"
    assert res["y_fit_r2"] >= 0.999
    assert Path(res["verify_image"]).is_file()

    by_cat = {b["category"]: b for b in res["bars"]}
    for _, val, err, lbl, _ in specs:
        assert lbl in by_cat, f"Missing category {lbl} in {by_cat}"
        assert abs(by_cat[lbl]["value"] - val) < 0.6, f"{lbl} value mismatch: {by_cat[lbl]}"
        assert "err_plus" in by_cat[lbl], f"{lbl} missing error bar: {by_cat[lbl]}"
        assert abs(by_cat[lbl]["err_plus"] - err) < 0.6, f"{lbl} err_plus mismatch: {by_cat[lbl]}"

    # Single-type bar CSV must remain backward compatible (no element_type column)
    header = Path(res["output_csv"]).read_text(encoding="utf-8").splitlines()[0]
    assert "element_type" not in header
    assert "category,series,value" in header


# ---------------------------------------------------------------------------
# 4. Horizontal Vector Bar Chart + Top X-Axis + Horizontal Error Bars (F5)
# ---------------------------------------------------------------------------


def test_horizontal_vector_bar_chart_with_top_x_axis_and_horiz_error_bars(tmp_path: Path) -> None:
    pdf_path = tmp_path / "horiz_bars.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=460, height=320)

    ax_l, ax_r, ax_t, ax_b = 100.0, 400.0, 60.0, 260.0  # x_span = 300 pt for 0..60 (5 pt per unit)

    def x_to_pt(v: float) -> float:
        return ax_l + (v / 60.0) * (ax_r - ax_l)

    # Top X-axis + left Y-axis (soil depth profile style)
    page.draw_line((ax_l, ax_t), (ax_r, ax_t), color=(0, 0, 0), width=1.0)
    page.draw_line((ax_l, ax_t), (ax_l, ax_b), color=(0, 0, 0), width=1.0)

    for val in (0, 15, 30, 45, 60):
        xp = x_to_pt(val)
        page.draw_line((xp, ax_t - 4), (xp, ax_t), color=(0, 0, 0), width=0.8)
        page.insert_text((xp - 6, ax_t - 8), str(val), fontsize=9)

    bars_spec = [
        (105.0, 48.0, 4.5, "0-10", (0.2, 0.5, 0.8), "stroked"),
        (160.0, 32.0, 3.0, "10-20", (0.55, 0.55, 0.55), "filled_capsule"),
        (215.0, 18.0, 2.5, "20-40", (0.15, 0.15, 0.15), "stroked"),
    ]
    half_h = 14.0
    for cy, val, err, lbl, fill_rgb, emode in bars_spec:
        x_tip = x_to_pt(val)
        page.draw_rect(pymupdf.Rect(ax_l, cy - half_h, x_tip, cy + half_h), color=(0, 0, 0), fill=fill_rgb, width=0.7)
        if emode == "stroked":
            sh = page.new_shape()
            sh.draw_line((x_to_pt(val - err), cy), (x_to_pt(val + err), cy))
            sh.draw_line((x_to_pt(val + err), cy - 4), (x_to_pt(val + err), cy + 4))
            sh.draw_line((x_to_pt(val - err), cy - 4), (x_to_pt(val - err), cy + 4))
            sh.finish(color=(0, 0, 0), width=0.9)
            sh.commit()
        else:
            # Filled thin horizontal bar error capsule (stroke=None, fill=(0,0,0))
            page.draw_rect(
                pymupdf.Rect(x_to_pt(val), cy - 0.5, x_to_pt(val + err), cy + 0.5),
                color=None,
                fill=(0, 0, 0),
            )
            page.draw_rect(
                pymupdf.Rect(x_to_pt(val + err) - 0.5, cy - 4, x_to_pt(val + err) + 0.5, cy + 4),
                color=None,
                fill=(0, 0, 0),
            )
        page.insert_text((ax_l - 42, cy + 3.5), lbl, fontsize=9)

    doc.save(pdf_path)
    doc.close()

    res = extract_pdf_vector_plot(
        pdf_path,
        page_number=1,
        output_csv=tmp_path / "horiz_bars.csv",
        verify_image=tmp_path / "horiz_bars_verify.png",
    )
    assert res["success"] is True, res
    assert res["bar_orientation"] == "horizontal"
    assert res["x_fit_r2"] >= 0.999
    assert res["bar_count"] == 3
    assert Path(res["verify_image"]).is_file()

    by_cat = {b["category"]: b for b in res["bars"]}
    for _, val, err, lbl, _, _ in bars_spec:
        assert lbl in by_cat, f"Missing horizontal category {lbl}: {by_cat}"
        assert abs(by_cat[lbl]["value"] - val) < 0.6
        assert "err_plus" in by_cat[lbl], f"Missing horizontal error bar for {lbl}: {by_cat[lbl]}"
        assert abs(by_cat[lbl]["err_plus"] - err) < 0.6


# ---------------------------------------------------------------------------
# 5. Log-Scale Vector Axis & Scientific Notation Ticks
# ---------------------------------------------------------------------------


def test_log_scale_vector_axis_and_scientific_notation_ticks(tmp_path: Path) -> None:
    # Unit checks for _parse_number scientific / superscript / comma / percent forms
    assert _parse_number("10^3") == pytest.approx(1000.0)
    assert _parse_number("10^-2") == pytest.approx(0.01)
    assert _parse_number("10^{-1}") == pytest.approx(0.1)
    assert _parse_number("10⁻²") == pytest.approx(0.01)
    assert _parse_number("10³") == pytest.approx(1000.0)
    assert _parse_number("1.0E+04") == pytest.approx(10000.0)
    assert _parse_number("1,250") == pytest.approx(1250.0)
    assert _parse_number("45%") == pytest.approx(45.0)
    assert _parse_number("−12.5") == pytest.approx(-12.5)

    # Synthetic semilogy vector plot rendered with matplotlib into PDF
    pdf_path = tmp_path / "log_curve.pdf"
    fig, ax = plt.subplots(figsize=(6.0, 4.2))
    xs = np.linspace(0.0, 100.0, 41)
    ys = 10.0 ** (1.0 + 0.02 * xs)  # 10^1 at x=0 -> 10^3 at x=100
    ax.semilogy(xs, ys, color="#1f77b4", linewidth=2.2)
    ax.set_xlim(0, 100)
    ax.set_ylim(1, 1e4)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_yticks([1, 10, 100, 1000, 10000])
    fig.savefig(pdf_path)
    plt.close(fig)

    res = extract_pdf_vector_plot(
        pdf_path,
        page_number=1,
        output_csv=tmp_path / "log_curve.csv",
        verify_image=tmp_path / "log_curve_verify.png",
    )
    assert res["success"] is True, res
    assert res["y_scale"] == "log"
    assert res["y_fit_r2"] >= 0.995
    assert res["x_fit_r2"] >= 0.995
    assert res["curve_point_count"] >= 35
    assert Path(res["verify_image"]).is_file()

    rel_errs = [abs(r["y"] - 10.0 ** (1.0 + 0.02 * r["x"])) / (10.0 ** (1.0 + 0.02 * r["x"])) for r in res["curves"]]
    assert float(np.median(rel_errs)) < 0.03
    assert float(np.max(rel_errs)) < 0.06


# ---------------------------------------------------------------------------
# 6. Bezier Curve (op=="c"), Monochrome Black Curve, Watermark Rejection & Multi-Panel Tie-Break (F7)
# ---------------------------------------------------------------------------


def test_bezier_monochrome_curve_watermark_filtering_and_multipanel_tiebreak(tmp_path: Path) -> None:
    pdf_path = tmp_path / "bezier_mono_watermark.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=460, height=500)

    # Top panel frame: x=[70..390] (0..100), y=[40..220] (0..100)
    ax_l, ax_r, ax_t, ax_b = 70.0, 390.0, 40.0, 220.0

    def to_pt(xv: float, yv: float) -> tuple[float, float]:
        return (
            ax_l + (xv / 100.0) * (ax_r - ax_l),
            ax_b - (yv / 100.0) * (ax_b - ax_t),
        )

    # Diagonal faint pastel-green CNKI-like watermark behind plot (MUST be ignored!)
    wm = page.new_shape()
    wm.draw_polyline([to_pt(5, 10), to_pt(35, 45), to_pt(65, 65), to_pt(95, 92)])
    wm.finish(color=(0.88, 0.98, 0.88), width=4.0)
    wm.commit()

    # Top panel axes + ticks
    page.draw_line((ax_l, ax_t), (ax_l, ax_b), color=(0, 0, 0), width=1.0)
    page.draw_line((ax_l, ax_b), (ax_r, ax_b), color=(0, 0, 0), width=1.0)
    for v in (0, 25, 50, 75, 100):
        xp, yp = to_pt(v, v)
        lbl = str(v)
        half_w = pymupdf.get_text_length(lbl, fontsize=9) / 2.0
        page.insert_text((ax_l - 28, yp + 3.5), lbl, fontsize=9)
        page.insert_text((xp - half_w, ax_b + 14), lbl, fontsize=9)

    # Monochrome BLACK cubic Bezier curve: P0=(0,20), P1=(33,80), P2=(67,80), P3=(100,20)
    p0, p1, p2, p3 = to_pt(0, 20), to_pt(33, 80), to_pt(67, 80), to_pt(100, 20)
    sh = page.new_shape()
    sh.draw_bezier(p0, p1, p2, p3)
    sh.finish(color=(0, 0, 0), width=1.5)
    sh.commit()

    # Lower panel immediately below to test multi-panel axis connectivity tie-breaker
    page.draw_line((ax_l, 260), (ax_r, 260), color=(0, 0, 0), width=1.2)
    page.draw_line((ax_l, 260), (ax_l, 420), color=(0, 0, 0), width=1.0)
    page.insert_text((ax_l - 28, 263), "999", fontsize=9)

    doc.save(pdf_path)
    doc.close()

    # Intentionally slightly loose crop reaching y_norm=0.56 (past y=260 lower panel top spine!)
    res = extract_pdf_vector_plot(
        pdf_path,
        page_number=1,
        rect_norm=[0.02, 0.02, 0.96, 0.56],
        output_csv=tmp_path / "bezier_mono.csv",
        verify_image=tmp_path / "bezier_mono_verify.png",
    )
    assert res["success"] is True, res
    assert res["y_fit_r2"] >= 0.999 and res["x_fit_r2"] >= 0.999
    # Only the black Bezier curve should be extracted, NOT the faint green watermark
    series_names = {r["series"] for r in res["curves"]}
    assert all(s.startswith("#000000") for s in series_names), f"Unexpected watermark/extra series: {series_names}"
    assert res["curve_point_count"] >= 8, "Bezier curve was not sampled into interior points"

    # At midpoint t=0.5 on P0=(0,20), P1=(33,80), P2=(67,80), P3=(100,20): x=50, y=65
    mid_pts = [r for r in res["curves"] if 42.0 <= r["x"] <= 58.0]
    assert mid_pts, "No interior sampled Bezier points around x=50"
    mid_y = float(np.median([r["y"] for r in mid_pts]))
    assert abs(mid_y - 65.0) < 2.5, f"Bezier arch midpoint wrong: {mid_y}"


# ---------------------------------------------------------------------------
# 7. Combined Bar + Curve Vector Panel CSV Export
# ---------------------------------------------------------------------------


def test_combined_bar_and_curve_vector_panel_csv_export(tmp_path: Path) -> None:
    pdf_path = tmp_path / "combined_bar_curve.pdf"
    fig, ax = plt.subplots(figsize=(6.2, 4.2))
    xs = np.array([10.0, 30.0, 50.0, 70.0, 90.0])
    bars_y = np.array([25.0, 45.0, 60.0, 52.0, 38.0])
    curve_x = np.linspace(5.0, 95.0, 37)
    curve_y = 20.0 + 0.65 * curve_x
    ax.bar(xs, bars_y, width=10.0, color="#4c72b0", edgecolor="black", linewidth=0.8)
    ax.plot(curve_x, curve_y, color="#dd3333", linewidth=2.2)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xticks([0, 20, 40, 60, 80, 100])
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    fig.savefig(pdf_path)
    plt.close(fig)

    csv_path = tmp_path / "combined.csv"
    res = extract_pdf_vector_plot(
        pdf_path,
        page_number=1,
        output_csv=csv_path,
        verify_image=tmp_path / "combined_verify.png",
    )
    assert res["success"] is True, res
    assert res["bar_count"] == 5
    assert res["curve_point_count"] >= 30
    assert csv_path.is_file()

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert "element_type" in rows[0]
    types = {r["element_type"] for r in rows}
    assert types == {"bar", "curve"}
    bar_rows = [r for r in rows if r["element_type"] == "bar"]
    curve_rows = [r for r in rows if r["element_type"] == "curve"]
    assert len(bar_rows) == 5
    assert len(curve_rows) >= 30


# ---------------------------------------------------------------------------
# 8. Raster exclude_boxes Masking & Open L-Axis detect_plot_box (F9, F10)
# ---------------------------------------------------------------------------


def test_raster_exclude_boxes_and_open_l_axis_plot_box(tmp_path: Path) -> None:
    # A. Bar chart with in-plot legend + open L-shaped axes (top/right spines hidden)
    img_path = tmp_path / "bars_with_legend.png"
    fig, ax = plt.subplots(figsize=(6.4, 4.2), dpi=180)
    cats = ["G1", "G2", "G3", "G4"]
    x = np.arange(len(cats))
    w = 0.34
    y_a = [22.0, 48.0, 35.0, 66.0]
    y_b = [30.0, 54.0, 42.0, 72.0]
    ax.bar(x - w / 2, y_a, width=w, color=(0.12, 0.47, 0.71), label="Year 2000")
    ax.bar(x + w / 2, y_b, width=w, color=(0.84, 0.15, 0.16), label="Year 2020")
    ax.set_xticks(x)
    ax.set_xticklabels(cats)
    ax.set_ylim(0, 100)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", frameon=True)
    fig.savefig(img_path, dpi=180)
    plt.close(fig)

    rgb = load_image_rgb(img_path)
    box_info = detect_plot_box(rgb)
    box = box_info["plot_box"]
    # Open L-axis fix: right edge must cover the entire 4th group (not truncate at tall bar edges)
    assert box[2] > rgb.shape[1] * 0.80, f"Open L-axis plot_box truncated right edge: {box} (width={rgb.shape[1]})"

    cal = AxisCalibration(box[0], box[2], box[1], box[3], -0.5, 3.5, 0, 100)
    series = [
        {"name": "Year 2000", "color": [31, 119, 180], "tolerance": 25},
        {"name": "Year 2020", "color": [214, 39, 40], "tolerance": 25},
    ]

    # Mask top-left in-plot legend region
    legend_box = [box[0] + 4, box[1] + 2, box[0] + int((box[2] - box[0]) * 0.38), box[1] + int((box[3] - box[1]) * 0.32)]
    bars_clean = extract_bar_chart(
        rgb,
        cal,
        series_list=series,
        detect_error_bars=False,
        category_labels=cats,
        exclude_boxes=[legend_box],
        require_baseline_anchor=True,
    )
    assert len(bars_clean) == 8, f"Expected 8 bars with legend masked, got {len(bars_clean)}"
    a_vals = [b["value"] for b in bars_clean if b["series"] == "Year 2000"]
    b_vals = [b["value"] for b in bars_clean if b["series"] == "Year 2020"]
    np.testing.assert_allclose(a_vals, y_a, atol=2.5)
    np.testing.assert_allclose(b_vals, y_b, atol=2.5)

    # Verify curve + scatter exclude_boxes: place a fake red block & red text inside plot frame
    sc_img = tmp_path / "scatter_annot.png"
    fig, ax = plt.subplots(figsize=(5.5, 4.0), dpi=180)
    sx = [15.0, 35.0, 55.0, 75.0, 90.0]
    sy = [20.0, 40.0, 58.0, 72.0, 86.0]
    ax.scatter(sx, sy, s=80, color=(0.12, 0.12, 0.12))
    ax.text(12, 84, "y=0.8x+10, R2=0.98", fontsize=11, color=(0.12, 0.12, 0.12))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    fig.savefig(sc_img, dpi=180)
    plt.close(fig)

    srgb = load_image_rgb(sc_img)
    sbox = detect_plot_box(srgb)["plot_box"]
    scal = AxisCalibration(sbox[0], sbox[2], sbox[1], sbox[3], 0, 100, 0, 100)
    annot_box = [
        sbox[0] + int((sbox[2] - sbox[0]) * 0.05),
        sbox[1] + int((sbox[3] - sbox[1]) * 0.04),
        sbox[0] + int((sbox[2] - sbox[0]) * 0.62),
        sbox[1] + int((sbox[3] - sbox[1]) * 0.25),
    ]
    pts_unmasked = extract_scatter_points(
        srgb, scal, series_list=[{"name": "obs", "color": [30, 30, 30], "tolerance": 25}]
    )
    pts_masked = extract_scatter_points(
        srgb,
        scal,
        series_list=[{"name": "obs", "color": [30, 30, 30], "tolerance": 25}],
        exclude_boxes=[annot_box],
    )
    assert len(pts_unmasked) > 5, "Expected annotation text to create false positives when unmasked"
    assert len(pts_masked) == 5, f"Expected exact 5 scatter points when masked, got {len(pts_masked)}"
    np.testing.assert_allclose([p["x"] for p in pts_masked], sx, atol=2.0)
    np.testing.assert_allclose([p["y"] for p in pts_masked], sy, atol=2.0)

    # Curve exclusion check: legend swatch matching curve color inside plot top-left must not distort curve
    cv_img = tmp_path / "curve_legend.png"
    fig, ax = plt.subplots(figsize=(5.5, 4.0), dpi=180)
    cx = np.linspace(0, 100, 200)
    ax.plot(cx, 18.0 + 0.50 * cx, color=(0.12, 0.47, 0.71), linewidth=2.6, label="Model fit")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.legend(loc="upper left", frameon=True)
    fig.savefig(cv_img, dpi=180)
    plt.close(fig)

    crgb = load_image_rgb(cv_img)
    cbox = detect_plot_box(crgb)["plot_box"]
    ccal = AxisCalibration(cbox[0], cbox[2], cbox[1], cbox[3], 0, 100, 0, 100)
    cleg = [cbox[0] + 4, cbox[1] + 4, cbox[0] + int((cbox[2] - cbox[0]) * 0.40), cbox[1] + int((cbox[3] - cbox[1]) * 0.25)]
    crows = extract_multi_curves(
        crgb,
        ccal,
        series_list=[{"name": "fit", "color": [31, 119, 180], "tolerance": 25}],
        samples=41,
        exclude_boxes=[cleg],
    )
    assert len(crows) >= 35
    rmse = float(np.sqrt(np.mean([(r["y"] - (18.0 + 0.50 * r["x"])) ** 2 for r in crows])))
    assert rmse < 2.0, f"Curve RMSE polluted by legend: {rmse}"
    v_path = render_verification_overlay(crgb, ccal, tmp_path / "curve_excl_verify.png", curves=crows, exclude_boxes=[cleg])
    assert v_path.is_file()


# ---------------------------------------------------------------------------
# 9. Raster White Outlined, Gray & Black Bars + Floating Significance Letters (F10)
# ---------------------------------------------------------------------------


def test_raster_outlined_white_gray_black_bars_without_letter_contamination(tmp_path: Path) -> None:
    img_path = tmp_path / "white_gray_black_bars.png"
    fig, ax = plt.subplots(figsize=(6.8, 4.4), dpi=180)
    groups = ["T1", "T2", "T3"]
    x = np.arange(len(groups))
    w = 0.24
    y_blk = [32.0, 55.0, 44.0]
    y_gry = [46.0, 68.0, 58.0]
    y_wht = [28.0, 41.0, 62.0]

    ax.bar(x - w, y_blk, width=w, color="#050505", edgecolor="black", linewidth=1.2)
    ax.bar(x, y_gry, width=w, color="#9a9a9a", edgecolor="black", linewidth=1.2)
    ax.bar(x + w, y_wht, width=w, color="#ffffff", edgecolor="black", linewidth=1.3)

    # Add floating black significance letters above bars (must NOT be extracted as bars!)
    for idx in range(len(groups)):
        ax.text(x[idx] - w, y_blk[idx] + 6, "A", ha="center", va="bottom", fontsize=11, fontweight="bold", color="black")
        ax.text(x[idx], y_gry[idx] + 6, "B", ha="center", va="bottom", fontsize=11, fontweight="bold", color="black")
        ax.text(x[idx] + w, y_wht[idx] + 6, "C", ha="center", va="bottom", fontsize=11, fontweight="bold", color="black")

    ax.set_xticks(x)
    ax.set_xticklabels(groups)
    ax.set_ylim(0, 100)
    fig.savefig(img_path, dpi=180)
    plt.close(fig)

    rgb = load_image_rgb(img_path)
    box = detect_plot_box(rgb)["plot_box"]
    cal = AxisCalibration(box[0], box[2], box[1], box[3], -0.5, 2.5, 0, 100)

    bars = extract_bar_chart(
        rgb,
        cal,
        series_list=[
            {"name": "Black", "color": [5, 5, 5], "tolerance": 18},
            {"name": "Gray", "color": [154, 154, 154], "tolerance": 18},
            {"name": "White", "color": [255, 255, 255], "bar_mode": "outlined"},
        ],
        detect_error_bars=False,
        category_labels=groups,
        bar_mode="auto",
        require_baseline_anchor=True,
    )
    blk = [b for b in bars if b["series"] == "Black"]
    gry = [b for b in bars if b["series"] == "Gray"]
    wht = [b for b in bars if b["series"] == "White"]
    assert len(blk) == 3, f"Black bars wrong count (letter leak?): {blk}"
    assert len(gry) == 3, f"Gray bars wrong count: {gry}"
    assert len(wht) == 3, f"White outlined bars wrong count: {wht}"
    np.testing.assert_allclose([b["value"] for b in blk], y_blk, atol=2.5)
    np.testing.assert_allclose([b["value"] for b in gry], y_gry, atol=2.5)
    np.testing.assert_allclose([b["value"] for b in wht], y_wht, atol=2.5)
    assert render_verification_overlay(rgb, cal, tmp_path / "wgb_verify.png", bars=bars).is_file()


# ---------------------------------------------------------------------------
# 10. Confidence Ribbon Extraction (Core + CLI --type ribbon + MCP) (F11)
# ---------------------------------------------------------------------------


def test_confidence_ribbon_extraction_cli_and_mcp(tmp_path: Path) -> None:
    img_path = tmp_path / "ci_ribbon.png"
    fig, ax = plt.subplots(figsize=(6.0, 4.2), dpi=180)
    xs = np.linspace(5.0, 95.0, 180)
    y_mid = 25.0 + 0.50 * xs
    y_lo = y_mid - 10.0
    y_hi = y_mid + 12.0
    ax.fill_between(xs, y_lo, y_hi, color=(0.76, 0.76, 0.76), alpha=1.0)
    ax.plot(xs, y_mid, color=(0.12, 0.47, 0.71), linewidth=2.2)
    ax.text(8, 86, "R2 = 0.84, p < 0.001", fontsize=10, color="black")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    fig.savefig(img_path, dpi=180)
    plt.close(fig)

    rgb = load_image_rgb(img_path)
    box = detect_plot_box(rgb)["plot_box"]
    cal_dict = {
        "x_pixel_min": box[0],
        "x_pixel_max": box[2],
        "y_pixel_top": box[1],
        "y_pixel_bottom": box[3],
        "x_data_min": 0.0,
        "x_data_max": 100.0,
        "y_data_min": 0.0,
        "y_data_max": 100.0,
    }
    cal = AxisCalibration.from_dict(cal_dict)
    excl = [[box[0] + 4, box[1] + 4, box[0] + int((box[2] - box[0]) * 0.45), box[1] + int((box[3] - box[1]) * 0.22)]]
    series_list = [
        {"name": "ci95", "color": [194, 194, 194], "tolerance": 16, "line_color": [31, 119, 180], "line_tolerance": 25}
    ]

    # Direct extractor
    rows = extract_curve_band(rgb, cal, series_list=series_list, samples=41, exclude_boxes=excl)
    assert len(rows) == 41
    for r in rows:
        assert r["y_low"] < r["y_mid"] < r["y_high"]
    mid_rmse = float(np.sqrt(np.mean([(r["y_mid"] - (25.0 + 0.50 * r["x"])) ** 2 for r in rows])))
    lo_rmse = float(np.sqrt(np.mean([(r["y_low"] - (15.0 + 0.50 * r["x"])) ** 2 for r in rows])))
    hi_rmse = float(np.sqrt(np.mean([(r["y_high"] - (37.0 + 0.50 * r["x"])) ** 2 for r in rows])))
    assert mid_rmse < 2.0 and lo_rmse < 2.5 and hi_rmse < 2.5

    # CLI --type ribbon + --json-out
    cfg_path = tmp_path / "ribbon_job.json"
    cfg_path.write_text(
        json.dumps({"calibration": cal_dict, "series_list": series_list, "samples": 31, "exclude_boxes": excl}),
        encoding="utf-8",
    )
    cli_csv = tmp_path / "ribbon_cli.csv"
    cli_verify = tmp_path / "ribbon_cli_verify.png"
    cli_json = tmp_path / "ribbon_cli.json"
    rc = cli_main(
        [
            "extract",
            str(img_path),
            "--type",
            "ribbon",
            "--config",
            str(cfg_path),
            "--out-csv",
            str(cli_csv),
            "--verify",
            str(cli_verify),
            "--json-out",
            str(cli_json),
        ]
    )
    assert rc == 0
    assert cli_csv.is_file() and cli_verify.is_file() and cli_json.is_file()
    header = cli_csv.read_text(encoding="utf-8").splitlines()[0]
    assert header == "series,x,y_low,y_mid,y_high"

    # MCP extract_chart_series(chart_type="ribbon")
    mcp_res = extract_chart_series(
        str(img_path),
        chart_type="ribbon",
        calibration=cal_dict,
        series_list=series_list,
        samples=25,
        exclude_boxes=excl,
        output_csv=str(tmp_path / "ribbon_mcp.csv"),
        verify_image=str(tmp_path / "ribbon_mcp_verify.png"),
    )
    assert mcp_res["chart_type"] == "ribbon"
    assert mcp_res["record_count"] == 25
    assert Path(mcp_res["output_csv"]).is_file()
    assert Path(mcp_res["verify_image"]).is_file()


# ---------------------------------------------------------------------------
# 11. Boxplot Points Metadata (group/stat) & Windows UTF-8 CLI Safety (F8, F11)
# ---------------------------------------------------------------------------


def test_boxplot_points_metadata_and_windows_utf8_cli_safety(tmp_path: Path) -> None:
    # A. Boxplot group/stat metadata preserved across core, CLI, and MCP
    img_path = tmp_path / "box_dummy.png"
    fig, ax = plt.subplots(figsize=(4.5, 3.5), dpi=120)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 100)
    fig.savefig(img_path, dpi=120)
    plt.close(fig)

    rgb = load_image_rgb(img_path)
    box = detect_plot_box(rgb)["plot_box"]
    cal = AxisCalibration(box[0], box[2], box[1], box[3], 0.0, 10.0, 0.0, 100.0)
    cal_dict = cal.to_dict()

    px_x, px_ys = cal.data_to_pixel(np.array([2.0] * 5), np.array([10.0, 25.0, 50.0, 75.0, 90.0]))
    stats = ["min", "q1", "median", "q3", "max"]
    pixel_points = [
        {"series": "SOC", "group": "Swamp", "stat": st, "x_pixel": float(x), "y_pixel": float(y)}
        for st, x, y in zip(stats, px_x, px_ys)
    ]

    direct = digitize_pixel_points(pixel_points, cal)
    assert [r["group"] for r in direct] == ["Swamp"] * 5
    assert [r["stat"] for r in direct] == stats
    np.testing.assert_allclose([r["y"] for r in direct], [10.0, 25.0, 50.0, 75.0, 90.0], atol=1e-5)

    mcp_out = digitize_agent_points(
        str(img_path),
        calibration=cal_dict,
        pixel_points=pixel_points,
        output_csv=str(tmp_path / "boxplot_mcp.csv"),
        verify_image=str(tmp_path / "boxplot_mcp_verify.png"),
    )
    assert mcp_out["record_count"] == 5
    with Path(mcp_out["output_csv"]).open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.DictReader(fh))
    assert "group" in csv_rows[0] and "stat" in csv_rows[0]
    assert [r["stat"] for r in csv_rows] == stats
    assert all(r["group"] == "Swamp" for r in csv_rows)

    # B. Windows UTF-8 safety: CLI without PYTHONUTF8=1 on PDF containing '\ufb01', '\u2212', and CJK
    utf8_pdf = tmp_path / "utf8_traps.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=400)
    page.draw_rect(pymupdf.Rect(50, 50, 250, 180), color=(0, 0, 0), width=1.0)
    page.insert_text((50, 200), "Figure 1. Significant NO3\u2212 response (\ufb01eld study).", fontsize=10)
    _insert_text_cjk_safe(page, (50, 225), "图1 湿地硝态氮特征", fontsize=10)
    doc.save(utf8_pdf)
    doc.close()

    json_out = tmp_path / "utf8_inspect.json"
    env = os.environ.copy()
    env.pop("PYTHONUTF8", None)
    env["PYTHONIOENCODING"] = "gbk"  # Force legacy Windows GBK pipe encoding to prove _ensure_utf8_stdio() handles it
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "graph_digitizer.cli",
            "pdf-inspect",
            str(utf8_pdf),
            "--out-dir",
            str(tmp_path / "utf8_out"),
            "--no-tables",
            "--json-out",
            str(json_out),
        ],
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"CLI crashed under GBK stdio: {proc.stderr.decode('utf-8', errors='replace')}"
    assert json_out.is_file()
    parsed = json.loads(json_out.read_text(encoding="utf-8"))
    assert parsed["page_count"] == 1


# ---------------------------------------------------------------------------
# 12. Optional PySide6 Isolation (Core / CLI / MCP work without PySide6)
# ---------------------------------------------------------------------------


def test_core_cli_mcp_work_without_pyside6_and_gui_raises_crisp_hint() -> None:
    """Block PySide6 in a fresh subprocess and verify core/CLI/MCP succeed while GUI gives an install hint."""
    probe = r"""
import sys
import importlib.abc

class _BlockPySide6(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname == "PySide6" or fullname.startswith("PySide6."):
            raise ModuleNotFoundError("Blocked PySide6 for headless verification")
        return None

sys.meta_path.insert(0, _BlockPySide6())

import graph_digitizer
import graph_digitizer.core
import graph_digitizer.extractors
import graph_digitizer.pdf_extract
import graph_digitizer.cli
import graph_digitizer.mcp_server
import graph_digitizer.gui

assert "PySide6" not in sys.modules

# CLI --help must exit cleanly (SystemExit code 0) without touching PySide6
try:
    graph_digitizer.cli.main(["--help"])
except SystemExit as exc:
    assert exc.code == 0, f"CLI --help exited with {exc.code}"

# Launching GUI without PySide6 must raise crisp ImportError with install hint
try:
    graph_digitizer.gui.main()
except ImportError as exc:
    msg = str(exc)
    assert "PySide6" in msg and "[gui]" in msg, f"Unexpected GUI ImportError: {msg}"
else:
    raise AssertionError("Expected ImportError when launching GUI without PySide6")

print("NO_PYSIDE6_OK")
"""
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"Subprocess failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "NO_PYSIDE6_OK" in proc.stdout


# ---------------------------------------------------------------------------
# 13. High-DPI detect_plot_palette NumPy 2.x int16 Overflow Regression
# ---------------------------------------------------------------------------


def test_detect_plot_palette_high_dpi_no_int16_overflow() -> None:
    """Ensure large high-DPI color regions (>32,767 px per quantized bin) never raise OverflowError."""
    img = np.full((600, 800, 3), 255, dtype=np.uint8)
    # Two adjacent chromatic bins within RGB distance < 48, second bin has >45,000 px (> int16 max 32,767)
    img[20:260, 20:260] = [30, 120, 180]   # 57,600 px
    img[20:260, 280:500] = [50, 132, 195]  # 52,800 px -> merges with first bin!
    palette = detect_plot_palette(img, roi=[0, 0, 799, 599], max_colors=6)
    assert len(palette) >= 1
    assert palette[0]["pixel_count"] >= 100_000

