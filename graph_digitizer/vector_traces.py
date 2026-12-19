"""Selected vector traces and two-sided fills, sampled in displayed coordinates."""

from __future__ import annotations

from collections import defaultdict
import math

import numpy as np

from .sampling import at_positions, report_missing, requested_pixels
from .vector_geometry import ink, intersects, rect_of, within


def _flatten(a, b, c, d, depth=0):
    """Subdivide until cubic control points lie near the corresponding chord."""
    if depth >= 11 or max(math.dist(b, (2 * a + d) / 3), math.dist(c, (a + 2 * d) / 3)) < 0.02:
        yield tuple(d)
        return
    ab, bc, cd = (a + b) / 2, (b + c) / 2, (c + d) / 2
    s, t = (ab + bc) / 2, (bc + cd) / 2
    mid = (s + t) / 2
    yield from _flatten(a, ab, s, mid, depth + 1)
    yield from _flatten(mid, t, cd, d, depth + 1)


def _paths(drawing):
    points = []
    for item in drawing["items"]:
        if item[0] not in ("l", "c"):
            if points:
                yield points
                points = []
            continue
        start = tuple(item[1])
        if points and math.dist(points[-1], start) > 0.003:
            yield points
            points = []
        if not points:
            points = [start]
        if item[0] == "c":
            points.extend(_flatten(*(np.array(tuple(p)) for p in item[1:])))
        elif math.dist(points[-1], tuple(item[2])) > 0.00001:
            points.append(tuple(item[2]))
    if points:
        yield points


def _monotone(points):
    """Only invert strictly monotone segments. Never sort a loop by X."""
    if len(points) < 2:
        return None
    line = np.array(points, dtype=float)
    if line[-1, 0] < line[0, 0]:
        line = line[::-1]
    if np.any(np.diff(line[:, 0]) <= 0.00001):
        return None
    return line


def _band(points):
    """Recover two monotone boundaries of a filled polygon, including pointed ends."""
    vertices = list(points)
    if math.dist(vertices[0], vertices[-1]) <= 0.003:
        vertices.pop()
    if len(vertices) < 5:
        return None  # rectangles, markers and triangles are not sufficient
    left = int(np.argmin([p[0] for p in vertices]))
    cycle = vertices[left:] + vertices[:left]
    right = int(np.argmax([p[0] for p in cycle]))
    arms = [cycle[: right + 1], [cycle[0], *reversed(cycle[right:])]]
    lines = []
    for arm in arms:
        # Skip vertical polygon closures only at the ends of each arm.
        if len(arm) > 1 and abs(arm[1][0] - arm[0][0]) < 0.003:
            arm = arm[1:]
        if len(arm) > 1 and abs(arm[-1][0] - arm[-2][0]) < 0.003:
            arm = arm[:-1]
        boundary = _monotone(arm)
        if boundary is None:
            return None
        lines.append(boundary)
    xs = np.unique(np.concatenate([arm[:, 0] for arm in lines]))
    first, second = [np.interp(xs, arm[:, 0], arm[:, 1]) for arm in lines]
    if ((first > second + 0.002).any() and (first < second - 0.002).any()) or np.max(
        abs(first - second)
    ) < 0.05:
        return None
    return lines


def _rgb_ok(value):
    return isinstance(value, (list, tuple)) and len(value) == 3 and all(0 <= c <= 255 for c in value)


def _specs(cfg, ribbon):
    specs = cfg.get("series_list")
    if not isinstance(specs, list) or not specs:
        raise ValueError("This vector mode needs a series_list with explicit name and PDF ink color")
    names = []
    for spec in specs:
        valid = {"name", "color", "tolerance"}
        if ribbon:
            valid |= {"line_color", "line_tolerance"}
        if not isinstance(spec, dict) or spec.keys() - valid:
            raise ValueError(f"Use only {sorted(valid)} for this vector mode")
        name = spec.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Use unique series names")
        if not _rgb_ok(spec.get("color")) or ("line_color" in spec and not _rgb_ok(spec["line_color"])):
            raise ValueError("Use a color with three values from 0 to 255")
        if any(not 0 <= spec.get(key, 10) <= 442 for key in ("tolerance", "line_tolerance")):
            raise ValueError("Color tolerance must be a finite RGB distance")
        names.append(name)
    return specs, names


def _interpolate(line, xs):
    px, py = line.T
    result = np.interp(xs, px, py)
    result[(xs < px[0] - 0.0001) | (xs > px[-1] + 0.0001)] = np.nan
    return result


def _pieces(lines, centers, bounds, masks, axis, name, ribbon, first_id, requested):
    xs = np.unique(np.concatenate([line[:, 0] for line in lines]))
    start, stop = max(xs[0], bounds[0]), min(xs[-1], bounds[2])
    if stop - start < 0.00001:
        return []
    xs = xs[(xs >= start) & (xs <= stop)]
    if centers:
        # A line may have additional vertices inside a coarsely drawn polygon.
        knots = np.concatenate([c[:, 0] for c in centers])
        xs = np.concatenate([xs, knots[(knots > start) & (knots < stop)]])
    xs = np.unique(np.concatenate([xs, [start, stop]]))
    # Evaluate both boundaries and any center line *at* the requested X.
    # A missing center line is never synthesized between disjoint paths.
    additions = set()
    if requested is not None:
        selected = requested[(requested >= start) & (requested <= stop)]
        if len(selected):
            pos = np.searchsorted(xs, selected)
            distance = np.minimum(
                abs(xs[np.maximum(pos - 1, 0)] - selected), abs(xs[np.minimum(pos, len(xs) - 1)] - selected)
            )
            new = selected[distance > 0.0001]
            additions = set(new)
            xs = np.unique(np.concatenate([xs, new]))
    ys = np.array([_interpolate(a, xs) for a in lines])
    top, bottom = ys.min(axis=0), ys.max(axis=0)
    mids = np.full(len(xs), np.nan)
    if centers:
        trusted = np.zeros(len(xs), dtype=int)
        for c in centers:
            line = _interpolate(c, xs)
            inside = (line >= top - 0.001) & (line <= bottom + 0.001)
            mids[inside] = line[inside]
            trusted[inside] += 1
        mids[trusted != 1] = np.nan
    xdata, ya = axis.pixel_to_data(xs, top)
    _, yb = axis.pixel_to_data(xs, bottom)
    _, middle = axis.pixel_to_data(xs, mids)
    rows = []
    previous = None
    segment = first_id - 1
    for i, x in enumerate(xs):
        column = (x, top[i], x, bottom[i])
        if (
            not within(column[:2], bounds, 0.001)
            or not within(column[2:], bounds, 0.001)
            or any(intersects(column, b) for b in masks)
        ):
            previous = None
            continue
        if previous is not None:
            box = (previous[0], min(previous[1], top[i]), x, max(previous[3], bottom[i]))
            if any(intersects(box, m) for m in masks):
                previous = None
        if previous is None:
            segment += 1
        previous = column
        row = {"series": name, "segment_id": segment, "x": float(xdata[i])}
        if requested is not None and x in additions:
            row["sample_method"] = "interpolated"
        if ribbon:
            row.update(
                y_low=float(min(ya[i], yb[i])),
                y_high=float(max(ya[i], yb[i])),
                y_mid=float(middle[i]) if np.isfinite(middle[i]) else None,
                mid_source="line" if np.isfinite(middle[i]) else "unresolved",
            )
        else:
            row["y"] = float(ya[i])
        rows.append(row)
    return rows


def trace_records(drawings, axis, bounds, masks, cfg, warnings, *, ribbon):
    specs, names = _specs(cfg, ribbon)
    min_span = cfg.get("min_span_pt", max(8, 0.04 * (bounds[2] - bounds[0])))
    if not 0 < min_span < math.inf:
        raise ValueError("min_span_pt must be positive")
    traces = defaultdict(list)
    centers = defaultdict(list)
    rejected = set()
    for d in drawings:
        if d["rect"].width < min_span or not intersects(d["rect"], bounds):
            continue
        fill = ink(d)
        stroke = ink(d, True)
        if not ribbon and fill is not None:
            continue
        color = fill if ribbon else stroke
        candidates = [s for s in specs if color and math.dist(color, s["color"]) <= s.get("tolerance", 10)]
        if len(candidates) > 1:
            raise ValueError("One PDF color matches multiple requested series. Narrow the tolerance.")
        line_specs = [
            s
            for s in specs
            if ribbon
            and fill is None
            and stroke
            and "line_color" in s
            and math.dist(stroke, s["line_color"]) <= s.get("line_tolerance", 10)
        ]
        if not candidates and not line_specs:
            continue
        for points in _paths(d):
            rect = rect_of(points)
            if rect[2] - rect[0] < min_span or not intersects(rect, bounds):
                continue
            if line_specs:
                line = _monotone(points)
                if line is not None:
                    for spec in line_specs:
                        centers[spec["name"]].append(line)
            if not candidates:
                continue
            name = candidates[0]["name"]
            shape = _band(points) if ribbon else _monotone(points)
            if shape is None:
                rejected.add(name)
            elif (
                not ribbon
                and rect[3] - rect[1] < 0.01
                and (abs(rect[1] - bounds[1]) < 1 or abs(rect[1] - bounds[3]) < 1)
            ):
                continue
            else:
                traces[name].append(shape if ribbon else [shape])
    rows = []
    requested = requested_pixels(cfg["x_values"], axis)[1] if "x_values" in cfg else None
    complete = True
    for name in names:
        next_id = 1
        for trace in traces[name]:
            run = _pieces(trace, centers[name], bounds, masks, axis, name, ribbon, next_id, requested)
            if run:
                rows.extend(run)
                next_id = run[-1]["segment_id"] + 1
        if next_id == 1:
            warnings.append(f"No supported paths for {name}. Check color and geometry.")
            complete = False
        if name in rejected:
            warnings.append(f"Skipped a non-monotone or unsupported path for {name}. Check the overlay.")
    coverage = {}
    if "x_values" in cfg:
        rows, coverage = at_positions(rows, cfg["x_values"], axis, names, vector=True)
        complete = report_missing(coverage, warnings) and complete
    if ribbon and any(row["y_mid"] is None for row in rows):
        warnings.append("No unique centre line at some positions. Those y_mid values are blank.")
    return rows, complete, coverage
