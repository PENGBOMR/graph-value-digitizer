"""One raster extraction path shared by the CLI, batch runner, and MCP."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any

from . import __version__
from .core import (
    AxisCalibration,
    calibrate_axes,
    load_image_rgb,
    save_image_rgb,
    validate_calibration_options,
    write_records_csv,
)
from .extractors import (
    digitize_pixel_points,
    extract_bar_chart,
    extract_curve_band,
    extract_multi_curves,
    extract_scatter_points,
    render_verification_overlay,
)
from .intervals import digitize_intervals
from .heatmap import read_heatmap
from .sampling import at_positions, report_missing

_AUTO = {
    "curve": extract_multi_curves,
    "ribbon": extract_curve_band,
    "scatter": extract_scatter_points,
    "bar": extract_bar_chart,
}
CHART_TYPES = (*_AUTO, "points", "interval", "heatmap")
_COMMON = {"source_check", "calibration", "exclude_boxes", "metadata", "expected_count", "output_csv", "verify_image"}
_TRACK = {"samples", "track_continuity", "x_values", "frame_inset"}
_ERROR = {"error_bar_color", "error_bar_tolerance", "detect_error_bars"}
_OPTIONS = {
    "curve": _TRACK,
    "ribbon": _TRACK | {"min_band_height"},
    "scatter": _ERROR | {"min_area", "max_area"},
    "bar": _ERROR
    | {
        "orientation",
        "baseline_data",
        "bar_mode",
        "require_baseline_anchor",
        "min_bar_width",
        "min_bar_height",
        "category_labels",
    },
}
_SERIES_OPTIONS = {
    "curve": {"max_gap"},
    "ribbon": {"max_gap", "line_color", "line_tolerance", "max_internal_gap"},
    "scatter": set(),
    "bar": {"bar_mode", "mode", "outline_color", "outline_tolerance", "require_baseline_anchor", "edge_mode"},
}
_CSV_SKIP = {"bar_box", "err_top_pixel", "err_bottom_pixel", "err_left_pixel", "err_right_pixel"}


def _validate_options(cfg: dict, kind: str) -> list[str]:
    if kind not in CHART_TYPES:
        raise ValueError(f"Unknown chart type {kind!r}. Choose from {CHART_TYPES}")
    if not isinstance(cfg, dict) or "calibration" not in cfg:
        raise ValueError("Job requires a calibration object")
    if not isinstance(cfg.get("metadata", {}), dict):
        raise ValueError("metadata must be an object")
    validate_calibration_options(cfg["calibration"])
    if kind in _AUTO:
        allowed = _OPTIONS[kind] | {"roi", "series_list", "color_space"}
        inputs = "series_list"
    elif kind == "points":
        allowed, inputs = {"pixel_points"}, "pixel_points"
    else:
        allowed, inputs = {"orientation", "pixel_intervals", "interval_style", "roi"}, "pixel_intervals"
        if ("interval_style" in cfg) == ("pixel_intervals" in cfg):
            raise ValueError("Choose exactly one of interval_style and pixel_intervals")
        if "pixel_intervals" in cfg and "roi" in cfg:
            raise ValueError("roi is only used for automatic interval detection")
    unknown = cfg.keys() - _COMMON - allowed
    if unknown:
        raise ValueError(f"Unknown {kind} options: {', '.join(sorted(unknown))}")
    rows = cfg.get(inputs)
    if kind == "interval" and "interval_style" in cfg:
        if not isinstance(cfg["interval_style"], dict):
            raise ValueError("interval_style must be an object")
    elif not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{inputs} must be a non-empty array of objects")
    for key in ("track_continuity", "require_baseline_anchor", "detect_error_bars"):
        if key in cfg and type(cfg[key]) is not bool:
            raise ValueError(f"{key} must be a JSON boolean")
    for key in (
        "min_area",
        "max_area",
        "min_bar_width",
        "min_bar_height",
        "min_band_height",
        "expected_count",
    ):
        if key in cfg and (type(cfg[key]) is not int or cfg[key] < 1):
            raise ValueError(f"{key} must be a positive integer")
    if "x_values" in cfg and (cfg.get("samples") is not None or cfg["x_values"] is None):
        raise ValueError("Use x_values alone, without a samples count")
    if cfg.get("samples") is not None and (type(cfg["samples"]) is not int or cfg["samples"] < 2):
        raise ValueError("samples must be null or an integer >= 2")
    if cfg.get("min_area", 6) > cfg.get("max_area", 2500):
        raise ValueError("min_area exceeds max_area")
    names = []
    if kind in _AUTO:
        prefix = "ribbon" if kind == "ribbon" else "series"
        for i, spec in enumerate(rows, 1):
            unknown = spec.keys() - {"name", "color", "tolerance"} - _SERIES_OPTIONS[kind]
            if unknown:
                raise ValueError(f"Unknown {kind} series options: {', '.join(sorted(unknown))}")
            name = str(spec.get("name", f"{prefix}_{i}"))
            if not name.strip() or name in names:
                raise ValueError("Series names must be nonempty and distinct")
            if kind in {"scatter", "ribbon"} and spec.get("color") is None:
                raise ValueError(f"Missing color for {name}")
            if "require_baseline_anchor" in spec and type(spec["require_baseline_anchor"]) is not bool:
                raise ValueError("require_baseline_anchor must be a JSON boolean")
            names.append(name)
    return names


def _check_manual(rows, width, height, boxes, kind, horizontal, axis) -> list[str]:
    outside = 0
    left, top, right, bottom = axis.plot_box()
    for i, row in enumerate(rows, 1):
        xp, yp = float(row["x_pixel"]), float(row["y_pixel"])
        xs, ys = [xp], [yp]
        if kind == "interval":
            endpoints = [float(row[k]) for k in ("start_pixel", "end_pixel") if row.get(k) is not None]
            (xs if horizontal else ys).extend(endpoints)
        else:
            for x0, y0, x1, y1 in boxes or []:
                if min(x0, x1) <= round(xp) <= max(x0, x1) and min(y0, y1) <= round(yp) <= max(y0, y1):
                    raise ValueError(f"Point {i} falls inside an exclude_box")
        if not all(0 <= x < width for x in xs) or not all(0 <= y < height for y in ys):
            raise ValueError(f"Row {i} outside the {width} x {height} image")
        if min(xs) < left or max(xs) > right or min(ys) < top or max(ys) > bottom:
            outside += 1
    return [f"{outside} row(s) extrapolate beyond the fitted ticks."] if outside else []


def _pixel_sensitivity(axis: AxisCalibration, row: dict, kind: str) -> dict:
    """Numerical effect of shifting each read position by one pixel, NOT study uncertainty."""
    bounds = {}
    coordinates = (
        {"x": "x", "y": "y"}
        if kind == "points"
        else dict.fromkeys(("estimate", "low", "high"), "x" if row["orientation"] == "horizontal" else "y")
    )
    for key, a in coordinates.items():
        value = row[key]
        if value is None:
            continue
        if a == "x":
            p, _ = axis.data_to_pixel(value, axis.y_data_min)
            ends = [float(axis.pixel_to_data(p + dp, axis.y_pixel_top)[0]) for dp in (-1, 1)]
        else:
            _, p = axis.data_to_pixel(axis.x_data_min, value)
            ends = [float(axis.pixel_to_data(axis.x_pixel_min, p + dp)[1]) for dp in (-1, 1)]
        bounds[key] = sorted(ends)
    return bounds


def run_chart(
    image_path: str | Path,
    chart_type: str,
    config: dict[str, Any],
    *,
    output_csv: str | Path | None = None,
    verify_image: str | Path | None = None,
    original_image: str | Path | None = None,
) -> dict[str, Any]:
    """Extract a single panel. Only explicitly supplied output arguments cause writes."""
    kind = chart_type.strip().lower()
    source = Path(image_path).resolve()
    paths = [source] + [Path(p).resolve() for p in (output_csv, verify_image, original_image) if p]
    if len(paths) != len(set(paths)):
        raise ValueError("Input image, CSV and verification image must be distinct paths")
    if kind == "heatmap":
        result = read_heatmap(
            source, config, output_csv=output_csv, verify_image=verify_image, original_image=original_image
        )
        return {"version": __version__, **result}
    names = _validate_options(config, kind)
    axis, diagnostics = calibrate_axes(config["calibration"])
    img = load_image_rgb(source)
    if "source_check" in config:
        from .picker import check_source

        check_source(img, kind, config["source_check"])
    h, w = img.shape[:2]
    if original_image:
        save_image_rgb(img, original_image)
    boxes = config.get("exclude_boxes")
    warnings = []
    for a, info in diagnostics.items():
        if info["tick_count"] == 2 and not info["check_count"]:
            warnings.append(f"{a}: only two reference ticks. Verify scale and a third tick if available.")
        if any(not 0 <= t["pixel"] <= (w if a == "x" else h) for t in info["ticks"]):
            warnings.append(f"{a}: reference pixels outside the image. Check crop and DPI.")
    coverage = {}
    if kind in _AUTO:
        options = {k: v for k, v in config.items() if k not in _COMMON}
        requested = options.pop("x_values", None)
        if requested is not None:
            options["samples"] = None
            options.setdefault("frame_inset", 0)
        records = _AUTO[kind](img, axis, exclude_boxes=boxes, **options)
        if requested is not None:
            records, coverage = at_positions(records, requested, axis, names)
        overlay_key = {"curve": "curves", "ribbon": "ribbons", "bar": "bars", "scatter": "scatters"}[kind]
        counts = Counter(r["series"] for r in records)
        missing = [name for name in names if not counts[name]]
        if missing:
            warnings.append(f"No records for series: {', '.join(missing)}")
        if kind == "bar" and config.get("category_labels"):
            mismatched = {n for n in names if counts[n] != len(config["category_labels"])}
            if mismatched:
                warnings.append("Bar count differs from category labels. Uncertain labels were withheld.")
                for r in records:
                    if r["series"] in mismatched:
                        r["category"] = None
                missing.extend(sorted(mismatched))
        if kind == "ribbon":
            inferred = sum(r["mid_source"] != "line" for r in records)
            if inferred:
                warnings.append(
                    f"{inferred} y_mid values use a geometric midpoint in whole or part. "
                    "Check mid_source. Do not treat these values as reported means."
                )
        if config.get("roi"):
            l, t, r, b = config["roi"]
            x0, y0, x1, y1 = axis.plot_box()
            if min(l, r) < x0 or min(t, b) < y0 or max(l, r) > x1 or max(t, b) > y1:
                warnings.append("ROI extends beyond the fitted tick span. Check extrapolated values.")
    elif kind == "interval" and "interval_style" in config:
        from .intervals import detect_intervals

        records, notices = detect_intervals(
            img,
            axis,
            interval_style=config["interval_style"],
            orientation=config.get("orientation", "horizontal"),
            exclude_boxes=boxes,
            roi=config.get("roi"),
        )
        warnings.extend(notices)
        warnings.extend(
            _check_manual(
                records, w, h, boxes, kind, config.get("orientation", "horizontal") == "horizontal", axis
            )
        )
        missing = notices
        overlay_key = "intervals"
    else:
        orientation = config.get("orientation", "horizontal")
        rows = config["pixel_points" if kind == "points" else "pixel_intervals"]
        warnings.extend(_check_manual(rows, w, h, boxes, kind, orientation == "horizontal", axis))
        if kind == "points":
            records = digitize_pixel_points(rows, axis)
            overlay_key = "pixel_points"
        else:
            records = digitize_intervals(rows, axis, orientation=orientation, exclude_boxes=boxes)
            overlay_key = "intervals"
            if any(r["low"] is None or r["high"] is None for r in records):
                warnings.append("Some intervals have only one observed endpoint. Missing endpoints are null.")
        missing = []
    x_complete = report_missing(coverage, warnings)
    expected = config.get("expected_count")
    if expected is not None and expected != len(records):
        warnings.append(f"Expected {expected} records, found {len(records)}.")
    if not records:
        warnings.append("No records extracted. Check the crop, colors and masks.")
    result = {
        "version": __version__,
        "image_path": str(source),
        "image_size": [w, h],
        "chart_type": kind,
        "calibration": axis.to_dict(),
        "axis_diagnostics": diagnostics,
        "metadata": config.get("metadata", {}),
        "warnings": warnings,
        "success": bool(records) and not missing and x_complete and expected in (None, len(records)),
        "review_required": True,
        "record_count": len(records),
        "records": records,
        "output_csv": None,
        "verify_image": None,
    }
    if "source_check" in config:
        result["source_check"] = config["source_check"]
    if coverage:
        result["x_coverage"] = coverage
    if kind in {"interval", "points"}:
        result["one_pixel_ranges"] = [_pixel_sensitivity(axis, row, kind) for row in records]
    # Refuse non-portable NaN/Infinity before writing any rows.
    json.dumps(result, allow_nan=False)
    if verify_image:
        overlay = render_verification_overlay(
            img, axis, verify_image, exclude_boxes=boxes, **{overlay_key: records}
        )
        result["verify_image"] = str(overlay.resolve())
    if output_csv:
        # Keep the existing default CSV columns for raster ribbons.
        skip = _CSV_SKIP if coverage else _CSV_SKIP | {"mid_source"}
        export = [{k: v for k, v in r.items() if k not in skip} for r in records]
        result["output_csv"] = str(write_records_csv(export, output_csv).resolve())
    return result
