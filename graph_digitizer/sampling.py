"""Read curves at requested data coordinates, without bridging unsupported positions."""

from __future__ import annotations

from collections import defaultdict
from math import isfinite
from typing import Any, Sequence

import numpy as np

from .core import AxisCalibration


def requested_pixels(values: Sequence[float], axis: AxisCalibration) -> tuple[np.ndarray, np.ndarray]:
    if (
        not isinstance(values, (tuple, list))
        or not values
        or not all(type(v) in (float, int) and isfinite(v) for v in values)
    ):
        raise ValueError("x_values must be a nonempty array of finite numbers")
    if len(set(values)) != len(values):
        raise ValueError("Each requested X must be distinct")
    x = np.asarray(values, dtype=float)
    if axis.x_scale == "log" and np.any(x <= 0):
        raise ValueError("x_values on a log scale must be positive")
    px, _ = axis.data_to_pixel(x, axis.y_data_min)
    if not np.isfinite(px).all() or len(np.unique(px)) != len(x):
        raise ValueError("Requested X positions cannot be distinguished at this precision")
    return x, np.asarray(px)


def at_positions(
    rows: list[dict[str, Any]],
    values: Sequence[float],
    axis: AxisCalibration,
    names: Sequence[str],
    *,
    vector: bool = False,
) -> tuple[list[dict], dict]:
    """Interpolate in plot coordinates only within one continuous trace.

    For a log axis the straight segment on the page is linear in log(value).
    Never use a second curve or the opposite edge of a gap for interpolation.
    """
    x, requested = requested_pixels(values, axis)
    eps = 0.0001 if vector else 1.0e-8
    segments = defaultdict(list)
    for r in rows:
        segments[(r["series"], r.get("segment_id", 1))].append(r)
    by_query = defaultdict(list)
    for (name, segment), points in segments.items():
        keys = ("y",) if "y" in points[0] else ("y_low", "y_mid", "y_high")
        px, _ = axis.data_to_pixel(np.array([r["x"] for r in points]), axis.y_data_min)
        if len(px) > 1 and px[-1] < px[0]:
            px = px[::-1]
            points = points[::-1]
        if np.any(np.diff(px) <= 0):
            raise ValueError(
                "Trace has multiple Y values at one X or doubles back. Split the branches first."
            )
        inside = np.flatnonzero((requested >= px[0] - eps) & (requested <= px[-1] + eps))
        for i in inside:
            xp = requested[i]
            right = min(len(points) - 1, int(px.searchsorted(xp)))
            left = max(0, right - 1)
            if abs(px[right] - xp) <= eps:
                left = right
            elif abs(px[left] - xp) <= eps:
                right = left
            a, b = points[left], points[right]
            ratio = 0.0 if left == right else (xp - px[left]) / (px[right] - px[left])
            row = {"series": name, "x": float(x[i])}
            for key in keys:
                if a.get(key) is None or b.get(key) is None:
                    row[key] = None
                elif left == right:
                    row[key] = a[key]
                elif axis.y_scale == "log":
                    row[key] = float(np.exp((1 - ratio) * np.log(a[key]) + ratio * np.log(b[key])))
                else:
                    row[key] = float((1 - ratio) * a[key] + ratio * b[key])
            if "mid_source" in a:
                row["mid_source"] = a["mid_source"] if a["mid_source"] == b["mid_source"] else "mixed"
            if "segment_id" in a:
                row["segment_id"] = segment
            row["sample_method"] = (
                "interpolated"
                if left != right
                else a.get("sample_method", "path_position" if vector else "pixel_column")
            )
            by_query[(name, int(i))].append(row)
    result = []
    coverage = {}
    for name in names:
        missing = []
        ambiguous = []
        for i in np.argsort(requested):
            candidates = by_query[name, int(i)]
            if len(candidates) == 1:
                result.append(candidates[0])
            else:
                (ambiguous if candidates else missing).append(float(x[i]))
        coverage[name] = {
            "requested": len(x),
            "returned": len(x) - len(missing) - len(ambiguous),
            "missing_x": missing,
            "ambiguous_x": ambiguous,
        }
    return result, coverage


def report_missing(coverage: dict, warnings: list[str]) -> bool:
    complete = True
    for name, info in coverage.items():
        missing = len(info["missing_x"])
        ambiguous = len(info["ambiguous_x"])
        if missing or ambiguous:
            warnings.append(
                f"{name}: {missing} unsupported and {ambiguous} ambiguous X positions. "
                "Check x_coverage. No values were inferred there."
            )
            complete = False
    return complete
