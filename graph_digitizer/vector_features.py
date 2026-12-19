"""Explicitly selected PDF features sharing the same rendered crop and calibration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf

from .core import AxisCalibration, calibrate_axes, validate_calibration_options, write_records_csv
from .extractors import render_verification_overlay
from .vector_geometry import Panel, within
from .vector_markers import scatter_records
from .vector_boxes import box_records
from .vector_traces import trace_records

OPTIONS = {
    "box": {"orientation", "category_labels"},
    "curve": {"series_list", "x_values", "min_span_pt"},
    "ribbon": {"series_list", "x_values", "min_span_pt"},
    "scatter": {"min_marker_pt", "max_marker_pt", "error_axes", "series_list"},
}


def _text_frames(page: pymupdf.Page, panel: Panel, drawings, bounds):
    """Suggest legend exclusions only for small boxed text inside the axes."""
    words = page.get_text("words", clip=panel.clip)
    x0, y0, x1, y1 = bounds
    for d in drawings:
        rect = d["rect"]
        if (
            not d.get("fill")
            or min(d["fill"]) < 0.90
            or rect.width < 18
            or rect.height < 9
            or rect.width > 0.60 * (x1 - x0)
            or rect.height > 0.50 * (y1 - y0)
        ):
            continue
        if not within((rect.x0, rect.y0), bounds) or not within((rect.x1, rect.y1), bounds):
            continue
        if any(within(((w[0] + w[2]) / 2, (w[1] + w[3]) / 2), rect) and w[4].strip() for w in words):
            yield tuple(rect)


def _point_pixels(row, pixels):
    point = dict(row)
    xp, yp = pixels.data_to_pixel(row["x"], row["y"])
    point.update(x_pixel=float(xp), y_pixel=float(yp))
    for key, low, high, i in (("x", "left", "right", 0), ("y", "top", "bottom", 1)):
        for end in ("low", "high"):
            value = row.get(f"{key}_{end}")
            if value is None:
                continue
            xy = (value, row["y"]) if i == 0 else (row["x"], value)
            v = float(pixels.data_to_pixel(*xy)[i])
            side = low if v < (xp if i == 0 else yp) else high
            point[f"err_{side}_pixel"] = v
    return point


def _manual_axis(config, panel: Panel):
    if list(config.get("image_size") or ()) != panel.size:
        raise ValueError(f"image_size must match the PDF crop {panel.size}. Recheck rect and DPI.")
    validate_calibration_options(config["calibration"])
    axis, diag = calibrate_axes(config["calibration"])
    warnings = []
    for a, size in zip("xy", panel.size):
        if any(not 0 <= v["pixel"] <= size for v in diag[a]["ticks"]):
            raise ValueError(f"{a} reference tick outside the crop. Verify rect and DPI.")
        if diag[a]["tick_count"] == 2 and diag[a]["check_count"] == 0:
            warnings.append(f"Only two {a} ticks. Verify the scale and a third tick if visible.")
    diag["warnings"] = warnings
    return panel.convert_axis(axis, to_pixels=False), diag


def read_features(
    page: pymupdf.Page,
    panel: Panel,
    drawings: list[dict[str, Any]],
    kind: str,
    config: dict,
    output_csv: str | Path | None,
    verify_image: str | Path | None,
    original_image: str | Path | None,
    axis: AxisCalibration | None = None,
    diagnostics: dict | None = None,
    category_ticks: dict | None = None,
) -> dict[str, Any]:
    unknown = (
        config.keys()
        - OPTIONS[kind]
        - {
            "calibration",
            "image_size",
            "expected_count",
            "exclude_boxes",
            "roi",
            "metadata",
            "exclude_legends",
        }
    )
    if unknown:
        raise ValueError(f"Unknown PDF {kind} options: {', '.join(sorted(unknown))}")
    if "image_size" in config and list(config["image_size"]) != panel.size:
        raise ValueError(f"image_size does not match rendered crop {panel.size}")
    expected = config.get("expected_count")
    if expected is not None and (type(expected) is not int or expected < 1):
        raise ValueError("expected_count must be a positive integer")
    if type(config.get("exclude_legends", True)) is not bool:
        raise ValueError("exclude_legends must be a JSON boolean")
    manual = axis is None
    if manual:
        axis, diagnostics = _manual_axis(config, panel)
    assert axis is not None and diagnostics is not None
    warnings = diagnostics["warnings"]
    px_axis = panel.convert_axis(axis, to_pixels=True)
    bounds = tuple(panel.clip) if manual else tuple(axis.plot_box())
    if "roi" in config:
        bounds = panel.page_box(config["roi"])
    masks = [panel.page_box(r) for r in config.get("exclude_boxes", [])]
    if config.get("exclude_legends", True):
        frames = list(_text_frames(page, panel, drawings, bounds))
        if frames:
            masks.extend(frames)
            warnings.append(f"Excluded {len(frames)} possible boxed legend(s). Check orange rectangles.")
    mask_px = [[*panel.to_pixels(x0, y0), *panel.to_pixels(x1, y1)] for x0, y0, x1, y1 in masks]
    overlay = {}
    numeric = {a: bool(diagnostics[a]["tick_count" if manual else "ticks_used"]) for a in "xy"}
    reason = None
    coverage = {}
    if kind == "box":
        vertical = config.get("orientation", "vertical") == "vertical"
        value_key, category_key = ("y", "x") if vertical else ("x", "y")
        if not numeric[value_key]:
            reason = f"Missing numeric {value_key.upper()} axis for box values."
            records, complete = [], False
        else:
            labels = (category_ticks or {}).get(category_key, [])
            records, complete = box_records(drawings, axis, bounds, masks, config, warnings, labels)
            overlay["boxes"] = []
            for r in records:
                origin = panel.pixels.x0 if vertical else panel.pixels.y0
                overlay["boxes"].append(
                    dict(
                        r,
                        center_pixel=r["center_pt"] * panel.scale - origin,
                        width_pixel=r["width_pt"] * panel.scale,
                    )
                )
    elif not all(numeric.values()):
        reason = f"PDF {kind} needs two numeric axes. Use calibration and image_size for shared axes."
        records, complete = [], False
    elif kind in ("curve", "ribbon"):
        records, complete, coverage = trace_records(
            drawings, axis, bounds, masks, config, warnings, ribbon=kind == "ribbon"
        )
        overlay["ribbons" if kind == "ribbon" else "curves"] = records
    else:
        records, complete = scatter_records(drawings, axis, bounds, masks, config, warnings)
        overlay["scatters"] = [_point_pixels(row, px_axis) for row in records]
        extrapolated = sum(not within((r["x_pt"], r["y_pt"]), axis.plot_box(), 0.01) for r in records)
        if extrapolated:
            warnings.append(f"{extrapolated} marker(s) outside the reference tick span. Check extrapolation.")
    if not records:
        reason = (
            reason
            or f"No supported {kind} geometry found. Inspect the crop and try calibrated image extraction."
        )
    if expected is not None and len(records) != expected:
        complete = False
        warnings.append(f"Expected {expected} rows, recovered {len(records)}.")
    result = {
        "success": bool(records) and complete,
        "is_vector": True,
        "chart_type": kind,
        "pdf_path": str(Path(page.parent.name).resolve()),
        "page": page.number + 1,
        "dpi": panel.dpi,
        "rect_pts": list(panel.clip),
        "render_origin": [panel.pixels.x0,panel.pixels.y0],
        "image_size": panel.size,
        "calibration_pts": axis.to_dict(),
        "calibration": px_axis.to_dict(),
        "axis_diagnostics": diagnostics,
        "calibration_source": "manual" if manual else "embedded",
        "numeric_axes": numeric,
        "x_scale": axis.x_scale,
        "y_scale": axis.y_scale,
        "x_fit_r2": diagnostics["x"].get("r2"),
        "y_fit_r2": diagnostics["y"].get("r2"),
        "warnings": warnings,
        "exclude_boxes": mask_px,
        "review_required": True,
        "record_count": len(records),
        "records": records,
        "metadata": config.get("metadata", {}),
        "output_csv": None,
        "verify_image": None,
    }
    if coverage:
        result["x_coverage"] = coverage
    if reason:
        result["reason"] = reason
    if verify_image or original_image:
        image = panel.image(page, original_image)
        if verify_image:
            path = render_verification_overlay(
                image, px_axis, verify_image, exclude_boxes=mask_px, numeric_axes=numeric, **overlay
            )
            result["verify_image"] = str(path.resolve())
    if output_csv and records:
        export_rows = [{k: v for k, v in row.items() if k != "color_rgb"} for row in records]
        result["output_csv"] = str(write_records_csv(export_rows, output_csv).resolve())
    return result
