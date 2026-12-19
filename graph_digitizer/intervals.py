"""Calibrate point estimates and their observed, possibly asymmetric intervals."""

from __future__ import annotations

import math
from numbers import Real
from typing import Any, Sequence

import cv2
import numpy as np
from PIL import ImageDraw

from .core import AxisCalibration, _normalise_roi, color_distance_map


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _boxes(exclude_boxes: Sequence[Sequence[float]] | None) -> list[tuple[int, int, int, int]]:
    boxes = []
    for box in exclude_boxes or ():
        if not isinstance(box, Sequence) or len(box) != 4:
            raise ValueError("Each exclude_box must be [left, top, right, bottom]")
        x0, y0, x1, y1 = [round(_number(v, "exclude_box coordinate")) for v in box]
        boxes.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    return boxes


def digitize_intervals(
    pixel_intervals: Sequence[dict[str, Any]],
    axis: AxisCalibration,
    *,
    orientation: str = "horizontal",
    exclude_boxes: Sequence[Sequence[float]] | None = None,
) -> list[dict[str, Any]]:
    """Convert observed intervals without assuming symmetry or statistical meaning.

    Each row supplies a label, a marker at (x_pixel, y_pixel), and one or both
    of start_pixel and end_pixel. Endpoints are absolute positions along X
    (horizontal) or Y (vertical), in either order. Missing limits stay None.
    """
    if orientation not in ("horizontal", "vertical"):
        raise ValueError("orientation must be 'horizontal' or 'vertical'")
    horizontal = orientation == "horizontal"
    boxes = _boxes(exclude_boxes)
    records = []
    for i, row in enumerate(pixel_intervals):
        key = f"pixel_intervals[{i}]"
        if not isinstance(row, dict) or not isinstance(row.get("label"), str) or not row["label"].strip():
            raise ValueError(f"{key} requires a non-empty label")
        if row.get("group") is not None and not isinstance(row["group"], str):
            raise ValueError(f"{key}.group must be a string or null")
        if row.get("orientation", orientation) != orientation:
            raise ValueError(f"{key} orientation conflicts with the chart orientation")

        def pixel(name: str) -> float:
            value = _number(row.get(name), f"{key}.{name}")
            if value < 0:
                raise ValueError(f"{key}.{name} cannot be negative")
            return value

        xp, yp = pixel("x_pixel"), pixel("y_pixel")
        start = pixel("start_pixel") if row.get("start_pixel") is not None else None
        end = pixel("end_pixel") if row.get("end_pixel") is not None else None
        endpoints = [p for p in (start, end) if p is not None]
        if not endpoints:
            raise ValueError(f"{key} needs at least one visible endpoint")

        # Test the entire observed segment against masks in image coordinates.
        xs = [xp, *endpoints] if horizontal else [xp]
        ys = [yp] if horizontal else [yp, *endpoints]
        x0, x1 = round(min(xs)), round(max(xs))
        y0, y1 = round(min(ys)), round(max(ys))
        for left, top, right, bottom in boxes:
            if top <= y1 and y0 <= bottom and left <= x1 and x0 <= right:
                raise ValueError(f"{key} intersects an exclude_box. Omit obscured measurements.")

        x, y = axis.pixel_to_data(xp, yp)
        x, y = _number(x, f"{key}.x"), _number(y, f"{key}.y")
        estimate = x if horizontal else y
        limits = []
        for p in endpoints:
            v = axis.pixel_to_data(p, yp)[0] if horizontal else axis.pixel_to_data(xp, p)[1]
            limits.append(_number(v, f"{key} endpoint"))
        if len(limits) == 2:
            low, high = sorted(limits)
            if low == high or not low <= estimate <= high:
                raise ValueError(f"{key} endpoints must be distinct and bracket the estimate")
        elif limits[0] < estimate:
            low, high = limits[0], None
        elif limits[0] > estimate:
            low, high = None, limits[0]
        else:
            raise ValueError(f"{key} cannot identify the side of a single endpoint at the estimate")

        records.append({
            "label": row["label"],
            "group": row.get("group"),
            "orientation": orientation,
            "estimate": estimate,
            "low": low,
            "high": high,
            "x": x,
            "y": y,
            "x_pixel": xp,
            "y_pixel": yp,
            "start_pixel": start,
            "end_pixel": end,
        })
    return records


def _measure_interval(component: np.ndarray) -> tuple[float, float, float, float] | None:
    """Measure one connected horizontal glyph in bounding-box coordinates."""
    height, width = component.shape
    # The shaft must be uninterrupted. Never close gaps between separate objects.
    shaft = np.flatnonzero(component.all(axis=1))
    if len(shaft) == 0 or shaft[-1] - shaft[0] + 1 != len(shaft):
        return None
    mid_y = (int(shaft[0]) + int(shaft[-1])) / 2
    top = component.argmax(axis=0)
    bottom = height - 1 - component[::-1].argmax(axis=0)
    thickness = bottom - top + 1
    # Hollow markers, off-centre caps, intersections and one-sided protrusions.
    if np.any(component.sum(axis=0) != thickness) or np.any(abs(top + bottom - 2 * mid_y) > 2):
        return None
    raised = np.flatnonzero(thickness > len(shaft))
    if raised.size == 0:
        return None
    blocks = np.split(raised, np.flatnonzero(np.diff(raised) > 1) + 1)
    if len(blocks) != 3 or raised[0] != 0 or raised[-1] != width - 1:
        return None
    first, marker, last = blocks
    if marker[0] - first[-1] < 3 or last[0] - marker[-1] < 3:
        return None
    # Both caps must be narrow, rectangular, and of comparable length.
    for cap in (first, last):
        lengths = thickness[cap]
        if np.ptp(lengths) > 1 or lengths.min() < max(len(shaft) + 4, 2 * len(cap) + 1):
            return None
    if abs(len(first) - len(last)) > 1 or abs(thickness[0] - thickness[-1]) > 1:
        return None
    # Reject a third cap, a filled diamond, a second line and irregular blobs.
    profile = thickness[marker]
    side = int(profile.max())
    if min(len(marker), side) < max(5, len(shaft) + 3, 2 * max(len(first), len(last))):
        return None
    if abs(side - len(marker)) > max(1, 0.2 * side) or profile.mean() < 0.68 * side:
        return None
    if np.any(abs(profile - profile[::-1]) > 2) or profile[len(marker) // 2] < side - 1:
        return None
    return float(marker.mean()), mid_y, float(first.mean()), float(last.mean())


def detect_intervals(
    image_rgb: np.ndarray,
    axis: AxisCalibration,
    *,
    interval_style: dict[str, Any],
    orientation: str = "horizontal",
    exclude_boxes: Sequence[Sequence[float]] | None = None,
    roi: Sequence[float] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Read separated, single-colour capped intervals with filled square or round markers.

    Tolerance is Euclidean RGB distance. Labels are in image order, not data
    order. Withhold all supplied labels if the detected rows are ambiguous.
    """
    if orientation not in ("horizontal", "vertical"):
        raise ValueError("orientation must be 'horizontal' or 'vertical'")
    if not isinstance(interval_style, dict) or "color" not in interval_style:
        raise ValueError("interval_style requires an RGB color")
    unknown = interval_style.keys() - {"color", "tolerance", "labels"}
    if unknown:
        raise ValueError(f"Unknown interval_style options: {', '.join(sorted(unknown))}")
    tolerance = _number(interval_style.get("tolerance", 30), "interval_style.tolerance")
    if tolerance < 0:
        raise ValueError("interval_style.tolerance cannot be negative")
    labels = interval_style.get("labels")
    if labels is not None and (not isinstance(labels, list) or not labels
                               or not all(isinstance(s, str) and s.strip() for s in labels)):
        raise ValueError("interval_style.labels must be a non-empty array of text labels")

    horizontal = orientation == "horizontal"
    h, w = image_rgb.shape[:2]
    left, top, right, bottom = _normalise_roi(roi, w, h)
    crop = image_rgb[top:bottom + 1, left:right + 1]
    mask = color_distance_map(crop, interval_style["color"], "rgb") <= tolerance
    ignored = np.zeros_like(mask)
    for x0, y0, x1, y1 in _boxes(exclude_boxes):
        if x0 <= right and y0 <= bottom and x1 >= left and y1 >= top:
            ignored[max(0, y0 - top):y1 - top + 1, max(0, x0 - left):x1 - left + 1] = True
    if not horizontal:
        mask, ignored = mask.T, ignored.T
    along, across = (left, top) if horizontal else (top, left)
    _, ids, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    candidates = []
    for i, (x, y, width, height, _) in enumerate(stats[1:], 1):
        if width < 11:  # two caps, two clear pixels on each arm, and a 5 px marker
            continue
        bounds = np.s_[y:y + height, x:x + width]
        component = ids[bounds] == i
        if ignored[bounds][component].all():
            continue
        clipped = x == 0 or y == 0 or x + width == mask.shape[1] or y + height == mask.shape[0]
        if clipped or np.any(ignored[bounds] & component):
            measurement = None
        else:
            measurement = _measure_interval(component)
        candidates.append((int(y), int(y + height), int(x), measurement))

    # Separated rows only. Even an incomplete second glyph on the same row
    # makes the association uncertain. Do not assign labels by shifting rows.
    rows = []
    warnings = []
    end_of_previous = 0
    candidates.sort(key=lambda c: c[0])
    for i, (y, end, x, measured) in enumerate(candidates):
        overlaps = y < end_of_previous or (i + 1 < len(candidates) and candidates[i + 1][0] < end)
        end_of_previous = max(end, end_of_previous)
        if overlaps or measured is None:
            continue
        center, level, start, stop = measured
        pos, level = along + x + center, across + y + level
        xp, yp = (pos, level) if horizontal else (level, pos)
        rows.append({
            "label": f"{'y' if horizontal else 'x'}={level:g}px",
            "x_pixel": xp, "y_pixel": yp,
            "start_pixel": along + x + start, "end_pixel": along + x + stop,
        })
    if len(candidates) > len(rows):
        warnings.append(f"Skipped {len(candidates) - len(rows)} ambiguous or incomplete interval component(s). "
                        "Inspect the overlay and use pixel_intervals for manual measurements.")
    elif not rows:
        warnings.append("No complete capped intervals found. Check color and ROI or use pixel_intervals.")
    if labels is not None:
        if len(rows) != len(labels) or warnings:
            warnings.append(f"Cannot safely assign {len(labels)} labels to {len(rows)} detected intervals. "
                            "No rows returned. Use pixel_intervals to identify each row.")
            return [], warnings
        for row, label in zip(rows, labels):
            row["label"] = label
    return digitize_intervals(rows, axis, orientation=orientation, exclude_boxes=exclude_boxes), warnings


def draw_intervals(draw: ImageDraw.ImageDraw, records: Sequence[dict[str, Any]]) -> None:
    """Overlay only the observed arms and caps, with a ring around each estimate."""
    for row in records:
        x, y = round(row["x_pixel"]), round(row["y_pixel"])
        for endpoint in (row["start_pixel"], row["end_pixel"]):
            if endpoint is None:
                continue
            p = round(endpoint)
            if row["orientation"] == "horizontal":
                tip, cap = (p, y), [(p, y - 5), (p, y + 5)]
            else:
                tip, cap = (x, p), [(x - 5, p), (x + 5, p)]
            draw.line([(x, y), tip], fill=(0, 190, 235), width=2)
            draw.line(cap, fill=(255, 40, 0), width=2)
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), outline=(255, 0, 180), width=2)
        draw.point((x, y), fill=(255, 0, 180))
