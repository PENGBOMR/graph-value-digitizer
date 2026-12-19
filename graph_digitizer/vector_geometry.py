"""PDF coordinates shared by the vector readers and their verification images."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any, Iterator, Sequence

import numpy as np
import pymupdf
from PIL import Image

from .core import AxisCalibration


@dataclass(frozen=True)
class Panel:
    """A view in page points and the pixel grid of this exact rendered crop."""

    clip: pymupdf.Rect
    dpi: int
    pixels: pymupdf.IRect

    @classmethod
    def from_page(cls, page: pymupdf.Page, rect: Sequence[float] | None, dpi: int) -> "Panel":
        if type(dpi) is not int or dpi <= 0:
            raise ValueError("dpi must be a positive integer")
        if rect is None:
            rect = [0, 0, 1, 1]
        if len(rect) != 4 or not all(0 <= v <= 1 for v in rect) or rect[0] >= rect[2] or rect[1] >= rect[3]:
            raise ValueError("Use a normalized, ordered PDF crop [left, top, right, bottom]")
        w, h = page.rect.width, page.rect.height
        clip = pymupdf.Rect(rect[0] * w, rect[1] * h, rect[2] * w, rect[3] * h)
        pixels = (clip * pymupdf.Matrix(dpi / 72, dpi / 72)).irect
        if pixels.width < 2 or pixels.height < 2:
            raise ValueError("Crop is too small at this DPI")
        return cls(clip, dpi, pixels)

    @property
    def scale(self) -> float:
        return self.dpi / 72

    @property
    def size(self) -> list[int]:
        return [self.pixels.width, self.pixels.height]

    def to_pixels(self, x: float, y: float) -> tuple[float, float]:
        return x * self.scale - self.pixels.x0, y * self.scale - self.pixels.y0

    def to_page(self, x: float, y: float) -> tuple[float, float]:
        return (x + self.pixels.x0) / self.scale, (y + self.pixels.y0) / self.scale

    def page_box(self, box: Sequence[float]) -> tuple[float, float, float, float]:
        if len(box) != 4 or not all(math.isfinite(v) for v in box):
            raise ValueError("Use finite crop pixels [left, top, right, bottom]")
        left, top, right, bottom = box
        if not (0 <= left < right <= self.pixels.width and 0 <= top < bottom <= self.pixels.height):
            raise ValueError("Pixel rectangle must be ordered and inside the crop")
        return (*self.to_page(left, top), *self.to_page(right, bottom))

    def convert_axis(self, axis: AxisCalibration, *, to_pixels: bool) -> AxisCalibration:
        convert = self.to_pixels if to_pixels else self.to_page
        l, t, r, b = axis.plot_box()
        left, top = convert(l, t)
        right, bottom = convert(r, b)
        return AxisCalibration(
            left,
            right,
            top,
            bottom,
            axis.x_data_min,
            axis.x_data_max,
            axis.y_data_min,
            axis.y_data_max,
            axis.x_scale,
            axis.y_scale,
        )

    def image(self, page: pymupdf.Page, original: str | Path | None = None) -> np.ndarray:
        pix = page.get_pixmap(clip=self.clip, dpi=self.dpi, colorspace=pymupdf.csRGB, alpha=False)
        if pix.irect != self.pixels:
            raise ValueError("Inconsistent PDF crop dimensions. Recheck page and DPI.")
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        if original:
            dest = Path(original)
            dest.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(rgb).save(dest)
        return rgb


def rgb255(color: Sequence[float] | None) -> tuple[int, int, int] | None:
    """Convert a normalized PDF gray, RGB or CMYK color into an RGB triplet."""
    if not color:
        return None
    channels = [max(0.0, min(1.0, float(c))) for c in color]
    if len(channels) == 4:
        channels = [(1 - c) * (1 - channels[3]) for c in channels[:3]]
    if len(channels) == 1:
        channels *= 3
    if len(channels) != 3:
        return None
    return tuple(round(c * 255) for c in channels)


def ink(drawing: dict[str, Any], stroke: bool = False) -> tuple[int, int, int] | None:
    key, opacity = ("color", "stroke_opacity") if stroke else ("fill", "fill_opacity")
    alpha = drawing.get(opacity)
    return None if alpha is not None and alpha <= 0 else rgb255(drawing.get(key))


Point = tuple[float, float]
Rect = tuple[float, float, float, float]


def subpaths(drawing: dict[str, Any]) -> Iterator[tuple[str, list[Point]]]:
    """Yield individual closed or open paths, including compound marker drawings.

    Cubic paths include a midpoint per segment so a glyph with four cubic
    corners does not automatically qualify as a circle.
    """
    points: list[Point] = []
    kind = "line"
    for item in drawing["items"]:
        op = item[0]
        if points and (op not in ("l", "c") or math.dist(points[-1], tuple(item[1])) > 0.01):
            yield kind, points
            points, kind = [], "line"
        if op in ("re", "qu"):
            r = item[1]
            if op == "re":
                corners = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
            else:
                corners = [tuple(v) for v in (r.ul, r.ur, r.lr, r.ll)]
            yield "line", corners + [corners[0]]
        elif op in ("l", "c"):
            if not points:
                points.append(tuple(item[1]))
            if op == "c":
                kind = "cubic"
                a, b, c, d = item[1:]
                points.append(((a.x + 3 * b.x + 3 * c.x + d.x) / 8, (a.y + 3 * b.y + 3 * c.y + d.y) / 8))
            points.append(tuple(item[-1]))
    if points:
        yield kind, points


def rect_of(points: Sequence[Point]) -> Rect:
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def intersects(a: Rect, b: Rect) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def within(point: Point, rect: Rect, epsilon: float = 0) -> bool:
    return (
        rect[0] - epsilon <= point[0] <= rect[2] + epsilon
        and rect[1] - epsilon <= point[1] <= rect[3] + epsilon
    )
