"""Rectangular vector boxes, medians and observed whisker endpoints."""

from __future__ import annotations

from typing import Any

from PIL import ImageDraw

from .core import AxisCalibration
from .vector_geometry import Rect, ink, intersects, rect_of, subpaths, within
from .vector_markers import Lines


def _rectangles(drawings, bounds: Rect, masks: list[Rect]):
    """Collect both fill and outline paths once. Reject notches and page borders."""
    seen = set()
    for d in drawings:
        stroke, fill = ink(d, True), ink(d)
        if not any(c is not None and min(c) < 246 for c in (stroke, fill)):
            continue
        if not intersects(d["rect"], bounds):
            continue
        for kind, path in subpaths(d):
            if kind != "line" or len(path) not in (4, 5):
                continue
            if len(path) == 4 and fill is None and not d.get("closePath"):
                continue
            box = rect_of(path)
            if min(box[2] - box[0], box[3] - box[1]) < 0.25:
                continue
            if not within(box[:2], bounds, 0.001) or not within(box[2:], bounds, 0.001):
                continue
            if any(intersects(box, mask) for mask in masks):
                continue
            corners = {(round(x, 3), round(y, 3)) for x in box[::2] for y in box[1::2]}
            if {(round(x, 3), round(y, 3)) for x, y in path} != corners:
                continue
            if any(abs(x - u) > 0.01 and abs(y - v) > 0.01 for (x, y), (u, v) in zip(path, path[1:])):
                continue
            key = tuple(round(v, 2) for v in box)
            if key not in seen:
                seen.add(key)
                yield box


def _whisker(
    lines: Lines, axis: int, bound: float, center: float, direction: int, bounds: Rect, width: float
):
    candidates = []
    for line in lines.near(axis, center, 0.18):
        root, tip = (line.start, line.end) if direction > 0 else (line.end, line.start)
        if abs(root - bound) > 0.18 or (tip - bound) * direction <= 0.05:
            continue
        if not (bounds[axis] - 0.001 <= tip <= bounds[axis + 2] + 0.001):
            continue
        if lines.cap(axis, tip, center, width * 1.1):
            candidates.append(tip)
    if candidates and max(candidates) - min(candidates) <= 0.05:
        return sum(candidates) / len(candidates)
    return None


def box_records(
    drawings: list[dict[str, Any]],
    axis: AxisCalibration,
    bounds: Rect,
    masks: list[Rect],
    cfg: dict,
    warnings: list[str],
    embedded_labels,
):
    orientation = cfg.get("orientation", "vertical")
    if orientation not in ("vertical", "horizontal"):
        raise ValueError("Use horizontal or vertical for box orientation")
    labels = cfg.get("category_labels")
    if labels is not None and (
        not isinstance(labels, list)
        or not labels
        or not all(isinstance(label, str) and label.strip() for label in labels)
    ):
        raise ValueError("category_labels must contain nonempty strings in image order")
    j = 1 if orientation == "vertical" else 0
    group = 1 - j
    lines = Lines(drawings, bounds, masks, set())
    boxes = []
    unresolved = 0
    for r in _rectangles(drawings, bounds, masks):
        start, end = r[group], r[group + 2]
        center = (start + end) / 2
        width = end - start
        if width < 2.5 or width >= 0.85 * (bounds[group + 2] - bounds[group]):
            continue
        a, b = r[j], r[j + 2]
        # Require a crossbar strictly inside the box. A median coinciding
        # with a box border cannot be read unambiguously from its outline.
        tolerance = min(0.6, 0.05 * width)
        medians = [
            s.across
            for s in lines.near(group, (a + b) / 2, (b - a) / 2)
            if a + 0.04 < s.across < b - 0.04
            and abs(s.start - start) <= tolerance
            and abs(s.end - end) <= tolerance
        ]
        whiskers = (
            _whisker(lines, j, a, center, -1, bounds, width),
            _whisker(lines, j, b, center, 1, bounds, width),
        )
        if all(v is None for v in whiskers):
            continue
        if not medians or max(medians) - min(medians) > 0.05:
            unresolved += 1
            continue
        med = sum(medians) / len(medians)

        def data(position):
            if position is None:
                return None
            point = (center, position) if j == 1 else (position, center)
            return float(axis.pixel_to_data(*point)[j])

        adjacent = [(data(a), data(whiskers[0])), (data(b), data(whiskers[1]))]
        (q1, low), (q3, high) = sorted(adjacent)
        boxes.append(
            {
                "category": None,
                "orientation": orientation,
                "whisker_low": low,
                "q1": q1,
                "median": data(med),
                "q3": q3,
                "whisker_high": high,
                "center_pt": center,
                "width_pt": width,
            }
        )
    boxes.sort(key=lambda row: row["center_pt"])
    complete = True
    if unresolved:
        warnings.append(f"Skipped {unresolved} box(es) with an ambiguous median. Inspect these manually.")
        complete = False
    if labels is not None:
        if complete and len(labels) == len(boxes):
            for row, label in zip(boxes, labels):
                row["category"] = label
        else:
            complete = False
            warnings.append("Box count differs from the labels or medians are ambiguous. Labels withheld.")
    elif embedded_labels:
        for row in boxes:
            close = [
                s
                for position, s in embedded_labels
                if abs(position - row["center_pt"]) <= max(2, row["width_pt"] * 0.4)
            ]
            if len(close) == 1:
                row["category"] = close[0]
    if any(row["category"] is None for row in boxes):
        warnings.append("Unmatched box labels. Check image order and supply category_labels.")
    if any(row["whisker_low"] is None or row["whisker_high"] is None for row in boxes):
        warnings.append("Some whisker endpoints were not observed. Missing caps are blank.")
    if boxes:
        warnings.append("Verify the box and median convention in the caption. Whiskers need not be extrema.")
    return boxes, complete


def draw_boxes(draw: ImageDraw.ImageDraw, records: list[dict], axis: AxisCalibration):
    """Trace only visible statistics. Neither means nor outliers are substituted."""
    for row in records:
        vertical = row["orientation"] == "vertical"
        c = row["center_pixel"]
        half = row["width_pixel"] / 2

        def point(value, shift=0):
            if vertical:
                return c + shift, float(axis.data_to_pixel(axis.x_data_min, value)[1])
            return float(axis.data_to_pixel(value, axis.y_data_min)[0]), c + shift

        def cross(value, radius, color):
            draw.line([point(value, -radius), point(value, radius)], width=2, fill=color)

        for q, arm in (("q1", "whisker_low"), ("q3", "whisker_high")):
            cross(row[q], half, (0, 195, 235))
            if row[arm] is not None:
                draw.line([point(row[q]), point(row[arm])], width=1, fill=(225, 64, 12))
                cross(row[arm], half * 0.5, (225, 64, 12))
        for offset in (-half, half):
            draw.line([point(row["q1"], offset), point(row["q3"], offset)], width=2, fill=(0, 195, 235))
        cross(row["median"], half, (225, 0, 145))
