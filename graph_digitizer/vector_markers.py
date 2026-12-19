"""Recover printed vector symbols separately from trend lines and fitted curves."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
import math
from typing import Any

from .core import AxisCalibration
from .vector_geometry import Point, Rect, ink, intersects, rect_of, subpaths, within


@dataclass(frozen=True)
class Marker:
    center: Point
    size: float
    shape: str
    color: tuple[int, int, int]
    hollow: bool
    path_id: int

    @property
    def name(self) -> str:
        return "#%02x%02x%02x" % self.color + "-" + self.shape + ("-open" if self.hollow else "")


def _shape(kind: str, points: list[Point], bounds: Rect) -> str | None:
    """Require a recognisable outline, not just a near-square bounding box."""
    x0, y0, x1, y1 = bounds
    w, h = x1 - x0, y1 - y0
    normalized = [((x - x0) / w, (y - y0) / h) for x, y in points]
    if kind == "cubic":
        if len(points) < 7 or abs(w / h - 1) > 0.08:
            return None
        if all(abs(math.hypot(x - 0.5, y - 0.5) - 0.5) <= 0.025 for x, y in normalized):
            return "circle"
        return None

    def matches(vertices: list[Point]) -> bool:
        return len(normalized) == len(vertices) and all(
            min(math.dist(v, p) for p in normalized) < 0.045 for v in vertices
        )

    if abs(w / h - 1) < 0.08 and matches([(0, 0), (0, 1), (1, 0), (1, 1)]):
        return "square"
    if 0.5 <= w / h <= 2 and matches([(0.5, 0), (0, 0.5), (0.5, 1), (1, 0.5)]):
        return "diamond"
    if 0.7 <= w / h <= 1.4:
        for name, vertices in (
            ("triangle-up", [(0.5, 0), (0, 1), (1, 1)]),
            ("triangle-down", [(0.5, 1), (0, 0), (1, 0)]),
            ("triangle-left", [(0, 0.5), (1, 0), (1, 1)]),
            ("triangle-right", [(1, 0.5), (0, 0), (0, 1)]),
        ):
            if matches(vertices):
                return name
    return None


def _markers(drawings, bounds, exclusions, min_size, max_size):
    for i, d in enumerate(drawings):
        stroke, fill = ink(d, True), ink(d)
        hollow = fill is None or min(fill) >= 248
        color = stroke if hollow else fill
        if color is None or min(color) >= 248 or not intersects(d["rect"], bounds):
            continue
        for kind, points in subpaths(d):
            if len(points) < 3 or len(points) > 33:
                continue
            if math.dist(points[0], points[-1]) < 0.02:
                points = points[:-1]
            elif fill is None and not d.get("closePath"):
                continue
            r = rect_of(points)
            w, h = r[2] - r[0], r[3] - r[1]
            if min(w, h) < min_size or max(w, h) > max_size:
                continue
            center = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            if not within(center, bounds, 0.005) or any(intersects(r, box) for box in exclusions):
                continue
            shape = _shape(kind, points, r)
            if shape:
                yield Marker(center, max(w, h), shape, color, hollow, i)


@dataclass(frozen=True, order=True)
class Segment:
    across: float
    start: float
    end: float
    path_id: int


class Lines:
    """Index individual axial strokes by their transverse position in PDF points."""

    def __init__(self, drawings, bounds: Rect, exclusions: list[Rect], skip: set[int]):
        self.axes: list[list[Segment]] = [[], []]
        for i, d in enumerate(drawings):
            if i in skip or not intersects(d["rect"], bounds):
                continue
            color = ink(d, True)
            if color is None or min(color) >= 245 or d.get("dashes", "[] 0") not in (None, "[] 0", "[]0", ""):
                continue
            if not all(it[0] == "l" for it in d["items"]):
                continue
            for _, p, q in d["items"]:
                j = 0 if abs(p.y - q.y) <= 0.03 else 1
                if abs(p[1 - j] - q[1 - j]) > 0.03:
                    continue
                low, high = sorted((p[j], q[j]))
                if high - low < 0.08 or high - low > 0.9 * (bounds[j + 2] - bounds[j]):
                    continue
                if any(intersects(rect_of((p, q)), box) for box in exclusions):
                    continue
                s = Segment((p[1 - j] + q[1 - j]) / 2, low, high, i)
                self.axes[j].append(s)
        for lines in self.axes:
            lines.sort()
        self.positions = [[line.across for line in lines] for lines in self.axes]

    def near(self, j: int, across: float, tolerance: float = 0.08):
        positions = self.positions[j]
        left = bisect_left(positions, across - tolerance)
        right = bisect_right(positions, across + tolerance)
        return self.axes[j][left:right]

    def cap(self, j: int, endpoint: float, across: float, max_width: float) -> bool:
        return any(
            abs((s.start + s.end) / 2 - across) <= 0.12 and s.end - s.start <= max_width
            for s in self.near(1 - j, endpoint)
        )

    def error(self, j: int, marker: Marker, bounds: Rect, neighbors: list[float]):
        """Accept capped stems or centered, symmetric uncapped whiskers.

        Do not assign a grid line, an arm touching another marker, or an
        off-frame endpoint. A missing arm is not evidence of zero uncertainty.
        """
        pos, across = marker.center[j], marker.center[1 - j]
        candidates = set()
        for line in self.near(j, across):
            a, b = line.start, line.end
            if a > pos + 0.05 or b < pos - 0.05 or b - a < 0.2:
                continue
            if any(a - 0.05 <= v <= b + 0.05 and abs(v - pos) > 0.05 for v in neighbors):
                continue
            centered = abs((a + b) / 2 - pos) <= min(0.06, (b - a) / 8)
            cap_limit = max(16, marker.size * 4)
            first = self.cap(j, a, across, cap_limit)
            last = self.cap(j, b, across, cap_limit)
            if not (centered or first or last):
                continue
            if not centered and (a < pos - 0.05 and not first or b > pos + 0.05 and not last):
                continue
            ends = tuple(
                round(v, 5)
                if bounds[j] - 0.001 <= v <= bounds[j + 2] + 0.001 and abs(v - pos) > 0.05
                else None
                for v in (a, b)
            )
            if any(v is not None for v in ends):
                candidates.add(ends)
        if len(candidates) != 1:
            return (None, None)
        return candidates.pop()


def _selector(specs: list, marker: Marker) -> str | None:
    if not specs:
        return marker.name
    hits = []
    for spec in specs:
        if "shape" in spec and spec["shape"] != marker.shape:
            continue
        if "hollow" in spec and spec["hollow"] != marker.hollow:
            continue
        if "color" in spec and math.dist(spec["color"], marker.color) > spec.get("tolerance", 10):
            continue
        hits.append(spec["name"])
    if len(hits) > 1:
        raise ValueError(f"Multiple series match {marker.name}. Refine the color or shape.")
    return hits[0] if hits else None


def _validate_series(specs: list) -> set[str]:
    if not isinstance(specs, list):
        raise ValueError("series_list must be an array")
    names = set()
    for spec in specs:
        if not isinstance(spec, dict) or spec.keys() - {"name", "shape", "color", "hollow", "tolerance"}:
            raise ValueError("Scatter series accept name, shape, color, hollow and tolerance")
        name = spec.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Use nonempty, unique series names")
        if "hollow" in spec and type(spec["hollow"]) is not bool:
            raise ValueError("hollow must be a JSON boolean")
        if "color" in spec:
            if len(spec["color"]) != 3 or not all(0 <= n <= 255 for n in spec["color"]):
                raise ValueError("Use RGB values from 0 to 255")
        if not 0 <= spec.get("tolerance", 10) <= 442:
            raise ValueError("Use a finite RGB distance for tolerance")
        names.add(name)
    return names


def has_marker_series(drawings, bounds) -> bool:
    """A hint for callers who might mistake a fit for the plotted observations."""
    seen = set()
    for item in _markers(drawings, bounds, [], 1.0, 18.0):
        if item.name in seen:
            return True
        seen.add(item.name)
    return False


def scatter_records(
    drawings: list[dict[str, Any]],
    axis: AxisCalibration,
    bounds: Rect,
    exclusions: list[Rect],
    cfg: dict,
    warnings: list[str],
) -> tuple[list[dict], bool]:
    """One row per distinct visible marker style and position. Report ambiguous repeats."""
    min_size, max_size = cfg.get("min_marker_pt", 1.0), cfg.get("max_marker_pt", 18.0)
    if not 0 < min_size <= max_size < math.inf:
        raise ValueError("Invalid min_marker_pt or max_marker_pt")
    error_axes = cfg.get("error_axes", "none")
    if error_axes not in ("none", "x", "y", "xy"):
        raise ValueError("error_axes must be none, x, y or xy")
    specs = cfg.get("series_list", [])
    requested = _validate_series(specs)
    candidates = list(_markers(drawings, bounds, exclusions, min_size, max_size))
    # Some producers paint the fill and stroke as separate paths. Keep the
    # fill with an explicit path count and warn rather than infer replicates.
    locations = defaultdict(list)
    for m in candidates:
        locations[tuple(round(v, 3) for v in m.center) + (m.shape, round(m.size, 2))].append(m)
    unique = []
    for group in locations.values():
        painted = [m for m in group if not m.hollow]
        if len(group) == 2 and len(painted) == 1 and abs(group[0].path_id - group[1].path_id) == 1:
            unique.append((painted[0], 2))
        else:
            by_style = defaultdict(list)
            for m in group:
                by_style[m.name].append(m)
            unique.extend((g[0], len(g)) for g in by_style.values())
    if len(unique) < len(candidates):
        warnings.append(
            f"{len(candidates) - len(unique)} coincident marker path(s) combined. "
            "Repeated drawing operations cannot determine sample size."
        )
    lines = None
    coords = []
    if error_axes != "none":
        lines = Lines(drawings, bounds, exclusions, {m.path_id for m in candidates})
        coords = [sorted((m.center[1 - j], m.center[j]) for m in candidates) for j in range(2)]

    rows = []
    absent = defaultdict(int)
    for marker, n_paths in unique:
        series = _selector(specs, marker)
        if not series:
            continue
        xp, yp = marker.center
        x, y = axis.pixel_to_data(xp, yp)
        row = {
            "series": series,
            "shape": marker.shape,
            "hollow": marker.hollow,
            "x": float(x),
            "y": float(y),
            "x_pt": xp,
            "y_pt": yp,
            "diameter_pt": marker.size,
            "color_rgb": list(marker.color),
            "path_count": n_paths,
        }
        if lines:
            for j, key in enumerate("xy"):
                if key not in error_axes:
                    continue
                across = marker.center[1 - j]
                low = bisect_left(coords[j], (across - 0.08, -math.inf))
                high = bisect_right(coords[j], (across + 0.08, math.inf))
                ends = lines.error(j, marker, bounds, [p for _, p in coords[j][low:high]])
                if any(p is None for p in ends):
                    absent[key] += 1
                row[key + "_low"] = row[key + "_high"] = None
                for v in ends:
                    if v is None:
                        continue
                    value = float(axis.pixel_to_data(v, yp)[0] if j == 0 else axis.pixel_to_data(xp, v)[1])
                    row[key + ("_low" if value < row[key] else "_high")] = value
        rows.append(row)
    for key, n in absent.items():
        warnings.append(
            f"{n} marker(s) lack at least one confirmed {key.upper()} endpoint. "
            "Verify these against the original. Unresolved endpoints are blank."
        )
    missing = requested - {row["series"] for row in rows}
    if missing:
        warnings.append(f"No markers for {', '.join(sorted(missing))}.")
    rows.sort(key=lambda r: (r["series"], r["x_pt"], r["y_pt"]))
    return rows, not missing
