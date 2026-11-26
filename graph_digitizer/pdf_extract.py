"""PDF paper figure discovery, high-DPI panel cropping, table extraction, and vector plot fast-path.

Enables an agent to start directly from a scientific article PDF:
1. Discover figures, figure captions, vector graphics, and embedded tables.
2. Render high-DPI panel crops + pixel-ruler calibration views for native agent vision.
3. Extract exact numeric data directly from vector PDF plots (matplotlib, ggplot2, Origin,
   Illustrator) when vector paths and tick labels are present, with automatic R^2 >= 0.995
   axis-calibration verification.
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pymupdf

from .core import AxisCalibration, load_image_rgb, write_records_csv
from .extractors import prepare_calibration_view, render_verification_overlay

try:
    import pdfplumber
except ModuleNotFoundError:  # pragma: no cover - optional runtime fallback
    pdfplumber = None


CAPTION_RE = re.compile(
    r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.|Table)\s*[S]?\d+[A-Za-z]?(?:[\.\:\s]|$)",
    re.IGNORECASE,
)
NUMERIC_TICK_RE = re.compile(r"^[+\-−–]?\d+(?:\.\d+)?(?:[eE][+\-−]?\d+)?$")


def _parse_number(token: str) -> float | None:
    s = token.strip().replace("−", "-").replace("–", "-").replace(",", "")
    if not NUMERIC_TICK_RE.match(s):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _merge_rects(rects: list[tuple[float, float, float, float]], gap: float = 24.0) -> list[tuple[float, float, float, float]]:
    """Iteratively merge overlapping or nearby rectangles within ``gap`` points."""
    merged = list(rects)
    changed = True
    while changed:
        changed = False
        out: list[tuple[float, float, float, float]] = []
        used = [False] * len(merged)
        for i, r1 in enumerate(merged):
            if used[i]:
                continue
            x0, y0, x1, y1 = r1
            used[i] = True
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                ax0, ay0, ax1, ay1 = merged[j]
                if not (ax1 + gap < x0 or ax0 - gap > x1 or ay1 + gap < y0 or ay0 - gap > y1):
                    x0 = min(x0, ax0)
                    y0 = min(y0, ay0)
                    x1 = max(x1, ax1)
                    y1 = max(y1, ay1)
                    used[j] = True
                    changed = True
            out.append((x0, y0, x1, y1))
        merged = out
    return merged


def _extract_captions(page: pymupdf.Page) -> list[dict[str, Any]]:
    captions: list[dict[str, Any]] = []
    for block in page.get_text("blocks"):
        if len(block) < 5:
            continue
        x0, y0, x1, y1, text = block[0], block[1], block[2], block[3], str(block[4]).strip()
        if not text:
            continue
        one_line = re.sub(r"\s+", " ", text)
        if CAPTION_RE.match(one_line):
            kind = "table" if one_line.lower().startswith("table") or " table " in one_line[:30].lower() else "figure"
            captions.append(
                {
                    "kind": kind,
                    "text": one_line,
                    "rect_pts": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                }
            )
    return captions


def inspect_pdf_figures(
    pdf_path: str | Path,
    output_dir: str | Path,
    pages: Sequence[int] | None = None,
    dpi: int = 300,
    extract_tables: bool = True,
) -> dict[str, Any]:
    """Scan a PDF paper for figures, captions, vector plots, and tables; export high-DPI crops & CSVs.

    ``pages`` uses 1-based page numbers (None scans all pages).
    """
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(src)
    page_count = len(doc)
    selected_pages = (
        sorted({int(p) for p in pages if 1 <= int(p) <= page_count})
        if pages is not None
        else list(range(1, page_count + 1))
    )

    figures: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    page_previews: list[dict[str, Any]] = []

    plumber_doc = pdfplumber.open(src) if (extract_tables and pdfplumber is not None) else None
    try:
        for pno in selected_pages:
            page = doc[pno - 1]
            pw, ph = float(page.rect.width), float(page.rect.height)
            captions = _extract_captions(page)
            fig_captions = [c for c in captions if c["kind"] == "figure"]
            tbl_captions = [c for c in captions if c["kind"] == "table"]

            # 1. Collect candidate graphic rectangles (embedded images + non-trivial vector drawings)
            raw_rects: list[tuple[float, float, float, float]] = []
            vector_rects: list[tuple[float, float, float, float]] = []

            for img_info in page.get_image_info(xrefs=False):
                bbox = img_info.get("bbox")
                if not bbox:
                    continue
                x0, y0, x1, y1 = [float(v) for v in bbox]
                if (x1 - x0) >= 40 and (y1 - y0) >= 40:
                    raw_rects.append((x0, y0, x1, y1))

            for d in page.get_drawings():
                r = d.get("rect")
                if r is None:
                    continue
                x0, y0, x1, y1 = float(r.x0), float(r.y0), float(r.x1), float(r.y1)
                w, h = x1 - x0, y1 - y0
                # Ignore full-page background fills or tiny hairline page rules
                if w > pw * 0.96 and h > ph * 0.96:
                    continue
                if w < 1.5 and h < 1.5:
                    continue
                # Ignore isolated header/footer rules near top/bottom margins
                if h <= 2.5 and (y0 < ph * 0.06 or y1 > ph * 0.94):
                    continue
                raw_rects.append((x0, y0, x1, y1))
                vector_rects.append((x0, y0, x1, y1))

            merged_regions = _merge_rects(raw_rects, gap=28.0)
            # Keep meaningful chart/figure-sized regions
            fig_regions = [
                r for r in merged_regions if (r[2] - r[0]) >= 90.0 and (r[3] - r[1]) >= 75.0
            ]
            fig_regions.sort(key=lambda r: (r[1], r[0]))

            # Render compact full-page preview when page has figures or captions
            full_preview_path: str | None = None
            if fig_regions or fig_captions:
                preview_file = out_dir / f"page_{pno:02d}_full.png"
                page.get_pixmap(dpi=150, alpha=False).save(preview_file)
                full_preview_path = str(preview_file.resolve())
                page_previews.append(
                    {
                        "page": pno,
                        "preview_png": full_preview_path,
                        "captions": captions,
                    }
                )

            for f_idx, (x0, y0, x1, y1) in enumerate(fig_regions, 1):
                # Expand slightly to include outer axis tick labels and axis titles
                clip = pymupdf.Rect(
                    max(0.0, x0 - 42.0),
                    max(0.0, y0 - 24.0),
                    min(pw, x1 + 24.0),
                    min(ph, y1 + 36.0),
                )
                fig_file = out_dir / f"page_{pno:02d}_fig_{f_idx:02d}.png"
                pix = page.get_pixmap(clip=clip, dpi=int(dpi), alpha=False)
                pix.save(fig_file)

                # Count vector primitives overlapping this region
                vec_count = sum(
                    1
                    for vx0, vy0, vx1, vy1 in vector_rects
                    if not (vx1 < x0 or vx0 > x1 or vy1 < y0 or vy0 > y1)
                )

                # Match nearest figure caption vertically
                matched_caption = ""
                if fig_captions:
                    best_cap = min(
                        fig_captions,
                        key=lambda c: min(abs(c["rect_pts"][1] - y1), abs(y0 - c["rect_pts"][3])),
                    )
                    matched_caption = best_cap["text"]

                figures.append(
                    {
                        "figure_id": f"p{pno}_fig{f_idx}",
                        "page": pno,
                        "image_path": str(fig_file.resolve()),
                        "page_preview_path": full_preview_path,
                        "width_px": pix.width,
                        "height_px": pix.height,
                        "rect_pts": [round(clip.x0, 2), round(clip.y0, 2), round(clip.x1, 2), round(clip.y1, 2)],
                        "rect_norm": [
                            round(clip.x0 / pw, 4),
                            round(clip.y0 / ph, 4),
                            round(clip.x1 / pw, 4),
                            round(clip.y1 / ph, 4),
                        ],
                        "vector_primitive_count": vec_count,
                        "has_vector_paths": vec_count >= 12,
                        "caption": matched_caption,
                    }
                )

            # 2. Extract native text tables via pdfplumber
            if plumber_doc is not None:
                p_page = plumber_doc.pages[pno - 1]
                extracted = p_page.extract_tables() or []
                for t_idx, raw_tbl in enumerate(extracted, 1):
                    cleaned = [
                        [re.sub(r"\s+", " ", (cell or "")).strip() for cell in row]
                        for row in raw_tbl
                        if any((cell or "").strip() for cell in row)
                    ]
                    if len(cleaned) < 2 or max(len(r) for r in cleaned) < 2:
                        continue
                    tbl_csv = out_dir / f"page_{pno:02d}_table_{t_idx:02d}.csv"
                    with tbl_csv.open("w", newline="", encoding="utf-8") as f:
                        csv.writer(f).writerows(cleaned)
                    t_cap = tbl_captions[t_idx - 1]["text"] if t_idx - 1 < len(tbl_captions) else (tbl_captions[0]["text"] if tbl_captions else "")
                    tables.append(
                        {
                            "table_id": f"p{pno}_tbl{t_idx}",
                            "page": pno,
                            "csv_path": str(tbl_csv.resolve()),
                            "rows": len(cleaned),
                            "cols": max(len(r) for r in cleaned),
                            "caption": t_cap,
                            "preview_rows": cleaned[:4],
                        }
                    )
    finally:
        doc.close()
        if plumber_doc is not None:
            plumber_doc.close()

    return {
        "pdf_path": str(src.resolve()),
        "page_count": page_count,
        "pages_scanned": selected_pages,
        "output_dir": str(out_dir.resolve()),
        "figure_count": len(figures),
        "table_count": len(tables),
        "figures": figures,
        "tables": tables,
        "page_previews": page_previews,
    }


def crop_pdf_region(
    pdf_path: str | Path,
    page_number: int,
    rect: Sequence[float],
    output_path: str | Path,
    normalized: bool = True,
    dpi: int = 350,
    make_calibration_view: bool = True,
) -> dict[str, Any]:
    """Render a high-DPI crop of a single figure/panel directly from PDF vector graphics."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")
    if len(rect) != 4:
        raise ValueError("rect must be [x0, y0, x1, y1]")

    doc = pymupdf.open(src)
    try:
        if not (1 <= int(page_number) <= len(doc)):
            raise ValueError(f"page_number {page_number} out of range 1..{len(doc)}")
        page = doc[int(page_number) - 1]
        pw, ph = float(page.rect.width), float(page.rect.height)
        x0, y0, x1, y1 = [float(v) for v in rect]
        if normalized:
            x0, x1 = x0 * pw, x1 * pw
            y0, y1 = y0 * ph, y1 * ph
        x0, x1 = sorted((max(0.0, x0), min(pw, x1)))
        y0, y1 = sorted((max(0.0, y0), min(ph, y1)))
        if x1 <= x0 + 5 or y1 <= y0 + 5:
            raise ValueError("crop rect is empty or too small")

        clip = pymupdf.Rect(x0, y0, x1, y1)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        pix = page.get_pixmap(clip=clip, dpi=int(dpi), alpha=False)
        pix.save(out)
    finally:
        doc.close()

    res: dict[str, Any] = {
        "pdf_path": str(src.resolve()),
        "page": int(page_number),
        "image_path": str(out.resolve()),
        "width_px": pix.width,
        "height_px": pix.height,
        "rect_pts": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
    }
    if make_calibration_view:
        calib_path = out.with_name(f"{out.stem}_calib.png")
        calib = prepare_calibration_view(out, calib_path)
        res["calibration_view_path"] = calib["calibration_view_path"]
        res["suggested_plot_box"] = calib["suggested_plot_box"]
        res["palette"] = calib["palette"]
    return res


def _fit_linear_axis(pairs: list[tuple[float, float]]) -> tuple[float, float, float, int] | None:
    """Fit ``data = slope * coord + intercept``; return ``(slope, intercept, r2, n_used)``."""
    # Deduplicate points that share nearly identical coordinate
    uniq: list[tuple[float, float]] = []
    for coord, val in sorted(pairs, key=lambda p: p[0]):
        if not uniq or abs(coord - uniq[-1][0]) > 2.0:
            uniq.append((coord, val))
    if len(uniq) < 2:
        return None

    def _lsq(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
        xs = np.asarray([p[0] for p in pts], dtype=np.float64)
        ys = np.asarray([p[1] for p in pts], dtype=np.float64)
        if np.ptp(xs) < 1e-6 or np.ptp(ys) < 1e-12:
            return 0.0, float(np.mean(ys)), 0.0
        slope, intercept = np.polyfit(xs, ys, 1)
        pred = slope * xs + intercept
        ss_res = float(np.sum((ys - pred) ** 2))
        ss_tot = float(np.sum((ys - np.mean(ys)) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
        return float(slope), float(intercept), r2

    slope, intercept, r2 = _lsq(uniq)
    if r2 >= 0.995 or len(uniq) == 2:
        return (slope, intercept, r2, len(uniq))

    # Try dropping a single stray numeric label (e.g., panel number or annotation)
    best: tuple[float, float, float, int] | None = None
    for drop_i in range(len(uniq)):
        sub = [p for idx, p in enumerate(uniq) if idx != drop_i]
        s, b, r = _lsq(sub)
        if best is None or r > best[2]:
            best = (s, b, r, len(sub))
    return best


def _rgb_tuple_255(color_float: Sequence[float] | None) -> tuple[int, int, int] | None:
    if not color_float or len(color_float) < 3:
        return None
    return tuple(int(round(max(0.0, min(1.0, float(c))) * 255)) for c in color_float[:3])


def _is_neutral_or_white(rgb: tuple[int, int, int] | None) -> bool:
    if rgb is None:
        return True
    r, g, b = rgb
    if min(r, g, b) > 235:
        return True  # white background
    if max(r, g, b) < 35:
        return True  # black axis/frame
    if max(r, g, b) - min(r, g, b) < 14 and min(r, g, b) > 195:
        return True  # light gray gridline
    return False


def extract_pdf_vector_plot(
    pdf_path: str | Path,
    page_number: int,
    rect_norm: Sequence[float] | None = None,
    output_csv: str | Path | None = None,
    verify_image: str | Path | None = None,
    dpi: int = 250,
) -> dict[str, Any]:
    """Extract publication-grade curve and bar+error-bar data directly from a vector PDF plot.

    Uses PDF vector geometry + embedded tick-label text to calibrate axes automatically
    (requires linear tick regression R^2 >= 0.995) and reads exact vector vertices / bar heights.
    Falls back cleanly with ``success=False`` on raster/scanned PDFs.
    """
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")

    doc = pymupdf.open(src)
    try:
        if not (1 <= int(page_number) <= len(doc)):
            raise ValueError(f"page_number {page_number} out of range 1..{len(doc)}")
        page = doc[int(page_number) - 1]
        pw, ph = float(page.rect.width), float(page.rect.height)
        if rect_norm is not None:
            rx0, ry0, rx1, ry1 = [float(v) for v in rect_norm]
            region = pymupdf.Rect(rx0 * pw, ry0 * ph, rx1 * pw, ry1 * ph)
        else:
            region = pymupdf.Rect(0.0, 0.0, pw, ph)

        def _rect_overlaps(r: pymupdf.Rect, box: pymupdf.Rect) -> bool:
            return not (r.x1 < box.x0 or r.x0 > box.x1 or r.y1 < box.y0 or r.y0 > box.y1)

        drawings = [
            d
            for d in page.get_drawings()
            if d.get("rect") is not None and _rect_overlaps(d["rect"], region)
        ]
        if len(drawings) < 4:
            return {
                "success": False,
                "is_vector": False,
                "reason": "Too few vector paths detected; use raster image calibration workflow.",
            }

        # 1. Detect axis box from long horizontal & vertical dark axis lines (or non-full-page plot box rect)
        h_segs: list[tuple[float, float, float]] = []  # (y, x0, x1)
        v_segs: list[tuple[float, float, float]] = []  # (x, y0, y1)
        fallback_h: list[tuple[float, float, float]] = []
        fallback_v: list[tuple[float, float, float]] = []
        for d in drawings:
            stroke = _rgb_tuple_255(d.get("color"))
            is_dark_stroke = stroke is not None and max(stroke) < 110
            for item in d.get("items", []):
                op = item[0]
                if op == "l" and is_dark_stroke:
                    p1, p2 = item[1], item[2]
                    if abs(p1.y - p2.y) <= 1.2 and abs(p2.x - p1.x) >= region.width * 0.25:
                        h_segs.append(((p1.y + p2.y) / 2.0, min(p1.x, p2.x), max(p1.x, p2.x)))
                    elif abs(p1.x - p2.x) <= 1.2 and abs(p2.y - p1.y) >= region.height * 0.20:
                        v_segs.append(((p1.x + p2.x) / 2.0, min(p1.y, p2.y), max(p1.y, p2.y)))
                elif op == "re":
                    rr = item[1]
                    # Skip full-page / full-region canvas background rectangles
                    if rr.width >= region.width * 0.94 and rr.height >= region.height * 0.94:
                        continue
                    if rr.width >= region.width * 0.25 and rr.height >= region.height * 0.20:
                        if is_dark_stroke:
                            h_segs.append((rr.y0, rr.x0, rr.x1))
                            h_segs.append((rr.y1, rr.x0, rr.x1))
                            v_segs.append((rr.x0, rr.y0, rr.y1))
                            v_segs.append((rr.x1, rr.y0, rr.y1))
                        elif d.get("fill") is not None:
                            fallback_h.append((rr.y0, rr.x0, rr.x1))
                            fallback_h.append((rr.y1, rr.x0, rr.x1))
                            fallback_v.append((rr.x0, rr.y0, rr.y1))
                            fallback_v.append((rr.x1, rr.y0, rr.y1))

        if not h_segs:
            h_segs = fallback_h
        if not v_segs:
            v_segs = fallback_v

        if not h_segs or not v_segs:
            return {
                "success": False,
                "is_vector": True,
                "reason": "Could not detect vector axis lines; fall back to prepare_calibration_view.",
            }

        # Pick longest bottom horizontal axis and longest left vertical axis
        bottom_seg = max(h_segs, key=lambda s: ((s[2] - s[1]), s[0]))
        left_seg = max(v_segs, key=lambda s: ((s[2] - s[1]), -s[0]))
        ax_bottom, ax_left, ax_right = bottom_seg[0], min(bottom_seg[1], left_seg[0]), bottom_seg[2]
        ax_top = left_seg[1]
        if ax_right <= ax_left + 30 or ax_bottom <= ax_top + 30:
            return {
                "success": False,
                "is_vector": True,
                "reason": "Detected vector axis frame is degenerate; fall back to visual calibration.",
            }

        # 2. Extract numeric tick labels near bottom X axis and left Y axis
        words = page.get_text("words", clip=region)
        x_tick_pairs: list[tuple[float, float]] = []
        y_tick_pairs: list[tuple[float, float]] = []
        x_cat_labels: list[tuple[float, str]] = []

        for wx0, wy0, wx1, wy1, text, *_ in words:
            cx = (wx0 + wx1) / 2.0
            cy = (wy0 + wy1) / 2.0
            num = _parse_number(text)
            # X-axis labels lie just below ax_bottom within horizontal plot span
            if ax_bottom - 2.0 <= wy0 <= ax_bottom + 26.0 and ax_left - 18.0 <= cx <= ax_right + 18.0:
                if num is not None:
                    x_tick_pairs.append((cx, num))
                elif len(text) <= 24:
                    x_cat_labels.append((cx, text))
            # Y-axis labels lie just left of ax_left within vertical plot span
            if ax_left - 55.0 <= wx1 <= ax_left + 2.0 and ax_top - 12.0 <= cy <= ax_bottom + 12.0:
                if num is not None:
                    y_tick_pairs.append((cy, num))

        y_fit = _fit_linear_axis(y_tick_pairs)
        x_fit = _fit_linear_axis(x_tick_pairs) if len(x_tick_pairs) >= 2 else None

        if y_fit is None or y_fit[2] < 0.995:
            return {
                "success": False,
                "is_vector": True,
                "reason": f"Y-axis vector tick fit insufficient (ticks={len(y_tick_pairs)}, fit={y_fit}); fall back to visual calibration.",
            }

        y_slope, y_intercept, y_r2, y_n = y_fit
        y_data_max = y_slope * ax_top + y_intercept
        y_data_min = y_slope * ax_bottom + y_intercept

        if x_fit is not None and x_fit[2] >= 0.995:
            x_slope, x_intercept, x_r2, x_n = x_fit
            x_data_min = x_slope * ax_left + x_intercept
            x_data_max = x_slope * ax_right + x_intercept
        else:
            # Categorical X axis (e.g. bar charts): map plot span to 0..1 index coordinate
            x_r2, x_n = None, 0
            x_data_min, x_data_max = 0.0, 1.0

        pts_calib = AxisCalibration(
            x_pixel_min=ax_left,
            x_pixel_max=ax_right,
            y_pixel_top=ax_top,
            y_pixel_bottom=ax_bottom,
            x_data_min=x_data_min,
            x_data_max=x_data_max,
            y_data_min=y_data_min,
            y_data_max=y_data_max,
        )

        # 3. Collect vector bars (filled rectangles inside plot), error bars (vertical dark strokes), and curves (multi-vertex colored paths)
        plot_rect = pymupdf.Rect(ax_left - 2.0, ax_top - 2.0, ax_right + 2.0, ax_bottom + 2.0)
        vec_bars: list[dict[str, Any]] = []
        vec_err_lines: list[tuple[float, float, float]] = []  # (x, y_top, y_bot)
        vec_curves: list[dict[str, Any]] = []

        # Map baseline y=0 in PDF points if 0 lies inside range
        _, zero_y_pt = pts_calib.data_to_pixel(x_data_min, 0.0)
        zero_y_pt = float(np.clip(zero_y_pt, ax_top, ax_bottom))

        for d in drawings:
            r = d.get("rect")
            if r is None or not plot_rect.contains(pymupdf.Point((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0)):
                continue
            fill_rgb = _rgb_tuple_255(d.get("fill"))
            stroke_rgb = _rgb_tuple_255(d.get("color"))
            items = d.get("items", [])

            # A. Filled bar rectangle
            if fill_rgb is not None and not _is_neutral_or_white(fill_rgb):
                rect_items = [it[1] for it in items if it[0] == "re"]
                # Also handle 4-line closed rectangle paths emitted by matplotlib/ggplot2
                if not rect_items and len(items) in (4, 5) and all(it[0] == "l" for it in items):
                    if r.width >= 4.0 and r.height >= 4.0 and r.width < plot_rect.width * 0.45:
                        rect_items = [r]
                for rr in rect_items:
                    if rr.width < 4.0 or rr.height < 4.0 or rr.width > plot_rect.width * 0.45:
                        continue
                    # Bar must anchor near axis bottom or zero baseline
                    touches_base = min(abs(rr.y1 - ax_bottom), abs(rr.y1 - zero_y_pt), abs(rr.y0 - zero_y_pt)) <= 4.0
                    if not touches_base:
                        continue
                    cx = (rr.x0 + rr.x1) / 2.0
                    tip_y = rr.y0 if abs(rr.y0 - zero_y_pt) >= abs(rr.y1 - zero_y_pt) else rr.y1
                    xv, yv = pts_calib.pixel_to_data(cx, tip_y)
                    vec_bars.append(
                        {
                            "color_rgb": list(fill_rgb),
                            "color_hex": f"#{fill_rgb[0]:02x}{fill_rgb[1]:02x}{fill_rgb[2]:02x}",
                            "x_pt": cx,
                            "tip_y_pt": tip_y,
                            "rect_pts": [rr.x0, rr.y0, rr.x1, rr.y1],
                            "x": float(xv),
                            "value": float(yv),
                        }
                    )
                continue

            # B. Error-bar vertical stems (short dark vertical lines inside plot)
            if stroke_rgb is not None and max(stroke_rgb) < 90 and len(items) == 1 and items[0][0] == "l":
                p1, p2 = items[0][1], items[0][2]
                if abs(p1.x - p2.x) <= 0.8 and 3.0 <= abs(p2.y - p1.y) <= plot_rect.height * 0.65:
                    ex = (p1.x + p2.x) / 2.0
                    if ax_left + 3.0 < ex < ax_right - 3.0:
                        vec_err_lines.append((ex, min(p1.y, p2.y), max(p1.y, p2.y)))
                continue

            # C. Multi-vertex colored curve polylines
            if stroke_rgb is not None and not _is_neutral_or_white(stroke_rgb):
                pts: list[tuple[float, float]] = []
                for it in items:
                    if it[0] == "l":
                        p1, p2 = it[1], it[2]
                        if not pts or (abs(pts[-1][0] - p1.x) > 0.2 or abs(pts[-1][1] - p1.y) > 0.2):
                            pts.append((float(p1.x), float(p1.y)))
                        pts.append((float(p2.x), float(p2.y)))
                # Keep curves spanning meaningful horizontal distance inside plot
                if len(pts) >= 4:
                    xs_p = [p[0] for p in pts]
                    if (max(xs_p) - min(xs_p)) >= plot_rect.width * 0.12:
                        s_hex = f"#{stroke_rgb[0]:02x}{stroke_rgb[1]:02x}{stroke_rgb[2]:02x}"
                        for px, py in pts:
                            if ax_left - 2.0 <= px <= ax_right + 2.0 and ax_top - 2.0 <= py <= ax_bottom + 2.0:
                                xv, yv = pts_calib.pixel_to_data(px, py)
                                vec_curves.append(
                                    {
                                        "series": s_hex,
                                        "color_rgb": list(stroke_rgb),
                                        "x": float(xv),
                                        "y": float(yv),
                                    }
                                )

        # Match vertical error bars to vector bars by horizontal proximity
        if vec_bars:
            vec_bars.sort(key=lambda b: b["x_pt"])
            color_order: list[str] = []
            for b in vec_bars:
                if b["color_hex"] not in color_order:
                    color_order.append(b["color_hex"])
                b["series"] = f"series_{color_order.index(b['color_hex']) + 1}_{b['color_hex']}"
                # Match error bar stem aligned with bar center
                matched_err = [
                    e for e in vec_err_lines if abs(e[0] - b["x_pt"]) <= max(3.5, (b["rect_pts"][2] - b["rect_pts"][0]) * 0.25)
                    and e[1] <= b["tip_y_pt"] + 3.0 and e[2] >= b["tip_y_pt"] - 3.0
                ]
                if matched_err:
                    e_top = min(e[1] for e in matched_err)
                    e_bot = max(e[2] for e in matched_err)
                    _, eh = pts_calib.pixel_to_data(b["x_pt"], e_top)
                    _, el = pts_calib.pixel_to_data(b["x_pt"], e_bot)
                    b["err_high"] = float(eh)
                    b["err_low"] = float(el)
                    b["err_plus"] = float(eh - b["value"])
                    b["err_minus"] = float(b["value"] - el)
                    b["err_top_pt"] = e_top
                    b["err_bot_pt"] = e_bot
                if x_cat_labels:
                    nearest_lbl = min(x_cat_labels, key=lambda c: abs(c[0] - b["x_pt"]))
                    b["category"] = nearest_lbl[1]
                else:
                    b["category"] = f"bar_{vec_bars.index(b) + 1}"

        if not vec_bars and not vec_curves:
            return {
                "success": False,
                "is_vector": True,
                "reason": "Axes were calibrated from vector ticks, but no colored vector curves or filled bars matched; use raster extract_chart_series.",
                "y_fit_r2": round(y_r2, 6),
                "x_fit_r2": round(x_r2, 6) if x_r2 is not None else None,
            }

        # Optional visual verification overlay rendered on the exact cropped PDF region
        verify_path_str: str | None = None
        if verify_image is not None:
            scale = float(dpi) / 72.0
            pix = page.get_pixmap(clip=region, dpi=int(dpi), alpha=False)
            tmp_png = Path(verify_image).with_name(f"{Path(verify_image).stem}_raw.png")
            tmp_png.parent.mkdir(parents=True, exist_ok=True)
            pix.save(tmp_png)
            img_rgb = load_image_rgb(tmp_png)
            tmp_png.unlink(missing_ok=True)
            px_calib = AxisCalibration(
                x_pixel_min=(ax_left - region.x0) * scale,
                x_pixel_max=(ax_right - region.x0) * scale,
                y_pixel_top=(ax_top - region.y0) * scale,
                y_pixel_bottom=(ax_bottom - region.y0) * scale,
                x_data_min=x_data_min,
                x_data_max=x_data_max,
                y_data_min=y_data_min,
                y_data_max=y_data_max,
            )
            bars_for_overlay = [
                {
                    "bar_box": [
                        (b["rect_pts"][0] - region.x0) * scale,
                        (b["rect_pts"][1] - region.y0) * scale,
                        (b["rect_pts"][2] - region.x0) * scale,
                        (b["rect_pts"][3] - region.y0) * scale,
                    ],
                    "tip_pixel": (b["tip_y_pt"] - region.y0) * scale,
                    "x": b["x"],
                    "value": b["value"],
                    **(
                        {
                            "err_top_pixel": (b["err_top_pt"] - region.y0) * scale,
                            "err_bottom_pixel": (b["err_bot_pt"] - region.y0) * scale,
                        }
                        if "err_top_pt" in b
                        else {}
                    ),
                }
                for b in vec_bars
            ]
            vpath = render_verification_overlay(
                img_rgb,
                px_calib,
                verify_image,
                curves=vec_curves or None,
                bars=bars_for_overlay or None,
            )
            verify_path_str = str(vpath.resolve())

        # Export CSV when requested
        out_csv_str: str | None = None
        if output_csv is not None:
            if vec_bars and not vec_curves:
                export_rows = [
                    {
                        k: b[k]
                        for k in ("category", "series", "value", "err_low", "err_high", "err_minus", "err_plus")
                        if k in b
                    }
                    for b in vec_bars
                ]
                out_csv_str = str(write_records_csv(export_rows, output_csv).resolve())
            else:
                export_rows = [{"series": r["series"], "x": r["x"], "y": r["y"]} for r in vec_curves]
                out_csv_str = str(write_records_csv(export_rows, output_csv).resolve())

        return {
            "success": True,
            "is_vector": True,
            "pdf_path": str(src.resolve()),
            "page": int(page_number),
            "y_fit_r2": round(y_r2, 6),
            "y_ticks_used": y_n,
            "x_fit_r2": round(x_r2, 6) if x_r2 is not None else None,
            "x_ticks_used": x_n,
            "calibration_pts": pts_calib.to_dict(),
            "bar_count": len(vec_bars),
            "curve_point_count": len(vec_curves),
            "bars": [
                {
                    k: b[k]
                    for k in ("category", "series", "color_rgb", "value", "err_low", "err_high", "err_minus", "err_plus")
                    if k in b
                }
                for b in vec_bars
            ],
            "curves": vec_curves,
            "output_csv": out_csv_str,
            "verify_image": verify_path_str,
        }
    finally:
        doc.close()
