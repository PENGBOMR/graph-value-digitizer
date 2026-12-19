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

import math
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .bar_edges import cap_position, outline_tip
from .core import (
    AxisCalibration,
    _normalise_roi,
    color_distance_map,
    detect_plot_box,
    detect_plot_palette,
    estimate_curve_color,
    load_image_rgb,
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
    *,
    picker_html: str | Path | None = None,
) -> dict[str, Any]:
    """Render an annotated pixel-ruler image with auto-detected plot box and palette swatches.

    Designed for a native-vision agent to read exact pixel coordinates of tick marks,
    axis lines, and legend colors with ±1–2 px accuracy.
    """
    paths = [Path(p).resolve() for p in (image_path,output_path,picker_html) if p is not None]
    if len(set(paths)) != len(paths) or any(
        p.exists() and q.exists() and p.samefile(q) for i,p in enumerate(paths) for q in paths[i+1:]
    ):
        raise ValueError("Image, calibration view and picker must be distinct files")
    if picker_html is not None and Path(picker_html).suffix.lower() not in {".htm",".html"}:
        raise ValueError("Use an .html extension for the offline picker")
    if grid_step is not None and (type(grid_step) is not int or grid_step <= 0):
        raise ValueError("grid_step must be a positive integer")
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
    base = Image.fromarray(img_rgb).convert("RGBA")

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
    extra = {}
    if picker_html is not None:
        from .picker import write_picker

        extra = write_picker(image_path, img_rgb, picker_html)
    return {
        **extra,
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
    zoomed = Image.fromarray(crop).resize((zw, zh), resample=Image.Resampling.NEAREST).convert("RGBA")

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


def _normalise_exclude_boxes(
    exclude_boxes: Sequence[Sequence[float]] | None,
    width: int,
    height: int,
) -> list[tuple[int, int, int, int]]:
    """Normalise exclusion rectangles ``[[left, top, right, bottom], ...]`` to clipped image coords."""
    if not exclude_boxes:
        return []
    out: list[tuple[int, int, int, int]] = []
    for box in exclude_boxes:
        if len(box) != 4:
            raise ValueError("Each exclude_box must be [left, top, right, bottom]")
        x0, y0, x1, y1 = [int(round(float(v))) for v in box]
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if x1 < 0 or y1 < 0 or x0 >= width or y0 >= height:
            continue
        out.append((max(0, x0), max(0, y0), min(width - 1, x1), min(height - 1, y1)))
    return out


def _build_exclusion_mask(
    height: int,
    width: int,
    exclude_boxes: Sequence[Sequence[float]] | None,
) -> np.ndarray | None:
    """Return a boolean ``(height, width)`` mask that is True inside excluded regions."""
    boxes = _normalise_exclude_boxes(exclude_boxes, width, height)
    if not boxes:
        return None
    mask = np.zeros((height, width), dtype=bool)
    for x0, y0, x1, y1 in boxes:
        mask[y0 : y1 + 1, x0 : x1 + 1] = True
    return mask


def _touches_exclusion(
    mask: np.ndarray | None, x0: int, y0: int, x1: int, y1: int
) -> bool:
    """Check the mark and the immediately adjacent pixels for clipping."""
    return mask is not None and bool(mask[max(0, y0 - 1) : y1 + 2, max(0, x0 - 1) : x1 + 2].any())


def _estimate_plot_background_rgb(crop_rgb: np.ndarray) -> np.ndarray:
    """Estimate dominant neutral plot background color (typically white or light ggplot gray)."""
    pixels = crop_rgb.reshape(-1, 3).astype(np.int16)
    if pixels.shape[0] == 0:
        return np.array([255.0, 255.0, 255.0], dtype=np.float32)
    spread = pixels.max(axis=1) - pixels.min(axis=1)
    neutral = pixels[spread <= 24]
    if neutral.shape[0] < max(16, int(pixels.shape[0] * 0.05)):
        return np.array([255.0, 255.0, 255.0], dtype=np.float32)
    # The same 5-bit bins as the tuple sort, packed in lexical RGB order.
    # Counting the 32^3 bins avoids sorting every pixel of a large scan.
    codes = ((neutral[:,0]//8)*1024 + (neutral[:,1]//8)*32 + neutral[:,2]//8)
    best=int(np.bincount(codes,minlength=32768).argmax())
    best_bin=np.array([best//1024,(best//32)%32,best%32],dtype=np.int16)*8
    near = neutral[np.all(np.abs(neutral - best_bin) <= 8, axis=1)]
    rep = np.median(near, axis=0) if near.size else best_bin
    return rep.astype(np.float32)


def _is_achromatic(rgb: Sequence[float], spread_thresh: float = 28.0) -> bool:
    vals = [float(v) for v in rgb]
    return (max(vals) - min(vals)) <= spread_thresh


def _is_near_white(rgb: Sequence[float]) -> bool:
    vals = [float(v) for v in rgb]
    return min(vals) >= 225.0 and (max(vals) - min(vals)) <= 25.0


def _color_pair_distance(
    rgb_a: Sequence[float],
    rgb_b: Sequence[float],
    color_space: str = "lab",
) -> float:
    patch = np.clip(np.asarray(rgb_a, dtype=np.float32), 0, 255).astype(np.uint8).reshape(1, 1, 3)
    target = [int(round(float(v))) for v in rgb_b]
    return float(color_distance_map(patch, target, color_space=color_space)[0, 0])


def _is_near_background(rgb: Sequence[float], bg_rgb: np.ndarray) -> bool:
    if float(np.mean(bg_rgb)) >= 220.0 and _is_near_white(rgb):
        return True
    return _color_pair_distance(rgb, bg_rgb.tolist(), color_space="lab") <= 10.0


def _background_shield_mask(
    crop_rgb: np.ndarray,
    dist_target: np.ndarray,
    target_rgb: Sequence[float],
    bg_rgb: np.ndarray,
    color_space: str,
) -> np.ndarray:
    """Return boolean mask of pixels that must be rejected because they belong to plot background."""
    target_bg_d = _color_pair_distance(target_rgb, bg_rgb.tolist(), color_space=color_space)
    if target_bg_d <= 5.0:
        return np.zeros(crop_rgb.shape[:2], dtype=bool)
    bg_dist = color_distance_map(crop_rgb, [int(round(float(v))) for v in bg_rgb], color_space=color_space)
    min_bg_cap = 10.0 if color_space.lower() == "lab" else 25.0
    bg_thresh = min(min_bg_cap, target_bg_d * 0.55)
    return (bg_dist < dist_target) & (bg_dist <= max(bg_thresh, min(min_bg_cap * 0.8, target_bg_d * 0.45)))


def _max_gap(spec: dict[str, Any], key: str = "max_gap", default: int = 0) -> int:
    gap = spec.get(key, default)
    if isinstance(gap, bool) or not isinstance(gap, int) or gap < 0:
        raise ValueError(f"{key} must be a non-negative integer number of missing pixels")
    return gap


def _sample_segments(
    pixel_rows: Sequence[tuple[float, ...]],
    samples: int | None,
    max_gap: int,
    excluded: np.ndarray | None,
) -> list[np.ndarray]:
    """Sample a common X grid only inside supported runs, in original image coordinates.

    Rows contain X followed by one or more Y coordinates. Missing columns split
    a run unless the caller explicitly allows short gaps. Never interpolate
    over an exclusion rectangle intersecting the trace or ribbon.
    """
    if samples is not None and samples < 2:
        raise ValueError("samples must be at least 2")
    if not pixel_rows:
        return []
    rows = np.asarray(pixel_rows, dtype=np.float64)
    gaps = np.diff(rows[:, 0]) - 1
    breaks = gaps > max_gap
    if excluded is not None and max_gap:
        for i in np.flatnonzero((gaps > 0) & ~breaks):
            x0, x1 = int(rows[i, 0]), int(rows[i + 1, 0])
            ys = rows[i : i + 2, 1:]
            breaks[i] = excluded[math.floor(ys.min()) : math.ceil(ys.max()) + 1, x0 + 1 : x1].any()

    segments = np.split(rows, np.flatnonzero(breaks) + 1)
    if samples is None or len(rows) < 2:
        return segments
    grid = np.linspace(rows[0, 0], rows[-1, 0], int(samples))
    sampled = []
    for segment in segments:
        start = grid.searchsorted(segment[0, 0])
        end = grid.searchsorted(segment[-1, 0], side="right")
        xs = grid[start:end]
        if xs.size:
            ys = [np.interp(xs, segment[:, 0], col) for col in segment[:, 1:].T]
            sampled.append(np.column_stack([xs, *ys]))
    return sampled


def _trace_curve(
    image_rgb: np.ndarray,
    color: Sequence[int] | None,
    tolerance: float,
    roi: Sequence[float] | None,
    samples: int | None,
    color_space: str,
    track_continuity: bool,
    excluded_full: np.ndarray | None,
    max_gap: int,
) -> list[np.ndarray]:
    """Trace curve pixels, starting a new track after a gap in the data."""
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    height, width = image_rgb.shape[:2]
    left, top, right, bottom = _normalise_roi(roi, width, height)
    target = color if color is not None else estimate_curve_color(image_rgb)
    crop = image_rgb[top : bottom + 1, left : right + 1]
    distance = color_distance_map(crop, target, color_space=color_space)
    mask = distance <= float(tolerance)
    if excluded_full is not None:
        mask &= ~excluded_full[top : bottom + 1, left : right + 1]

    points: list[tuple[float, float]] = []
    prev_y: float | None = None
    prev_x_idx: int | None = None
    base_jump = max(12.0, mask.shape[0] * 0.18)

    for x_index in range(mask.shape[1]):
        ys = np.flatnonzero(mask[:, x_index])
        if ys.size < 1:
            if prev_x_idx is not None and x_index - prev_x_idx > max_gap:
                prev_y = None
            continue
        if not track_continuity or prev_y is None:
            y_val = float(np.median(ys))
            if track_continuity and ys[-1] - ys[0] > 10:
                splits = np.where(np.diff(ys) > 3)[0] + 1
                clusters = np.split(ys, splits)
                best = max(clusters, key=lambda c: c.size)
                y_val = float(np.median(best))
        else:
            splits = np.where(np.diff(ys) > 3)[0] + 1
            clusters = np.split(ys, splits)
            medians = [float(np.median(c)) for c in clusters]
            best_y = min(medians, key=lambda m: abs(m - prev_y))
            gap_cols = (x_index - prev_x_idx) if prev_x_idx is not None else 1
            max_jump = base_jump * min(2.5, 1.0 + max(0, gap_cols - 10) / 30.0)
            if abs(best_y - prev_y) > max_jump and len(points) >= 3:
                continue
            y_val = best_y
        prev_y = y_val
        prev_x_idx = x_index
        points.append((left + x_index, top + y_val))

    return _sample_segments(points, samples, max_gap, excluded_full)


def _trace_roi(roi,width,height,inset):
    if type(inset) is not int or inset<0:
        raise ValueError("frame_inset must be a nonnegative number of pixels")
    left,top,right,bottom=_normalise_roi(roi,width,height)
    if inset==2 and min(right-left,bottom-top)<=12:
        inset=0
    if 2*inset>=min(right-left,bottom-top):
        raise ValueError("frame_inset leaves no plot area")
    return left+inset,top+inset,right-inset,bottom-inset


def extract_multi_curves(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    series_list: Sequence[dict[str, Any]],
    roi: Sequence[float] | None = None,
    samples: int | None = 100,
    color_space: str = "lab",
    track_continuity: bool = True,
    exclude_boxes: Sequence[Sequence[float]] | None = None,
    frame_inset: int = 2,
) -> list[dict[str, Any]]:
    """Trace curves without filling gaps by default.

    Each series can opt into interpolation across up to ``max_gap`` missing
    pixel columns. Disconnected runs are distinguished by ``segment_id``.
    """
    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    eff_roi = _trace_roi(eff_roi,width,height,frame_inset)

    excluded_full = _build_exclusion_mask(height, width, exclude_boxes)

    records: list[dict[str, Any]] = []
    for idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"series_{idx}"))
        color = spec.get("color")
        default_tol = 22.0 if color_space.lower() == "lab" else 65.0
        tol = float(spec.get("tolerance", default_tol))
        segments = _trace_curve(
            image_rgb, color, tol, eff_roi, samples, color_space,
            track_continuity, excluded_full, _max_gap(spec),
        )
        for segment_id, segment in enumerate(segments, 1):
            xs, ys = calibration.pixel_to_data(segment[:, 0], segment[:, 1])
            for x, y in zip(xs, ys):
                row = {"series": name, "x": float(x), "y": float(y)}
                if len(segments) > 1:
                    row["segment_id"] = segment_id
                records.append(row)
    return records


def extract_curve_band(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    series_list: Sequence[dict[str, Any]],
    roi: Sequence[float] | None = None,
    samples: int | None = 100,
    color_space: str = "lab",
    track_continuity: bool = True,
    exclude_boxes: Sequence[Sequence[float]] | None = None,
    min_band_height: int = 2,
    frame_inset: int = 2,
) -> list[dict[str, Any]]:
    """Extract shaded confidence/SD/CI ribbons as ``(series, x, y_low, y_mid, y_high)``.

    Each item in ``series_list`` accepts ``{"name": "...", "color": [R, G, B]}`` for the
    shaded ribbon fill, plus optional ``"tolerance"``, ``"line_color"`` (central trend curve
    RGB if present), ``"line_tolerance"``, and ``"max_internal_gap"`` (default 12 px, bridging
    gridlines or a central line splitting the shaded band). ``max_gap`` controls
    interpolation along X as in extract_multi_curves. Without detected central
    line pixels, y_mid is the midpoint in pixel space, not a statistical estimate.
    """
    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    left, top, right, bottom = _trace_roi(eff_roi,width,height,frame_inset)

    crop = image_rgb[top : bottom + 1, left : right + 1]
    bg_rgb = _estimate_plot_background_rgb(crop)
    excluded_full = _build_exclusion_mask(height, width, exclude_boxes)
    excluded_crop = excluded_full[top : bottom + 1, left : right + 1] if excluded_full is not None else None

    records: list[dict[str, Any]] = []
    for idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"ribbon_{idx}"))
        color = spec["color"]
        target_bg_d = _color_pair_distance(color, bg_rgb.tolist(), color_space=color_space)
        base_default_tol = 22.0 if color_space.lower() == "lab" else 65.0
        if "tolerance" in spec and spec["tolerance"] is not None:
            tol = float(spec["tolerance"])
        else:
            # Cap pastel/light ribbon tolerance so white plot background is not captured
            tol = min(base_default_tol, max(8.0 if color_space.lower() == "lab" else 22.0, target_bg_d * 0.78))

        dist = color_distance_map(crop, color, color_space=color_space)
        band_mask = dist <= tol
        band_mask &= ~_background_shield_mask(crop, dist, color, bg_rgb, color_space)
        if excluded_crop is not None:
            band_mask &= ~excluded_crop

        # Drop isolated tiny specks before tracking columns
        band_u8 = band_mask.astype(np.uint8) * 255
        n_lbl, lbl_img, stats, _ = cv2.connectedComponentsWithStats(band_u8, connectivity=8)
        min_comp_area = max(6, int(min_band_height) * 2)
        keep = (stats[:,cv2.CC_STAT_AREA] >= min_comp_area) | (stats[:,cv2.CC_STAT_WIDTH]>=4)
        keep[0]=False
        clean_band=keep[lbl_img]

        line_color = spec.get("line_color")
        line_mask: np.ndarray | None = None
        if line_color is not None:
            line_tol = float(spec.get("line_tolerance", 20.0 if color_space.lower() == "lab" else 55.0))
            ldist = color_distance_map(crop, line_color, color_space=color_space)
            line_mask = ldist <= line_tol
            if excluded_crop is not None:
                line_mask &= ~excluded_crop
            combined = clean_band | line_mask
        else:
            combined = clean_band

        max_gap = _max_gap(spec)
        max_internal_gap = _max_gap(spec, "max_internal_gap", 12)
        col_rows: list[tuple[float, float, float, float]] = []
        mid_flags = []
        prev_top: float | None = None
        prev_bot: float | None = None
        prev_x_idx: int | None = None
        base_jump = max(14.0, combined.shape[0] * 0.14)
        hard_jump_cap = max(24.0, combined.shape[0] * 0.25)

        for x_index in range(combined.shape[1]):
            ys = np.flatnonzero(combined[:, x_index])
            if ys.size < 1:
                if prev_x_idx is not None and x_index - prev_x_idx > max_gap:
                    prev_top = prev_bot = None
                continue
            splits = np.where(np.diff(ys) - 1 > max_internal_gap)[0] + 1
            clusters = np.split(ys, splits)
            valid_clusters = []
            for c in clusters:
                # A line can bridge a band internally. Only the fill can define
                # the outer bounds, never a nearby label or another trend line.
                fill = c[clean_band[c, x_index]]
                if fill.size and int(fill[-1]) - int(fill[0]) + 1 >= min_band_height:
                    valid_clusters.append(fill)
            if not valid_clusters:
                continue

            if not track_continuity or prev_top is None or prev_bot is None:
                if line_mask is not None:
                    line_backed = [
                        c
                        for c in valid_clusters
                        if bool(line_mask[c[0] : c[-1] + 1, x_index].any())
                    ]
                    pool = line_backed or valid_clusters
                else:
                    pool = valid_clusters
                chosen = max(pool, key=lambda c: (int(c[-1]) - int(c[0]), c.size))
            else:
                prev_mid = 0.5 * (prev_top + prev_bot)
                chosen = min(
                    valid_clusters,
                    key=lambda c: abs(0.5 * (float(c[0]) + float(c[-1])) - prev_mid),
                )
                chosen_mid = 0.5 * (float(chosen[0]) + float(chosen[-1]))
                gap_cols = (x_index - prev_x_idx) if prev_x_idx is not None else 1
                max_jump = min(hard_jump_cap, base_jump * min(1.8, 1.0 + max(0, gap_cols - 10) / 40.0))
                overlaps = not (float(chosen[-1]) < prev_top - 6 or float(chosen[0]) > prev_bot + 6)
                if not overlaps and abs(chosen_mid - prev_mid) > max_jump and len(col_rows) >= 3:
                    continue
                if line_mask is not None and not overlaps and len(col_rows) >= 3:
                    has_line = bool(line_mask[chosen[0] : chosen[-1] + 1, x_index].any())
                    if not has_line and abs(chosen_mid - prev_mid) > max(12.0, combined.shape[0] * 0.08):
                        continue

            y_top_rel = float(chosen[0])
            y_bot_rel = float(chosen[-1])
            # A mask cutting through a ribbon would create a spurious boundary.
            if excluded_crop is not None and excluded_crop[
                max(0, int(y_top_rel) - 1) : int(y_bot_rel) + 2, x_index
            ].any():
                prev_top = prev_bot = None
                continue
            has_mid = False
            if line_mask is not None:
                ly_start = int(y_top_rel)
                ly_end = int(y_bot_rel)
                l_ys = np.flatnonzero(line_mask[ly_start : ly_end + 1, x_index])
                if l_ys.size:
                    has_mid = True
                    y_mid_rel = float(np.median(l_ys + ly_start))
                else:
                    y_mid_rel = 0.5 * (y_top_rel + y_bot_rel)
            else:
                y_mid_rel = 0.5 * (y_top_rel + y_bot_rel)

            prev_top = y_top_rel
            prev_bot = y_bot_rel
            prev_x_idx = x_index
            col_rows.append((left + float(x_index), top + y_top_rel, top + y_mid_rel, top + y_bot_rel))
            mid_flags.append(float(has_mid))

        segments = _sample_segments(col_rows, samples, max_gap, excluded_full)
        columns = np.array([r[0] for r in col_rows])
        for segment_id, segment in enumerate(segments, 1):
            xs_px, yt_px, ym_px, yb_px = segment.T
            x_data, y_top_data = calibration.pixel_to_data(xs_px, yt_px)
            _, y_mid_data = calibration.pixel_to_data(xs_px, ym_px)
            _, y_bot_data = calibration.pixel_to_data(xs_px, yb_px)
            flags = np.interp(xs_px,columns,mid_flags)
            for xv, ya, ym, yb, flag in zip(x_data, y_top_data, y_mid_data, y_bot_data, flags):
                lo, hi = sorted((float(ya), float(yb)))
                row = {
                    "series": name, "x": float(xv), "y_low": lo,
                    "y_mid": float(np.clip(ym, lo, hi)), "y_high": hi,
                    "mid_source": "line" if flag==1 else "geometric" if flag==0 else "mixed",
                }
                if len(segments) > 1:
                    row["segment_id"] = segment_id
                records.append(row)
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
    excluded_mask: np.ndarray | None = None,
    trace_up: bool = True,
    trace_down: bool = True,
) -> tuple[float | None, float | None]:
    """Trace a vertical error bar upward and downward from ``(cx, anchor_y)``."""
    h, w = image_rgb.shape[:2]
    x0 = max(0, cx - search_half_width)
    x1 = min(w - 1, cx + search_half_width)
    y0 = max(0, top_limit)
    y1 = min(h - 1, bottom_limit)
    if y1 < y0 or x1 < x0:
        return (None, None)
    strip = image_rgb[y0 : y1 + 1, x0 : x1 + 1]
    dist = color_distance_map(strip, error_bar_color, color_space="rgb")
    matched = dist <= tolerance
    if excluded_mask is not None:
        excl_strip = excluded_mask[y0 : y1 + 1, x0 : x1 + 1]
        matched &= ~excl_strip
        row_excluded = excl_strip[:, cx - x0]
    else:
        row_excluded = None
    dark_row = matched.any(axis=1)

    rel_anchor = max(0, min(dark_row.size - 1, anchor_y - y0))

    # Trace upward from anchor
    top_hit: int | None = None
    if trace_up:
        gap = 0
        started = False
        for r in range(rel_anchor, -1, -1):
            if row_excluded is not None and row_excluded[r]:
                if gap == 0:
                    top_hit = None  # A mask cutting the stem is not a visible endpoint.
                break
            if dark_row[r]:
                top_hit = y0 + r
                started = True
                gap = 0
            else:
                gap += 1
                limit = max_gap if started else 6
                if gap > limit:
                    break

    # Trace downward from anchor
    bot_hit: int | None = None
    if trace_down:
        gap = 0
        started = False
        for r in range(rel_anchor, dark_row.size):
            if row_excluded is not None and row_excluded[r]:
                if gap == 0:
                    bot_hit = None
                break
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
    return tuple(cap_position(image_rgb,cx,hit,anchor_y,error_bar_color,tolerance,excluded_mask)
                 for hit in (top_hit,bot_hit))


def _detect_horizontal_error_bar(
    image_rgb: np.ndarray,
    anchor_x: int,
    cy: int,
    left_limit: int,
    right_limit: int,
    error_bar_color: Sequence[int] = (0, 0, 0),
    tolerance: float = 85.0,
    search_half_width: int = 3,
    max_gap: int = 4,
    excluded_mask: np.ndarray | None = None,
    trace_left: bool = True,
    trace_right: bool = True,
) -> tuple[float | None, float | None]:
    """Trace a horizontal error bar leftward and rightward from ``(anchor_x, cy)``."""
    return _detect_vertical_error_bar(
        image_rgb.swapaxes(0, 1), cy, anchor_x, left_limit, right_limit,
        error_bar_color=error_bar_color, tolerance=tolerance,
        search_half_width=search_half_width, max_gap=max_gap,
        excluded_mask=excluded_mask.T if excluded_mask is not None else None,
        trace_up=trace_left, trace_down=trace_right,
    )


def _record_error_endpoints(
    row: dict[str, Any],
    calibration: AxisCalibration,
    center_pixel: float,
    endpoints: tuple[float | None, float | None],
    *,
    horizontal: bool = False,
) -> None:
    """Keep physical endpoint positions, but order error limits in data units."""
    value = row["value"] if "value" in row else row["y"]
    sides = ("left", "right") if horizontal else ("top", "bottom")
    for side, px in zip(sides, endpoints):
        if px is None:
            continue
        if horizontal:
            endpoint, _ = calibration.pixel_to_data(px, center_pixel)
        else:
            _, endpoint = calibration.pixel_to_data(center_pixel, px)
        high = endpoint > value
        row["err_high" if high else "err_low"] = float(endpoint)
        if "value" in row:
            row["err_plus" if high else "err_minus"] = abs(float(endpoint) - value)
        row[f"err_{side}_pixel"] = px


def _fill_small_holes(mask_u8: np.ndarray, max_hole_area: int, max_hole_dim: int) -> np.ndarray:
    """Fill tiny enclosed background holes (e.g. polka-dot bar patterns) without touching adjacent bars."""
    inv = (mask_u8 == 0).astype(np.uint8) * 255
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    h, w = mask_u8.shape[:2]
    out = mask_u8.copy()
    for lbl in range(1, n_lbl):
        hx = int(stats[lbl, cv2.CC_STAT_LEFT])
        hy = int(stats[lbl, cv2.CC_STAT_TOP])
        hw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        hh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        # Never fill exterior background touching crop boundary
        if hx == 0 or hy == 0 or hx + hw >= w or hy + hh >= h:
            continue
        if area <= max_hole_area and hw <= max_hole_dim and hh <= max_hole_dim:
            patch=out[hy:hy+hh,hx:hx+hw]
            patch[labels[hy:hy+hh,hx:hx+hw] == lbl] = 255
    return out


def _extract_outlined_bars_for_series(
    crop: np.ndarray,
    left: int,
    top: int,
    base_x_px: float,
    base_y_px: float,
    orientation: str,
    spec: dict[str, Any],
    bg_rgb: np.ndarray,
    color_space: str,
    min_bar_width: int,
    min_bar_height: int,
    excluded_crop: np.ndarray | None,
    require_baseline_anchor: bool = True,
) -> list[tuple[int, int, int, int, float]]:
    """Detect enclosed outlined bar rectangles via outline barrier + baseline-sealed flood-fill.

    Returns list of ``(ax0, ay0, ax1, ay1, tip_pixel)`` in full-image pixel coordinates.
    """
    ch, cw = crop.shape[:2]
    outline_color = spec.get("outline_color")
    if outline_color is not None:
        outline_tol = float(spec.get("outline_tolerance", 95.0))
        barrier = (color_distance_map(crop, outline_color, color_space="rgb") <= outline_tol).astype(np.uint8) * 255
    else:
        bg_dist_rgb = color_distance_map(crop, [int(round(float(v))) for v in bg_rgb], color_space="rgb")
        barrier = (bg_dist_rgb >= 95.0).astype(np.uint8) * 255

    if excluded_crop is not None:
        barrier[excluded_crop] = 0

    # Seal 1-px antialiasing breaks at corners without collapsing narrow bar interiors
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    barrier = cv2.morphologyEx(barrier, cv2.MORPH_CLOSE, cross)

    padded_barrier = np.zeros((ch + 2, cw + 2), dtype=np.uint8)
    padded_barrier[1:-1, 1:-1] = barrier

    # Explicitly seal the baseline inside the crop so bars resting on the axis are closed
    if orientation == "vertical":
        rel_by = max(0, min(ch - 1, int(round(base_y_px)) - top))
        padded_barrier[1 + rel_by, 1:-1] = 255
    else:
        rel_bx = max(0, min(cw - 1, int(round(base_x_px)) - left))
        padded_barrier[1:-1, 1 + rel_bx] = 255

    flood = (padded_barrier == 0).astype(np.uint8) * 255
    ff_mask = np.zeros((ch + 4, cw + 4), dtype=np.uint8)
    cv2.floodFill(flood, ff_mask, (0, 0), 128)
    enclosed = (flood[1:-1, 1:-1] == 255).astype(np.uint8) * 255

    if excluded_crop is not None:
        enclosed[excluded_crop] = 0

    target_color = spec.get("color")
    if "tolerance" in spec and spec["tolerance"] is not None:
        tol = float(spec["tolerance"])
    else:
        if target_color is None or _is_achromatic(target_color):
            tol = 10.0 if color_space.lower() == "lab" else 28.0
        else:
            tol = 22.0 if color_space.lower() == "lab" else 65.0

    min_int_w = max(3, min_bar_width - 3)
    min_int_h = max(2, min_bar_height - 2)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(enclosed, connectivity=4)

    candidates: list[tuple[int, int, int, int, float]] = []
    for lbl in range(1, num_labels):
        bx = int(stats[lbl, cv2.CC_STAT_LEFT])
        by = int(stats[lbl, cv2.CC_STAT_TOP])
        bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])

        if bw < min_int_w or bh < min_int_h:
            continue
        if orientation == "vertical" and bw > cw * 0.55:
            continue
        if orientation == "horizontal" and bh > ch * 0.55:
            continue
        fill_ratio = area / max(1, bw * bh)
        if fill_ratio < 0.55:
            continue

        # Check interior color against target color (when specified)
        if target_color is not None:
            comp_mask = (labels[by : by + bh, bx : bx + bw] == lbl).astype(np.uint8)
            if bw >= 5 and bh >= 5:
                eroded = cv2.erode(comp_mask, np.ones((3, 3), dtype=np.uint8))
                if eroded.any():
                    comp_mask = eroded
            interior_px = crop[by : by + bh, bx : bx + bw][comp_mask > 0]
            if interior_px.size == 0:
                continue
            med_rgb = np.median(interior_px, axis=0)
            d_target = _color_pair_distance(med_rgb.tolist(), target_color, color_space=color_space)
            # On slightly off-white scanned paper, white target [255,255,255] also matches paper bg
            if _is_near_white(target_color) and _is_near_white(bg_rgb.tolist()):
                d_bg = _color_pair_distance(med_rgb.tolist(), bg_rgb.tolist(), color_space=color_space)
                d_match = min(d_target, d_bg)
            else:
                d_match = d_target
            if d_match > tol:
                continue

        # Snap outer box edges by stepping across the full-width bar border (ignoring narrow stems)
        max_border_step = min(12, max(5, int(round(max(cw, ch) * 0.015))))
        top_outer = by
        for step in range(1, max_border_step + 1):
            yy = by - step
            if yy < 0:
                break
            if float((barrier[yy, bx : bx + bw] > 0).mean()) >= 0.55:
                top_outer = yy
            else:
                break

        bot_outer = by + bh - 1
        for step in range(1, max_border_step + 1):
            yy = (by + bh - 1) + step
            if yy >= ch:
                break
            if float((barrier[yy, bx : bx + bw] > 0).mean()) >= 0.55:
                bot_outer = yy
            else:
                break

        left_outer = bx
        for step in range(1, max_border_step + 1):
            xx = bx - step
            if xx < 0:
                break
            if float((barrier[by : by + bh, xx] > 0).mean()) >= 0.55:
                left_outer = xx
            else:
                break

        right_outer = bx + bw - 1
        for step in range(1, max_border_step + 1):
            xx = (bx + bw - 1) + step
            if xx >= cw:
                break
            if float((barrier[by : by + bh, xx] > 0).mean()) >= 0.55:
                right_outer = xx
            else:
                break

        ax0, ay0 = left + left_outer, top + top_outer
        ax1, ay1 = left + right_outer, top + bot_outer

        # Baseline anchor filter rejects floating legend boxes, text enclosures, and markers
        if orientation == "vertical":
            anchor_tol = max(14.0, ch * 0.08)
            dist_top = abs(ay0 - base_y_px)
            dist_bot = abs(ay1 - base_y_px)
            if require_baseline_anchor and min(dist_top, dist_bot) > anchor_tol:
                continue
            if dist_top >= dist_bot:
                # Bar extends upward; nominal edge is midpoint of the top border stroke
                tip_px = top + 0.5 * (top_outer + max(top_outer, by - 1))
            else:
                tip_px = top + 0.5 * (bot_outer + min(bot_outer, by + bh))
        else:
            anchor_tol = max(14.0, cw * 0.08)
            dist_right = abs(ax1 - base_x_px)
            dist_left = abs(ax0 - base_x_px)
            if require_baseline_anchor and min(dist_right, dist_left) > anchor_tol:
                continue
            if dist_right >= dist_left:
                tip_px = left + 0.5 * (right_outer + min(right_outer, bx + bw))
            else:
                tip_px = left + 0.5 * (left_outer + max(left_outer, bx - 1))

        candidates.append((ax0, ay0, ax1, ay1, float(tip_px)))

    return candidates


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
    exclude_boxes: Sequence[Sequence[float]] | None = None,
    bar_mode: str = "auto",
    require_baseline_anchor: bool = True,
) -> list[dict[str, Any]]:
    """Extract bar values (and optional error bars) from vertical or horizontal bar charts.

    Supports saturated colored bars, grayscale/black/patterned solid bars, and white/hollow
    outlined bars (automatically selected in ``bar_mode='auto'`` when target color is
    near-white or near plot background, or forced via ``bar_mode='outlined'``). Set
    ``require_baseline_anchor=False`` for stacked bar charts whose upper segments do not
    touch the axis baseline.
    """
    if orientation not in {"vertical", "horizontal"}:
        raise ValueError("orientation must be 'vertical' or 'horizontal'")
    if bar_mode not in {"auto", "filled", "outlined"}:
        raise ValueError("bar_mode must be 'auto', 'filled', or 'outlined'")

    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    left, top, right, bottom = _normalise_roi(eff_roi, width, height)
    if right - left > 12 and bottom - top > 12:
        left, top, right, bottom = left + 2, top + 2, right - 2, bottom - 2
    crop = image_rgb[top : bottom + 1, left : right + 1]
    ch, cw = crop.shape[:2]
    bg_rgb = _estimate_plot_background_rgb(crop)

    excluded_full = _build_exclusion_mask(height, width, exclude_boxes)
    excluded_crop = excluded_full[top : bottom + 1, left : right + 1] if excluded_full is not None else None

    value_scale = calibration.y_scale if orientation == "vertical" else calibration.x_scale
    if not math.isfinite(baseline_data) or (value_scale == "log" and baseline_data <= 0):
        raise ValueError("baseline_data must be finite and positive on a logarithmic value axis")
    base_x_px, base_y_px = calibration.data_to_pixel(
        baseline_data if orientation == "horizontal" else calibration.x_data_min,
        baseline_data if orientation == "vertical" else calibration.y_data_min,
    )
    base_y_px = float(np.clip(base_y_px, top, bottom))
    base_x_px = float(np.clip(base_x_px, left, right))

    bars: list[dict[str, Any]] = []
    for s_idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"series_{s_idx}"))
        color = spec.get("color")
        series_mode = str(spec.get("bar_mode", spec.get("mode", bar_mode))).lower()
        if series_mode not in {"auto", "filled", "outlined"}:
            raise ValueError(f"Unsupported bar_mode for series '{name}': {series_mode}")
        series_anchor = bool(spec.get("require_baseline_anchor", require_baseline_anchor))

        edge_mode=spec.get("edge_mode","auto")
        if edge_mode not in ("auto","fill"):
            raise ValueError("edge_mode must be auto or fill")
        use_outlined = series_mode == "outlined" or (
            series_mode == "auto" and (color is None or _is_near_background(color, bg_rgb))
        )

        detected_boxes: list[tuple[int, int, int, int, float]] = []
        if use_outlined:
            detected_boxes = _extract_outlined_bars_for_series(
                crop=crop,
                left=left,
                top=top,
                base_x_px=base_x_px,
                base_y_px=base_y_px,
                orientation=orientation,
                spec=spec,
                bg_rgb=bg_rgb,
                color_space=color_space,
                min_bar_width=min_bar_width,
                min_bar_height=min_bar_height,
                excluded_crop=excluded_crop,
                require_baseline_anchor=series_anchor,
            )
            bar_matches_err = False
        else:
            if color is None:
                raise ValueError(f"Series '{name}' requires 'color' when bar_mode='filled'")
            is_achrom = _is_achromatic(color)
            if "tolerance" in spec and spec["tolerance"] is not None:
                tol = float(spec["tolerance"])
            else:
                if is_achrom:
                    tol = 14.0 if color_space.lower() == "lab" else 36.0
                else:
                    tol = 22.0 if color_space.lower() == "lab" else 65.0

            dist = color_distance_map(crop, color, color_space=color_space)
            mask_bool = dist <= tol
            mask_bool &= ~_background_shield_mask(crop, dist, color, bg_rgb, color_space)
            if excluded_crop is not None:
                mask_bool &= ~excluded_crop
            mask = mask_bool.astype(np.uint8) * 255

            if is_achrom and float(np.mean(color)) < 110.0:
                # Seal tiny interior pattern dots (e.g. polka-dot black bars) without merging adjacent bars
                mask = _fill_small_holes(
                    mask,
                    max_hole_area=max(36, int(cw * ch * 0.0003)),
                    max_hole_dim=max(10, int(min(cw, ch) * 0.025)),
                )
                # Resolution-adaptive opening severs thick 1-8 px outlines of adjacent bars & error-bar stems
                open_w = max(min(5, max(3, min_bar_width - 1)), min(11, int(round(cw * 0.0095))))
                open_h = max(min(3, max(2, min_bar_height - 1)), min(9, int(round(ch * 0.0095))))
                open_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (open_w, open_h))
                mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, open_kernel)
            else:
                # Close tiny internal gaps from horizontal gridlines or fine stripes
                kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
                mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

            if excluded_crop is not None:
                mask[excluded_crop] = 0

            num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
            for lbl in range(1, num_labels):
                bx = int(stats[lbl, cv2.CC_STAT_LEFT])
                by = int(stats[lbl, cv2.CC_STAT_TOP])
                bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
                bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
                if bw < min_bar_width or bh < min_bar_height:
                    continue

                # Trim protruding same-colored error-bar stems / thin spurs using row/column fill profile
                comp = labels[by : by + bh, bx : bx + bw] == lbl
                if orientation == "vertical":
                    row_fill = comp.mean(axis=1)
                    good_rows = np.flatnonzero(row_fill >= 0.35)
                    if good_rows.size == 0:
                        continue
                    r0, r1 = int(good_rows[0]), int(good_rows[-1])
                    sub = comp[r0 : r1 + 1, :]
                    col_fill = sub.mean(axis=0)
                    good_cols = np.flatnonzero(col_fill >= 0.25)
                    if good_cols.size == 0:
                        continue
                    c0, c1 = int(good_cols[0]), int(good_cols[-1])
                else:
                    col_fill = comp.mean(axis=0)
                    good_cols = np.flatnonzero(col_fill >= 0.35)
                    if good_cols.size == 0:
                        continue
                    c0, c1 = int(good_cols[0]), int(good_cols[-1])
                    sub = comp[:, c0 : c1 + 1]
                    row_fill = sub.mean(axis=1)
                    good_rows = np.flatnonzero(row_fill >= 0.25)
                    if good_rows.size == 0:
                        continue
                    r0, r1 = int(good_rows[0]), int(good_rows[-1])

                tbx, tby = bx + c0, by + r0
                tbw, tbh = c1 - c0 + 1, r1 - r0 + 1
                if tbw < min_bar_width or tbh < min_bar_height:
                    continue
                trimmed_area = int(comp[r0 : r1 + 1, c0 : c1 + 1].sum())
                fill_ratio = trimmed_area / max(1, tbw * tbh)
                if fill_ratio < 0.45:
                    continue

                ax0, ay0 = left + tbx, top + tby
                ax1, ay1 = ax0 + tbw - 1, ay0 + tbh - 1
                if orientation == "vertical":
                    anchor_tol = max(14.0, ch * 0.08)
                    dist_top = abs(ay0 - base_y_px)
                    dist_bot = abs(ay1 - base_y_px)
                    if series_anchor and min(dist_top, dist_bot) > anchor_tol:
                        continue
                    tip_px = float(ay0) if dist_top >= dist_bot else float(ay1)
                else:
                    anchor_tol = max(14.0, cw * 0.08)
                    dist_right = abs(ax1 - base_x_px)
                    dist_left = abs(ax0 - base_x_px)
                    if series_anchor and min(dist_right, dist_left) > anchor_tol:
                        continue
                    tip_px = float(ax1) if dist_right >= dist_left else float(ax0)
                detected_boxes.append((ax0, ay0, ax1, ay1, tip_px))

            bar_matches_err = _color_pair_distance(color, error_bar_color, color_space="rgb") <= error_bar_tolerance

        for ax0, ay0, ax1, ay1, tip_px in detected_boxes:
            cx = (ax0 + ax1) / 2.0
            cy = (ay0 + ay1) / 2.0
            if _touches_exclusion(excluded_full, ax0, ay0, ax1, ay1):
                continue
            ink_radius = 0.0
            if use_outlined:
                # tip_px is the center of the measured border, ax/ay its outer edge.
                ends = (ax0,ax1) if orientation=="horizontal" else (ay0,ay1)
                ink_radius=min(abs(tip_px-v) for v in ends)+1
            elif edge_mode=="auto":
                rim=outline_tip(image_rgb,(ax0,ay0,ax1,ay1),tip_px,
                                orientation=="horizontal",excluded_full)
                if rim is not None:
                    tip_px,outline_width=rim
                    ink_radius=outline_width/2+1

            def beyond_ink(first,second):
                return tuple(v if v is not None and abs(v-tip_px)>ink_radius else None
                             for v in (first,second))

            if orientation == "vertical":
                x_val, y_val = calibration.pixel_to_data(cx, tip_px)
                record: dict[str, Any] = {
                    "series": name,
                    "center_pixel": round(cx, 2),
                    "tip_pixel": round(tip_px, 2),
                    "x": float(x_val),
                    "value": float(y_val),
                    "bar_box": [ax0, ay0, ax1, ay1],
                }
                if detect_error_bars:
                    extends_up = abs(ay0 - base_y_px) >= abs(ay1 - base_y_px)
                    trace_up = not (bar_matches_err and not extends_up)
                    trace_down = not (bar_matches_err and extends_up)
                    etop, ebot = _detect_vertical_error_bar(
                        image_rgb,
                        int(round(cx)),
                        int(round(tip_px)),
                        top,
                        bottom,
                        error_bar_color=error_bar_color,
                        tolerance=error_bar_tolerance,
                        excluded_mask=excluded_full,
                        trace_up=trace_up,
                        trace_down=trace_down,
                    )
                    _record_error_endpoints(record, calibration, cx, beyond_ink(etop,ebot))
                bars.append(record)
            else:
                x_val, y_val = calibration.pixel_to_data(tip_px, cy)
                record = {
                    "series": name,
                    "center_pixel": round(cy, 2),
                    "tip_pixel": round(tip_px, 2),
                    "y": float(y_val),
                    "value": float(x_val),
                    "bar_box": [ax0, ay0, ax1, ay1],
                }
                if detect_error_bars:
                    extends_right = abs(ax1 - base_x_px) >= abs(ax0 - base_x_px)
                    trace_right = not (bar_matches_err and not extends_right)
                    trace_left = not (bar_matches_err and extends_right)
                    eleft, eright = _detect_horizontal_error_bar(
                        image_rgb,
                        int(round(tip_px)),
                        int(round(cy)),
                        left,
                        right,
                        error_bar_color=error_bar_color,
                        tolerance=error_bar_tolerance,
                        excluded_mask=excluded_full,
                        trace_left=trace_left,
                        trace_right=trace_right,
                    )
                    _record_error_endpoints(record, calibration, cy, beyond_ink(eleft,eright), horizontal=True)
                bars.append(record)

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
    exclude_boxes: Sequence[Sequence[float]] | None = None,
) -> list[dict[str, Any]]:
    """Extract scatter-plot marker centroids (and optional vertical error bars) per series."""
    height, width = image_rgb.shape[:2]
    eff_roi = list(roi) if roi is not None else calibration.plot_box()
    left, top, right, bottom = _normalise_roi(eff_roi, width, height)
    if right - left > 12 and bottom - top > 12:
        left, top, right, bottom = left + 2, top + 2, right - 2, bottom - 2
    crop = image_rgb[top : bottom + 1, left : right + 1]

    excluded_full = _build_exclusion_mask(height, width, exclude_boxes)
    excluded_crop = excluded_full[top : bottom + 1, left : right + 1] if excluded_full is not None else None

    records: list[dict[str, Any]] = []
    for s_idx, spec in enumerate(series_list, 1):
        name = str(spec.get("name", f"series_{s_idx}"))
        color = spec["color"]
        default_tol = 22.0 if color_space.lower() == "lab" else 65.0
        tol = float(spec.get("tolerance", default_tol))

        dist = color_distance_map(crop, color, color_space=color_space)
        mask_bool = dist <= tol
        if excluded_crop is not None:
            mask_bool &= ~excluded_crop
        mask = mask_bool.astype(np.uint8) * 255
        same_colour = detect_error_bars and _color_pair_distance(color, error_bar_color, "rgb") <= error_bar_tolerance
        if same_colour:
            # Separate narrow same-colour stems and caps before computing centroids.
            # Trace the error bars on the unchanged original image below.
            kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)

        pts_local: list[dict[str, Any]] = []
        crop_h, crop_w = crop.shape[:2]
        for lbl in range(1, num_labels):
            bx = int(stats[lbl, cv2.CC_STAT_LEFT])
            by = int(stats[lbl, cv2.CC_STAT_TOP])
            area = int(stats[lbl, cv2.CC_STAT_AREA])
            bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
            bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
            if area < min_area or area > max_area:
                continue
            aspect = max(bw, bh) / max(1, min(bw, bh))
            if aspect > 4.0:
                continue  # Skip thin line segments or axis fragments
            touches_border = bx == 0 or by == 0 or bx + bw >= crop_w or by + bh >= crop_h
            if touches_border and aspect >= 1.8:
                continue  # Skip inward axis tick marks touching plot frame border
            cx = left + float(centroids[lbl][0])
            cy = top + float(centroids[lbl][1])
            if _touches_exclusion(excluded_crop, bx, by, bx + bw - 1, by + bh - 1):
                continue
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
                    excluded_mask=excluded_full,
                )
                # The top and bottom of the marker itself are not error bars.
                margin = 1 if same_colour else 0  # opening can remove a one-pixel tip
                if etop is not None and etop >= top + by - margin:
                    etop = None
                if ebot is not None and ebot <= top + by + bh - 1 + margin:
                    ebot = None
                _record_error_endpoints(rec, calibration, cx, (etop, ebot))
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
    """Convert agent-read pixel coordinates directly into calibrated X/Y data values.

    Preserves optional boxplot/grouping fields such as ``group``, ``stat`` (e.g.
    ``min``/``q1``/``median``/``q3``/``max``), ``category``, ``panel``, and ``note``.
    """
    reserved = {"point_id", "series", "label", "group", "stat", "x_pixel", "y_pixel", "x", "y"}
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(pixel_points, 1):
        xp = float(item["x_pixel"])
        yp = float(item["y_pixel"])
        xv, yv = calibration.pixel_to_data(xp, yp)
        default_label = (
            f"{item['group']}_{item['stat']}"
            if item.get("group") is not None and item.get("stat") is not None
            else f"P{idx}"
        )
        row: dict[str, Any] = {
            "point_id": idx,
            "series": str(item.get("series", "manual")),
            "label": str(item.get("label", default_label)),
        }
        if item.get("group") is not None:
            row["group"] = str(item["group"])
        if item.get("stat") is not None:
            row["stat"] = str(item["stat"])
        for key, val in item.items():
            if key in reserved or val is None:
                continue
            if isinstance(val, (str, int, float, bool)):
                row[key] = val
        row["x_pixel"] = xp
        row["y_pixel"] = yp
        row["x"] = float(xv)
        row["y"] = float(yv)
        out.append(row)
    return out


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    fill: tuple[int, int, int],
    width: int = 2,
    dash: int = 6,
    gap: int = 4,
) -> None:
    x0, y0 = p0
    x1, y1 = p1
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 1e-6:
        return
    ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
    pos = 0.0
    step = float(dash + gap)
    while pos < dist:
        end = min(dist, pos + dash)
        draw.line(
            [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)],
            fill=fill,
            width=width,
        )
        pos += step


def _draw_dashed_rect(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    fill: tuple[int, int, int],
    width: int = 2,
    dash: int = 6,
    gap: int = 4,
) -> None:
    x0, y0, x1, y1 = box
    _draw_dashed_line(draw, (x0, y0), (x1, y0), fill=fill, width=width, dash=dash, gap=gap)
    _draw_dashed_line(draw, (x1, y0), (x1, y1), fill=fill, width=width, dash=dash, gap=gap)
    _draw_dashed_line(draw, (x1, y1), (x0, y1), fill=fill, width=width, dash=dash, gap=gap)
    _draw_dashed_line(draw, (x0, y1), (x0, y0), fill=fill, width=width, dash=dash, gap=gap)


def _overlay_segments(
    rows: Sequence[dict[str, Any]],
) -> list[tuple[int, list[dict[str, Any]]]]:
    """Keep a series' colour across disconnected runs without drawing between them."""
    colours: dict[str, int] = {}
    segments: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for row in rows:
        idx = colours.setdefault(str(row.get("series", "")), len(colours))
        segments.setdefault((idx, row.get("segment_id", 1)), []).append(row)
    return [(idx, group) for (idx, _), group in segments.items()]


def render_verification_overlay(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    output_path: str | Path,
    curves: Sequence[dict[str, Any]] | None = None,
    bars: Sequence[dict[str, Any]] | None = None,
    scatters: Sequence[dict[str, Any]] | None = None,
    pixel_points: Sequence[dict[str, Any]] | None = None,
    ribbons: Sequence[dict[str, Any]] | None = None,
    exclude_boxes: Sequence[Sequence[float]] | None = None,
    intervals: Sequence[dict[str, Any]] | None = None,
    boxes: Sequence[dict[str, Any]] | None = None,
    numeric_axes: dict[str,bool] | None = None,
) -> Path:
    """Render visual QA overlay showing calibration frame, masks, and every extracted datum."""
    height, width = image_rgb.shape[:2]
    base_rgba = Image.fromarray(image_rgb).convert("RGBA")
    tint = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(tint)

    norm_excl = _normalise_exclude_boxes(exclude_boxes, width, height)
    for x0, y0, x1, y1 in norm_excl:
        tdraw.rectangle([x0, y0, x1, y1], fill=(255, 155, 45, 42))

    palette_overlay = [
        (0, 220, 255),
        (255, 190, 0),
        (255, 0, 200),
        (40, 230, 80),
        (255, 80, 0),
    ]

    # Pre-render translucent ribbon polygons onto RGBA overlay
    ribbon_series: list[tuple[tuple[int, int, int], list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]] = []
    if ribbons:
        for s_idx, rows in _overlay_segments(ribbons):
            col = palette_overlay[s_idx % len(palette_overlay)]
            xs = np.asarray([r["x"] for r in rows], dtype=np.float64)
            y_hi = np.asarray([r["y_high"] for r in rows], dtype=np.float64)
            y_mid = np.asarray([r["y_mid"] if r.get("mid_source","line")=="line" else np.nan
                                for r in rows], dtype=np.float64)
            y_lo = np.asarray([r["y_low"] for r in rows], dtype=np.float64)
            px_hi, py_hi = calibration.data_to_pixel(xs, y_hi)
            px_mid, py_mid = calibration.data_to_pixel(xs, y_mid)
            px_lo, py_lo = calibration.data_to_pixel(xs, y_lo)
            upper_pts = [(float(a), float(b)) for a, b in zip(px_hi, py_hi)]
            mid_pts = [(float(a), float(b)) for a, b in zip(px_mid, py_mid)]
            lower_pts = [(float(a), float(b)) for a, b in zip(px_lo, py_lo)]
            if rows[0].get("sample_method"):
                for high,mid,low in zip(upper_pts,mid_pts,lower_pts):
                    ribbon_series.append((col,[high],[mid],[low]))
                continue
            if len(upper_pts) >= 2:
                poly = upper_pts + list(reversed(lower_pts))
                tdraw.polygon(poly, fill=(col[0], col[1], col[2], 45))
            ribbon_series.append((col, upper_pts, mid_pts, lower_pts))

    img = Image.alpha_composite(base_rgba, tint).convert("RGB")
    draw = ImageDraw.Draw(img)
    font = _load_font(12)
    small = _load_font(10)

    # 0. Dashed borders for exclusion zones
    for x0, y0, x1, y1 in norm_excl:
        _draw_dashed_rect(draw, (x0, y0, x1, y1), fill=(215, 115, 25), width=2, dash=6, gap=4)
        if (x1 - x0) >= 28 and (y1 - y0) >= 14:
            draw.text((x0 + 3, y0 + 2), "EXCL", fill=(185, 90, 15), font=small)

    # 1. Calibration frame in lime green
    x0, y0, x1, y1 = calibration.plot_box()
    draw.rectangle([x0, y0, x1, y1], outline=(0, 200, 70), width=2)
    show=numeric_axes or {"x":True,"y":True}
    if show["y"]:
        draw.text((x0 + 4, max(2, y0 - 16)), f"Y={calibration.y_data_max:g}", fill=(0, 150, 40), font=font)
    bottom_labels=[]
    if show["x"]:
        bottom_labels.append(f"X={calibration.x_data_min:g}")
        draw.text((max(2, x1 - 95), y1 + 3), f"X={calibration.x_data_max:g}", fill=(0, 150, 40), font=font)
    if show["y"]:
        bottom_labels.append(f"Y={calibration.y_data_min:g}")
    draw.text((x0 + 4,y1 + 3),", ".join(bottom_labels),fill=(0,150,40),font=font)

    # 2. Ribbons (upper, lower, and center envelopes)
    for col, upper_pts, mid_pts, lower_pts in ribbon_series:
        if len(upper_pts) >= 2:
            draw.line(upper_pts, fill=col, width=2)
            draw.line(lower_pts, fill=col, width=2)
            for p_a, p_b in zip(mid_pts[:-1], mid_pts[1:]):
                if math.isfinite(p_a[1]) and math.isfinite(p_b[1]):
                    _draw_dashed_line(draw, p_a, p_b, fill=(30, 30, 30), width=1, dash=4, gap=3)
        elif upper_pts and math.isfinite(mid_pts[0][1]):
            x,y=mid_pts[0]
            draw.ellipse([x-2,y-2,x+2,y+2],fill=(240,40,80))
        step = max(1, len(upper_pts) // 20)
        for a, b in upper_pts[::step]:
            draw.ellipse([a - 2, b - 2, a + 2, b + 2], outline=(20, 20, 20), fill=col)
        for a, b in lower_pts[::step]:
            draw.ellipse([a - 2, b - 2, a + 2, b + 2], outline=(20, 20, 20), fill=col)

    # 3. Curves
    if curves:
        for s_idx, rows in _overlay_segments(curves):
            col = palette_overlay[s_idx % len(palette_overlay)]
            xs = np.asarray([r["x"] for r in rows], dtype=np.float64)
            ys = np.asarray([r["y"] for r in rows], dtype=np.float64)
            px, py = calibration.data_to_pixel(xs, ys)
            pts = [(float(a), float(b)) for a, b in zip(px, py)]
            if len(pts) >= 2 and not rows[0].get("sample_method"):
                draw.line(pts, fill=col, width=2)
            for a, b in pts[:: max(1, len(pts) // 25)]:
                draw.ellipse([a - 3, b - 3, a + 3, b + 3], outline=(20, 20, 20), fill=col)

    # 4. Bars + vertical/horizontal error bar endpoints
    if bars:
        for bar in bars:
            ax0, ay0, ax1, ay1 = bar["bar_box"]
            cx = (ax0 + ax1) / 2.0
            cy = (ay0 + ay1) / 2.0
            tip = bar["tip_pixel"]
            draw.rectangle([ax0, ay0, ax1, ay1], outline=(0, 210, 255), width=2)
            is_horizontal = (bar.get("orientation") == "horizontal") or ("x" not in bar)
            if not is_horizontal:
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
                draw.text((tip + 4, max(2, cy - 7)), f"{bar['value']:.3g}", fill=(200, 0, 140), font=font)
                if "err_left_pixel" in bar:
                    el = bar["err_left_pixel"]
                    draw.line([(el, cy - 6), (el, cy + 6)], fill=(255, 40, 0), width=2)
                if "err_right_pixel" in bar:
                    er = bar["err_right_pixel"]
                    draw.line([(er, cy - 6), (er, cy + 6)], fill=(255, 40, 0), width=2)

    # 5. Scatters / manual pixel points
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

            for side in ("left","right"):
                key = f"err_{side}_pixel"
                if key in pt:
                    end = float(pt[key])
                    draw.line([(end,py-4),(end,py+4)],fill=(255,40,0),width=2)

    if boxes:
        from .vector_boxes import draw_boxes

        draw_boxes(draw,boxes,calibration)
    if intervals:
        from .intervals import draw_intervals

        draw_intervals(draw, intervals)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out
