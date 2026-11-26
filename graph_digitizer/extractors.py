"""Agent-vision calibration helpers, multi-chart extractors, and verification overlays.

Implements GetData Graph Digitizer & WebPlotDigitizer capabilities tailored for
native multimodal agents:
- Pixel-ruler calibration reference view + 4x zoom-in magnifier for ±1 px reading.
- Multi-series curve tracking (Lab / RGB with continuity filtering).
- Vertical & horizontal bar charts with automatic error-bar (SD/SE/CI) detection.
- Scatter plots with centroid detection and optional vertical error bars.
- Direct pixel-to-data digitization for agent-read points (box plots, dense plots).
- Visual verification overlay rendering so the agent inspects fit accuracy directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .core import (
    AxisCalibration,
    _normalise_roi,
    color_distance_map,
    detect_plot_box,
    detect_plot_palette,
    extract_curve_points,
    load_image_rgb,
    save_image_rgb,
)


def _load_font(size: int = 13) -> ImageFont.ImageFont:
    for candidate in ("arial.ttf", "DejaVuSans.ttf", "consola.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def prepare_calibration_view(
    image_path: str | Path,
    output_path: str | Path,
    grid_step: int | None = None,
    roi: Sequence[float] | None = None,
) -> dict[str, Any]:
    """Render an annotated pixel-ruler image with auto-detected plot box and palette swatches.

    Designed for a native-vision agent to read exact pixel coordinates of tick marks,
    axis lines, and legend colors with ±1–2 px accuracy.
    """
    img_rgb = load_image_rgb(image_path)
    height, width = img_rgb.shape[:2]

    box_info = detect_plot_box(img_rgb)
    plot_box = [int(round(v)) for v in roi] if roi is not None else box_info["plot_box"]
    palette = detect_plot_palette(img_rgb, roi=plot_box, max_colors=8)

    if grid_step is None:
        max_dim = max(width, height)
        if max_dim <= 600:
            grid_step = 50
        elif max_dim <= 1600:
            grid_step = 100
        else:
            grid_step = 200

    margin_l, margin_t, margin_r, margin_b = 58, 42, 210, 42
    canvas_w = width + margin_l + margin_r
    canvas_h = height + margin_t + margin_b
    canvas = Image.new("RGB", (canvas_w, canvas_h), (250, 250, 250))
    base = Image.fromarray(img_rgb, mode="RGB").convert("RGBA")

    # Draw subtle translucent coordinate grid over the plot
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for x in range(0, width, grid_step):
        odraw.line([(x, 0), (x, height - 1)], fill=(0, 140, 255, 70), width=1)
    for y in range(0, height, grid_step):
        odraw.line([(0, y), (width - 1, y)], fill=(0, 140, 255, 70), width=1)

    # Highlight suggested plot box in vivid magenta
    bx0, by0, bx1, by1 = plot_box
    odraw.rectangle([bx0, by0, bx1, by1], outline=(220, 0, 180, 210), width=2)
    composed = Image.alpha_composite(base, overlay).convert("RGB")
    canvas.paste(composed, (margin_l, margin_t))

    draw = ImageDraw.Draw(canvas)
    font = _load_font(12)
    small = _load_font(11)

    # Border around original image
    draw.rectangle([margin_l - 1, margin_t - 1, margin_l + width, margin_t + height], outline=(80, 80, 80), width=1)

    # Pixel coordinate labels along top, bottom, left, right
    for x in range(0, width, grid_step):
        px = margin_l + x
        draw.line([(px, margin_t - 6), (px, margin_t)], fill=(0, 90, 200), width=1)
        draw.line([(px, margin_t + height), (px, margin_t + height + 6)], fill=(0, 90, 200), width=1)
        draw.text((px - 10, margin_t - 22), str(x), fill=(0, 70, 170), font=small)
        draw.text((px - 10, margin_t + height + 8), str(x), fill=(0, 70, 170), font=small)

    for y in range(0, height, grid_step):
        py = margin_t + y
        draw.line([(margin_l - 6, py), (margin_l, py)], fill=(0, 90, 200), width=1)
        draw.text((6, py - 6), str(y), fill=(0, 70, 170), font=small)

    # Right sidebar: dimensions, detected plot box, and color palette swatches
    sx = margin_l + width + 14
    sy = margin_t
    draw.text((sx, sy), f"Image: {width}x{height} px", fill=(20, 20, 20), font=font)
    sy += 20
    draw.text((sx, sy), f"Grid step: {grid_step} px", fill=(0, 90, 190), font=small)
    sy += 22
    draw.text((sx, sy), "Auto plot_box (magenta):", fill=(180, 0, 150), font=small)
    sy += 16
    draw.text((sx, sy), f"  L={bx0}, T={by0}", fill=(40, 40, 40), font=small)
    sy += 15
    draw.text((sx, sy), f"  R={bx1}, B={by1}", fill=(40, 40, 40), font=small)
    sy += 15
    draw.text((sx, sy), f"  conf={box_info['confidence']}", fill=(90, 90, 90), font=small)
    sy += 24
    draw.text((sx, sy), "Detected Palette (RGB):", fill=(20, 20, 20), font=font)
    sy += 20

    for idx, item in enumerate(palette, 1):
        rgb = tuple(item["rgb"])
        draw.rectangle([sx, sy, sx + 18, sy + 14], fill=rgb, outline=(40, 40, 40), width=1)
        draw.text((sx + 24, sy + 1), f"C{idx}: {list(rgb)}", fill=(20, 20, 20), font=small)
        sy += 20
        if sy > canvas_h - 24:
            break

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return {
        "image_path": str(Path(image_path).resolve()),
        "calibration_view_path": str(out.resolve()),
        "width": width,
        "height": height,
        "grid_step": grid_step,
        "suggested_plot_box": plot_box,
        "plot_box_confidence": box_info["confidence"],
        "palette": palette,
    }


def crop_region_zoom(
    image_path: str | Path,
    box: Sequence[float],
    output_path: str | Path,
    scale: int = 4,
    grid_step: int = 10,
) -> dict[str, Any]:
    """Magnify a subregion with absolute original-image pixel coordinates for ±0.5 px reading."""
    img_rgb = load_image_rgb(image_path)
    height, width = img_rgb.shape[:2]
    left, top, right, bottom = _normalise_roi(box, width, height)
    scale = max(1, min(10, int(scale)))
    grid_step = max(2, int(grid_step))

    crop = img_rgb[top : bottom + 1, left : right + 1]
    ch, cw = crop.shape[:2]
    zw, zh = cw * scale, ch * scale
    zoomed = Image.fromarray(crop, mode="RGB").resize((zw, zh), resample=Image.Resampling.NEAREST).convert("RGBA")

    overlay = Image.new("RGBA", (zw, zh), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    first_x = ((left + grid_step - 1) // grid_step) * grid_step
    first_y = ((top + grid_step - 1) // grid_step) * grid_step

    for orig_x in range(first_x, right + 1, grid_step):
        zx = (orig_x - left) * scale
        odraw.line([(zx, 0), (zx, zh - 1)], fill=(0, 150, 255, 110), width=1)
    for orig_y in range(first_y, bottom + 1, grid_step):
        zy = (orig_y - top) * scale
        odraw.line([(0, zy), (zw - 1, zy)], fill=(0, 150, 255, 110), width=1)

    composed = Image.alpha_composite(zoomed, overlay).convert("RGB")
    ml, mt, mr, mb = 52, 34, 16, 16
    canvas = Image.new("RGB", (zw + ml + mr, zh + mt + mb), (252, 252, 252))
    canvas.paste(composed, (ml, mt))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(11)

    for orig_x in range(first_x, right + 1, grid_step):
        zx = ml + (orig_x - left) * scale
        draw.line([(zx, mt - 5), (zx, mt)], fill=(0, 90, 200), width=1)
        draw.text((zx - 10, mt - 20), str(orig_x), fill=(0, 70, 170), font=font)
    for orig_y in range(first_y, bottom + 1, grid_step):
        zy = mt + (orig_y - top) * scale
        draw.line([(ml - 5, zy), (ml, zy)], fill=(0, 90, 200), width=1)
        draw.text((4, zy - 6), str(orig_y), fill=(0, 70, 170), font=font)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return {
        "zoom_path": str(out.resolve()),
        "crop_box": [left, top, right, bottom],
        "scale": scale,
        "grid_step": grid_step,
    }


def extract_multi_curves(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    series_list: Sequence[dict[str, Any]],
    roi: Sequence[float] | None = None,
    samples: int | None = 100,
    color_space: str = "lab",
    track_continuity: bool = True,
) -> list[dict[str, Any]]:
    """Extract one or multiple named curve series into tidy long-format rows."""
    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    # Inset 2 px to avoid touching black frame borders
    l, t, r, b = _normalise_roi(eff_roi, width, height)
    if r - l > 12 and b - t > 12:
        eff_roi = [l + 2, t + 2, r - 2, b - 2]

    records: list[dict[str, Any]] = []
    for idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"series_{idx}"))
        color = spec.get("color")
        default_tol = 22.0 if color_space.lower() == "lab" else 65.0
        tol = float(spec.get("tolerance", default_tol))
        pts = extract_curve_points(
            image_rgb,
            calibration,
            color=color,
            tolerance=tol,
            roi=eff_roi,
            samples=samples,
            color_space=color_space,
            track_continuity=track_continuity,
        )
        for pt in pts:
            records.append({"series": name, "x": pt["x"], "y": pt["y"]})
    return records


def _detect_vertical_error_bar(
    image_rgb: np.ndarray,
    cx: int,
    anchor_y: int,
    top_limit: int,
    bottom_limit: int,
    error_bar_color: Sequence[int] = (0, 0, 0),
    tolerance: float = 85.0,
    search_half_width: int = 3,
    max_gap: int = 4,
) -> tuple[float | None, float | None]:
    """Trace a vertical error bar upward and downward from ``(cx, anchor_y)``."""
    h, w = image_rgb.shape[:2]
    x0 = max(0, cx - search_half_width)
    x1 = min(w - 1, cx + search_half_width)
    y0 = max(0, top_limit)
    y1 = min(h - 1, bottom_limit)
    strip = image_rgb[y0 : y1 + 1, x0 : x1 + 1]
    dist = color_distance_map(strip, error_bar_color, color_space="rgb")
    dark_row = (dist <= tolerance).any(axis=1)

    rel_anchor = max(0, min(dark_row.size - 1, anchor_y - y0))

    # Trace upward from anchor
    top_hit: int | None = None
    gap = 0
    started = False
    for r in range(rel_anchor, -1, -1):
        if dark_row[r]:
            top_hit = y0 + r
            started = True
            gap = 0
        else:
            gap += 1
            # Allow a small gap right at the bar top edge before the stem starts
            limit = max_gap if started else 6
            if gap > limit:
                break

    # Trace downward from anchor
    bot_hit: int | None = None
    gap = 0
    started = False
    for r in range(rel_anchor, dark_row.size):
        if dark_row[r]:
            bot_hit = y0 + r
            started = True
            gap = 0
        else:
            gap += 1
            limit = max_gap if started else 6
            if gap > limit:
                break

    if top_hit is not None and abs(top_hit - anchor_y) < 3:
        top_hit = None
    if bot_hit is not None and abs(bot_hit - anchor_y) < 3:
        bot_hit = None
    return (float(top_hit) if top_hit is not None else None, float(bot_hit) if bot_hit is not None else None)


def extract_bar_chart(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    series_list: Sequence[dict[str, Any]],
    orientation: str = "vertical",
    baseline_data: float = 0.0,
    detect_error_bars: bool = True,
    error_bar_color: Sequence[int] = (0, 0, 0),
    error_bar_tolerance: float = 85.0,
    roi: Sequence[float] | None = None,
    min_bar_width: int = 6,
    min_bar_height: int = 4,
    color_space: str = "lab",
    category_labels: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Extract bar values (and optional error bars) from vertical or horizontal bar charts."""
    if orientation not in {"vertical", "horizontal"}:
        raise ValueError("orientation must be 'vertical' or 'horizontal'")
    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    left, top, right, bottom = _normalise_roi(eff_roi, width, height)
    if right - left > 12 and bottom - top > 12:
        left, top, right, bottom = left + 2, top + 2, right - 2, bottom - 2
    crop = image_rgb[top : bottom + 1, left : right + 1]

    base_x_px, base_y_px = calibration.data_to_pixel(baseline_data, baseline_data)
    base_y_px = float(np.clip(base_y_px, top, bottom))
    base_x_px = float(np.clip(base_x_px, left, right))

    bars: list[dict[str, Any]] = []
    for s_idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"series_{s_idx}"))
        color = spec["color"]
        default_tol = 22.0 if color_space.lower() == "lab" else 65.0
        tol = float(spec.get("tolerance", default_tol))

        dist = color_distance_map(crop, color, color_space=color_space)
        mask = (dist <= tol).astype(np.uint8) * 255
        # Close tiny internal gaps from horizontal gridlines
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for lbl in range(1, num_labels):
            bx = int(stats[lbl, cv2.CC_STAT_LEFT])
            by = int(stats[lbl, cv2.CC_STAT_TOP])
            bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
            bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
            area = int(stats[lbl, cv2.CC_STAT_AREA])
            if bw < min_bar_width or bh < min_bar_height:
                continue
            # Solid rectangular fill check (skip thin scattered noise / legend outlines)
            fill_ratio = area / max(1, bw * bh)
            if fill_ratio < 0.45:
                continue

            ax0, ay0 = left + bx, top + by
            ax1, ay1 = ax0 + bw - 1, ay0 + bh - 1
            cx = (ax0 + ax1) / 2.0
            cy = (ay0 + ay1) / 2.0

            if orientation == "vertical":
                # Determine whether bar extends above (positive) or below (negative) baseline
                dist_top = abs(ay0 - base_y_px)
                dist_bot = abs(ay1 - base_y_px)
                tip_y = float(ay0) if dist_top >= dist_bot else float(ay1)
                x_val, y_val = calibration.pixel_to_data(cx, tip_y)
                record: dict[str, Any] = {
                    "series": name,
                    "center_pixel": round(cx, 2),
                    "tip_pixel": round(tip_y, 2),
                    "x": float(x_val),
                    "value": float(y_val),
                    "bar_box": [ax0, ay0, ax1, ay1],
                }
                if detect_error_bars:
                    etop, ebot = _detect_vertical_error_bar(
                        image_rgb,
                        int(round(cx)),
                        int(round(tip_y)),
                        top,
                        bottom,
                        error_bar_color=error_bar_color,
                        tolerance=error_bar_tolerance,
                    )
                    if etop is not None:
                        _, err_high = calibration.pixel_to_data(cx, etop)
                        record["err_high"] = float(err_high)
                        record["err_plus"] = float(err_high - y_val)
                        record["err_top_pixel"] = etop
                    if ebot is not None:
                        _, err_low = calibration.pixel_to_data(cx, ebot)
                        record["err_low"] = float(err_low)
                        record["err_minus"] = float(y_val - err_low)
                        record["err_bottom_pixel"] = ebot
                bars.append(record)
            else:
                dist_right = abs(ax1 - base_x_px)
                dist_left = abs(ax0 - base_x_px)
                tip_x = float(ax1) if dist_right >= dist_left else float(ax0)
                x_val, y_val = calibration.pixel_to_data(tip_x, cy)
                bars.append(
                    {
                        "series": name,
                        "center_pixel": round(cy, 2),
                        "tip_pixel": round(tip_x, 2),
                        "y": float(y_val),
                        "value": float(x_val),
                        "bar_box": [ax0, ay0, ax1, ay1],
                    }
                )

    bars.sort(key=lambda b: b["center_pixel"])
    # Assign category indices / names cleanly per series order
    per_series_idx: dict[str, int] = {}
    for bar in bars:
        s = bar["series"]
        idx = per_series_idx.get(s, 0)
        per_series_idx[s] = idx + 1
        bar["category"] = (
            str(category_labels[idx])
            if category_labels is not None and idx < len(category_labels)
            else f"cat_{idx + 1}"
        )
    return bars


def extract_scatter_points(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    series_list: Sequence[dict[str, Any]],
    roi: Sequence[float] | None = None,
    min_area: int = 6,
    max_area: int = 2500,
    color_space: str = "lab",
    detect_error_bars: bool = False,
    error_bar_color: Sequence[int] = (0, 0, 0),
    error_bar_tolerance: float = 85.0,
) -> list[dict[str, Any]]:
    """Extract scatter-plot marker centroids (and optional vertical error bars) per series."""
    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    left, top, right, bottom = _normalise_roi(eff_roi, width, height)
    if right - left > 12 and bottom - top > 12:
        left, top, right, bottom = left + 2, top + 2, right - 2, bottom - 2
    crop = image_rgb[top : bottom + 1, left : right + 1]

    records: list[dict[str, Any]] = []
    for s_idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"series_{s_idx}"))
        color = spec["color"]
        default_tol = 22.0 if color_space.lower() == "lab" else 65.0
        tol = float(spec.get("tolerance", default_tol))

        dist = color_distance_map(crop, color, color_space=color_space)
        mask = (dist <= tol).astype(np.uint8) * 255
        num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)

        pts_local: list[dict[str, Any]] = []
        for lbl in range(1, num_labels):
            area = int(stats[lbl, cv2.CC_STAT_AREA])
            bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
            bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
            if area < min_area or area > max_area:
                continue
            aspect = max(bw, bh) / max(1, min(bw, bh))
            if aspect > 4.0:
                continue  # Skip thin line segments or axis fragments
            cx = left + float(centroids[lbl][0])
            cy = top + float(centroids[lbl][1])
            xv, yv = calibration.pixel_to_data(cx, cy)
            rec: dict[str, Any] = {
                "series": name,
                "x_pixel": round(cx, 2),
                "y_pixel": round(cy, 2),
                "x": float(xv),
                "y": float(yv),
                "area_px": area,
            }
            if detect_error_bars:
                etop, ebot = _detect_vertical_error_bar(
                    image_rgb,
                    int(round(cx)),
                    int(round(cy)),
                    top,
                    bottom,
                    error_bar_color=error_bar_color,
                    tolerance=error_bar_tolerance,
                )
                if etop is not None:
                    _, eh = calibration.pixel_to_data(cx, etop)
                    rec["err_high"] = float(eh)
                    rec["err_top_pixel"] = etop
                if ebot is not None:
                    _, el = calibration.pixel_to_data(cx, ebot)
                    rec["err_low"] = float(el)
                    rec["err_bottom_pixel"] = ebot
            pts_local.append(rec)

        pts_local.sort(key=lambda r: r["x"])
        for p_idx, rec in enumerate(pts_local, 1):
            rec["point_id"] = p_idx
            records.append(rec)
    return records


def digitize_pixel_points(
    pixel_points: Sequence[dict[str, Any]],
    calibration: AxisCalibration,
) -> list[dict[str, Any]]:
    """Convert agent-read pixel coordinates directly into calibrated X/Y data values."""
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(pixel_points, 1):
        xp = float(item["x_pixel"])
        yp = float(item["y_pixel"])
        xv, yv = calibration.pixel_to_data(xp, yp)
        row: dict[str, Any] = {
            "point_id": idx,
            "series": str(item.get("series", "manual")),
            "label": str(item.get("label", f"P{idx}")),
            "x_pixel": xp,
            "y_pixel": yp,
            "x": float(xv),
            "y": float(yv),
        }
        out.append(row)
    return out


def render_verification_overlay(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    output_path: str | Path,
    curves: Sequence[dict[str, Any]] | None = None,
    bars: Sequence[dict[str, Any]] | None = None,
    scatters: Sequence[dict[str, Any]] | None = None,
    pixel_points: Sequence[dict[str, Any]] | None = None,
) -> Path:
    """Render visual QA overlay showing calibration frame and every extracted datum on original image."""
    img = Image.fromarray(image_rgb, mode="RGB")
    draw = ImageDraw.Draw(img)
    font = _load_font(12)

    # 1. Calibration frame in lime green
    x0, y0, x1, y1 = calibration.plot_box()
    draw.rectangle([x0, y0, x1, y1], outline=(0, 200, 70), width=2)
    draw.text((x0 + 4, max(2, y0 - 16)), f"Ymax={calibration.y_data_max:g}", fill=(0, 150, 40), font=font)
    draw.text((x0 + 4, y1 + 3), f"Xmin={calibration.x_data_min:g}, Ymin={calibration.y_data_min:g}", fill=(0, 150, 40), font=font)
    draw.text((max(2, x1 - 95), y1 + 3), f"Xmax={calibration.x_data_max:g}", fill=(0, 150, 40), font=font)

    palette_overlay = [
        (0, 220, 255),
        (255, 190, 0),
        (255, 0, 200),
        (40, 230, 80),
        (255, 80, 0),
    ]

    # 2. Curves
    if curves:
        by_series: dict[str, list[dict[str, Any]]] = {}
        for row in curves:
            by_series.setdefault(str(row.get("series", "curve")), []).append(row)
        for s_idx, (_, rows) in enumerate(by_series.items()):
            col = palette_overlay[s_idx % len(palette_overlay)]
            xs = np.asarray([r["x"] for r in rows], dtype=np.float64)
            ys = np.asarray([r["y"] for r in rows], dtype=np.float64)
            px, py = calibration.data_to_pixel(xs, ys)
            pts = [(float(a), float(b)) for a, b in zip(px, py)]
            if len(pts) >= 2:
                draw.line(pts, fill=col, width=2)
            for a, b in pts[:: max(1, len(pts) // 25)]:
                draw.ellipse([a - 3, b - 3, a + 3, b + 3], outline=(20, 20, 20), fill=col)

    # 3. Bars + error bar endpoints
    if bars:
        for bar in bars:
            ax0, ay0, ax1, ay1 = bar["bar_box"]
            cx = (ax0 + ax1) / 2.0
            tip = bar["tip_pixel"]
            draw.rectangle([ax0, ay0, ax1, ay1], outline=(0, 210, 255), width=2)
            # Mark bar top and numeric value
            if "x" in bar:
                draw.line([(ax0 - 2, tip), (ax1 + 2, tip)], fill=(255, 0, 180), width=3)
                draw.text((max(2, cx - 18), max(2, tip - 16)), f"{bar['value']:.3g}", fill=(200, 0, 140), font=font)
                if "err_top_pixel" in bar:
                    et = bar["err_top_pixel"]
                    draw.line([(cx - 6, et), (cx + 6, et)], fill=(255, 40, 0), width=2)
                if "err_bottom_pixel" in bar:
                    eb = bar["err_bottom_pixel"]
                    draw.line([(cx - 6, eb), (cx + 6, eb)], fill=(255, 40, 0), width=2)
            else:
                draw.line([(tip, ay0 - 2), (tip, ay1 + 2)], fill=(255, 0, 180), width=3)
                draw.text((tip + 4, max(2, (ay0 + ay1) / 2 - 7)), f"{bar['value']:.3g}", fill=(200, 0, 140), font=font)

    # 4. Scatters / manual pixel points
    for point_group, col in ((scatters, (255, 0, 180)), (pixel_points, (255, 120, 0))):
        if not point_group:
            continue
        for pt in point_group:
            if "x_pixel" in pt and "y_pixel" in pt:
                px, py = float(pt["x_pixel"]), float(pt["y_pixel"])
            else:
                px_a, py_a = calibration.data_to_pixel(float(pt["x"]), float(pt["y"]))
                px, py = float(px_a), float(py_a)
            draw.line([(px - 5, py), (px + 5, py)], fill=col, width=2)
            draw.line([(px, py - 5), (px, py + 5)], fill=col, width=2)
            draw.ellipse([px - 4, py - 4, px + 4, py + 4], outline=col, width=1)
            if "err_top_pixel" in pt:
                draw.line([(px - 4, pt["err_top_pixel"]), (px + 4, pt["err_top_pixel"])], fill=(255, 40, 0), width=2)
            if "err_bottom_pixel" in pt:
                draw.line([(px - 4, pt["err_bottom_pixel"]), (px + 4, pt["err_bottom_pixel"])], fill=(255, 40, 0), width=2)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out
