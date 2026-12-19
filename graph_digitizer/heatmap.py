"""Quantitative heatmaps read against a printed, continuous color scale."""

from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path

import cv2
import numpy as np

from .core import calibrate_axes, load_image_rgb, save_image_rgb, write_records_csv
from .grid import cell_info, grid_overlay, labels, locate_cell, manual_grid, missing_cells


def _lab(colors):
    """CIE L*a*b* using OpenCV's float input convention."""
    return cv2.cvtColor(
        np.asarray(colors, dtype=np.float32).reshape(-1, 1, 3) / 255.0, cv2.COLOR_RGB2LAB
    ).reshape(-1, 3)


def _legend(image, spec):
    if not isinstance(spec, dict) or spec.keys() - {
        "ticks",
        "scale",
        "check_ticks",
        "max_residual_px",
        "strip_radius",
        "max_distance",
    }:
        raise ValueError(
            "Use ticks, scale, check_ticks, max_residual_px, strip_radius and max_distance in colorbar"
        )
    ticks = spec.get("ticks")
    checks = spec.get("check_ticks", [])
    if not isinstance(ticks, list) or len(ticks) < 2 or not isinstance(checks, list):
        raise ValueError("Supply at least two colorbar ticks [x_pixel,y_pixel,value]")
    all_ticks = ticks + checks
    height, width = image.shape[:2]
    for t in all_ticks:
        if (
            not isinstance(t, list)
            or len(t) != 3
            or not all(type(v) in (int, float) and np.isfinite(v) for v in t)
            or not 0 <= t[0] < width
            or not 0 <= t[1] < height
        ):
            raise ValueError("Use finite colorbar ticks [x_pixel,y_pixel,value] inside the crop")
    extent = np.ptp(np.array(ticks, dtype=float)[:, :2], axis=0)
    along = int(extent.argmax())
    if extent[along] < 10 or np.ptp(np.array(all_ticks)[:, 1 - along]) > 1:
        raise ValueError("Colorbar must be horizontal or vertical with ticks along its centerline")
    cal = {
        "x_scale": spec.get("scale", "linear"),
        "x_ticks": [[t[along], t[2]] for t in ticks],
        "y_ticks": [[0, 0], [1, 1]],
        "max_residual_px": spec.get("max_residual_px", 2),
    }
    if checks:
        cal["x_check_ticks"] = [[t[along], t[2]] for t in checks]
    axis, diag = calibrate_axes(cal)
    radius = spec.get("strip_radius", 1)
    if type(radius) is not int or radius < 0:
        raise ValueError("strip_radius must be a nonnegative integer")
    if along:
        image = image.swapaxes(0, 1)
    mid = round(float(np.median(np.array(ticks)[:, 1 - along])))
    if mid - radius < 0 or mid + radius >= image.shape[0]:
        raise ValueError("Colorbar sampling strip extends outside the image")
    first, last = math.ceil(axis.x_pixel_min), math.floor(axis.x_pixel_max)
    colors = np.median(image[mid - radius : mid + radius + 1, first : last + 1], axis=0)
    if len(np.unique(colors, axis=0)) < 3:
        raise ValueError("Colorbar is flat or discrete. Check the continuous legend and tick positions.")
    values, _ = axis.pixel_to_data(np.arange(first, last + 1), 0.0)
    if not np.isfinite(values).all():
        raise ValueError("Colorbar calibration produced a nonfinite value")
    limit = spec.get("max_distance", 4.0)
    if type(limit) not in (float, int) or not np.isfinite(limit) or limit < 0:
        raise ValueError("max_distance must be finite and nonnegative")
    legend = {
        "orientation": "vertical" if along else "horizontal",
        "calibration": diag["x"],
        "sample_pixels": [first, last],
        "scale": axis.x_scale,
        "ticks": ticks,
        "check_ticks": checks,
        "max_distance": limit,
        "strip_radius": radius,
    }
    return _lab(colors), values, legend


def _match(pixel, colors, values, limit):
    distances = np.linalg.norm(colors - _lab([pixel])[0], axis=1)
    distance = float(distances.min())
    row = {
        "color_value": None,
        "color_match_low": None,
        "color_match_high": None,
        "color_distance": distance,
        "status": "unmatched",
        "at_limit": False,
    }
    if distance > limit:
        return row
    # A repeated color is not a unique position. Never choose the first
    # matching stop of a cyclic palette or the midpoint of a broad swatch.
    match = np.flatnonzero(distances <= distance + 0.25)
    low, high = sorted((float(values[match[0]]), float(values[match[-1]])))
    if len(match) > 1 and np.max(np.diff(match)) > 1:
        return dict(row, status="ambiguous")
    if match[0] == 0 or match[-1] == len(values) - 1:
        # Close but nonidentical endpoint colors can come from the unlabelled
        # tail of a legend. Never clamp an out-of-scale estimate to a tick.
        row["at_limit"] = True
        if distance > 0:
            return dict(row, status="edge")
    row.update(color_match_low=low, color_match_high=high)
    if len(match) > max(3, len(values) * 0.04):
        return dict(row, status="range_only")
    return dict(row, color_value=float(values[int(distances.argmin())]), status="read")


def _sample(image, rect):
    """Use the most frequent 5-bit bin in the interior to avoid text and outlines."""
    x0, y0, x1, y1 = rect
    dx, dy = (x1 - x0) * 0.18, (y1 - y0) * 0.18
    l, t = max(0, int(np.ceil(x0 + dx))), max(0, int(np.ceil(y0 + dy)))
    r, b = min(image.shape[1], int(np.floor(x1 - dx)) + 1), min(image.shape[0], int(np.floor(y1 - dy)) + 1)
    pixels = image[t:b, l:r].reshape(-1, 3)
    if not pixels.size:
        raise ValueError("Empty cell sample. Inspect cell centers and grid_rect")
    bins = pixels.astype(np.int32) // 8
    codes = bins[:, 0] * 1024 + bins[:, 1] * 32 + bins[:, 2]
    top = np.bincount(codes).argmax()
    center = np.median(pixels[codes == top], axis=0)
    area = float(np.mean(np.linalg.norm(pixels - center, axis=1) <= 15))
    return center, area


def read_heatmap(image_path, config, *, output_csv=None, verify_image=None, original_image=None):
    allowed = {
        "image_size",
        "grid_rect",
        "shape",
        "row_centers",
        "column_centers",
        "row_labels",
        "column_labels",
        "column_groups",
        "colorbar",
        "color_quantity",
        "metadata",
        "missing_cells",
        "output_csv",
        "verify_image",
        "expected_count",
    }
    if not isinstance(config, dict) or config.keys() - allowed:
        raise ValueError(f"Unsupported heatmap options. Accepted options: {', '.join(sorted(allowed))}")
    quantity = config.get("color_quantity")
    if not isinstance(quantity, str) or not quantity.strip():
        raise ValueError("State exactly what color represents in color_quantity")
    if not isinstance(config.get("metadata", {}), dict):
        raise ValueError("metadata must be an object")
    json.dumps(config, allow_nan=False)
    paths = [Path(p).resolve() for p in (image_path, output_csv, verify_image, original_image) if p]
    if len(set(paths)) != len(paths):
        raise ValueError("Heatmap input and output paths must be distinct")
    image = load_image_rgb(image_path)
    size = [image.shape[1], image.shape[0]]
    grid = manual_grid(config, size)
    names = labels(config, grid)
    missing = missing_cells(config, grid)
    colors, values, legend = _legend(image, config.get("colorbar"))
    expected = config.get("expected_count", len(grid.rows) * len(grid.columns))
    if type(expected) is not int or expected < 1:
        raise ValueError("expected_count must be a positive integer")
    rows = []
    warnings = []
    if len(legend["ticks"]) == 2 and not legend["check_ticks"]:
        warnings.append("Two colorbar ticks. Verify the scale type and another labeled position.")
    if None in names[0] or None in names[1]:
        warnings.append("Row or column labels missing. Check the one-based grid indices.")
    cache = {}
    for i in range(len(grid.rows)):
        for j in range(len(grid.columns)):
            row = cell_info(grid, i, j, names)
            rgb, area = _sample(image, grid.rect(i, j))
            color = tuple(np.rint(rgb).astype(int))
            if color not in cache:
                cache[color] = _match(color, colors, values, legend["max_distance"])
            row.update(
                **cache[color],
                color_quantity=quantity,
                cell_hex="#%02x%02x%02x" % color,
                dominant_fraction=area,
                **locate_cell(grid, i, j),
            )
            if (i, j) in missing or area < 0.55 or (min(color) >= 250 and "missing_cells" not in config):
                status = "missing" if (i, j) in missing else "mixed" if area < 0.55 else "blank"
                row.update(
                    status=status,
                    color_value=None,
                    at_limit=False,
                    color_match_low=None,
                    color_match_high=None,
                )
            rows.append(row)
    counts = Counter(r["status"] for r in rows)
    if counts["blank"]:
        warnings.append(
            "Check white cells against the original. Supply missing_cells, even [] if none are missing."
        )
    if counts["edge"]:
        warnings.append(
            "Near-endpoint colors may exceed the calibrated tick span. Those values were withheld."
        )
    if any(r["status"] == "read" and r["at_limit"] for r in rows):
        warnings.append("Exact endpoint colors can be saturated. Interpret them as displayed limits only.")
    unresolved = len(rows) - counts["read"] - counts["missing"]
    if unresolved:
        warnings.append(
            f"{unresolved} cells do not map to a single supported color. Check the legend and grid."
        )
    if expected != len(rows):
        warnings.append(f"Expected {expected} cells, found {len(rows)}.")
    if original_image:
        save_image_rgb(image, original_image)
    if verify_image:
        grid_overlay(image, grid, rows, Path(verify_image), legend["ticks"] + legend["check_ticks"])
    csv_out = str(write_records_csv(rows, output_csv).resolve()) if output_csv else None
    return {
        "chart_type": "heatmap",
        "image_path": str(Path(image_path).resolve()),
        "image_size": size,
        "shape": grid.shape,
        "cell_bounds": grid.bounds(),
        "metadata": config.get("metadata", {}),
        "colorbar": legend,
        "success": not unresolved and counts["read"] > 0 and expected == len(rows),
        "read_count": counts["read"],
        "record_count": len(rows),
        "status_counts": dict(counts),
        "records": rows,
        "warnings": warnings,
        "review_required": True,
        "output_csv": csv_out,
        "verify_image": str(Path(verify_image).resolve()) if verify_image else None,
    }
