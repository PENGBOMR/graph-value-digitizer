"""Locate the centre of a printed bar outline and of the cap at a stem tip."""

from __future__ import annotations

import numpy as np


def _dark_border(
    image: np.ndarray,
    side: int,
    direction: int,
    low: int,
    high: int,
    radius: int,
    excluded: np.ndarray | None,
):
    """Sample median brightness normal to the edge, omitting corners and error stems."""
    margin = max(1, round((high - low) * 0.15))
    low, high = low + margin, high - margin
    if high - low < 6:
        return None
    positions = side + np.arange(-1, radius + 1) * direction
    positions = positions[(positions >= 0) & (positions < image.shape[0])]
    if len(positions) < 5:
        return None
    area = image[positions, low : high + 1]
    # An outline must be a distinct dark stripe, bounded by lighter pixels
    # both toward the fill and toward the outside, across most of the span.
    intensity = area.astype(np.float32).mean(axis=2)
    profile = np.median(intensity, axis=1)
    # Find the first distinct local trough when walking out from the fill.
    # A nearby bar may have a darker outline than this one.
    peaks = (
        np.flatnonzero(
            (profile[1:-1] <= profile[:-2])
            & (profile[1:-1] < profile[2:])
            & (profile[1:-1] <= profile[0] - 25)
        )
        + 1
    )
    if not len(peaks):
        return None
    peak = int(peaks[0])
    if peak < 2:
        return None
    base = float(profile[peak])
    contrast = min(float(profile[0]), float(profile[peak + 1 :].max())) - base
    if contrast < 25 or np.mean(intensity[peak] <= base + contrast * 0.35) < 0.72:
        return None
    # Reject colored shadows or a neighboring series that runs to the edge.
    median_color = np.median(area[peak], axis=0)
    if np.ptp(median_color) > 35:
        return None
    a = b = peak
    half = base + contrast * 0.5
    while a > 0 and profile[a - 1] <= half:
        a -= 1
    while b + 1 < len(profile) and profile[b + 1] <= half:
        b += 1
    # A blurred edge may start several samples from the last pixel that
    # matched the fill. Reject an intervening light gap before the trough.
    if a <= 0 or b >= len(profile) - 1 or a - 1 > max(2, 2 * (b - a + 1)):
        return None
    if np.max(profile[1 : a + 1]) > profile[0] + 20:
        return None
    if excluded is not None and excluded[positions[: b + 2], low : high + 1].any():
        return None
    # Subpixel position of the half-contrast crossings on the two sides.
    first = a - (half - float(profile[a])) / (float(profile[a - 1]) - float(profile[a]))
    last = b + (half - float(profile[b])) / (float(profile[b + 1]) - float(profile[b]))
    return side + direction * ((first + last) / 2 - 1), last - first


def outline_tip(image, box, tip, horizontal, excluded):
    """Require evidence on the long sides before replacing the last filled row."""
    x0, y0, x1, y1 = box
    if horizontal:
        image = image.swapaxes(0, 1)
        excluded = None if excluded is None else excluded.T
        x0, y0, x1, y1 = y0, x0, y1, x1
    if min(x1 - x0, y1 - y0) < 9:
        return None
    radius = max(5, min(18, round(0.25 * (x1 - x0))))
    direction = -1 if abs(tip - y0) < abs(tip - y1) else 1
    edge = _dark_border(image, round(tip), direction, x0, x1, radius, excluded)
    if edge is None:
        return None
    for x, d in [(x0, -1), (x1, 1)]:
        across = _dark_border(
            image.swapaxes(0, 1), x, d, y0, y1, radius, None if excluded is None else excluded.T
        )
        if across is None or abs(across[1] - edge[1]) > max(2.0, edge[1] * 0.65):
            return None
    return float(edge[0]), float(edge[1])


def cap_position(image, cx, hit, anchor, color, tolerance, excluded):
    """Return the center of a distinct transverse cap, otherwise retain the observed stem tip."""
    if hit is None:
        return None
    if abs(hit - anchor) < 5:
        return float(hit)
    radius = 24
    a = max(0, cx - radius)
    b = min(image.shape[1], cx + radius + 1)
    # Inspect from the outermost ink pixel towards the marker.
    length = abs(hit - anchor)
    order = hit + np.sign(anchor - hit) * np.arange(min(18, length // 2 + 1))
    strip = image[order, a:b].astype(np.float32)
    matched = np.linalg.norm(strip - np.asarray(color, dtype=float), axis=2) <= tolerance
    if excluded is not None:
        matched &= ~excluded[order, a:b]
    # Width of the connected run intersecting the stem, excluding unrelated text.
    widths = []
    for row in matched:
        indices = np.flatnonzero(row)
        if not len(indices):
            widths.append(0)
            continue
        cuts = np.where(np.diff(indices) > 1)[0] + 1
        spans = np.split(indices, cuts)
        widths.append(max([len(v) for v in spans if v[0] - 2 <= cx - a <= v[-1] + 2] or [0]))
    peak = max(widths)
    if peak < 5 or peak < max(1, widths[-1]) * 1.8:
        return float(hit)
    rows = np.flatnonzero(np.asarray(widths) >= peak * 0.60)
    if rows[0] > 1 or np.any(np.diff(rows) > 1):
        return float(hit)
    return float((order[rows[0]] + order[rows[-1]]) / 2)
