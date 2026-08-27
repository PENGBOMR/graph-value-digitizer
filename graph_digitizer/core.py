"""Deterministic image-to-data extraction primitives.

The MVP assumes a 2-D plot with an approximately rectangular plot area. The
calibration is explicit so a user can correct the result on difficult images.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import csv
import json
import math
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
from PIL import Image


def load_image_rgb(image_path: str | Path) -> np.ndarray:
    """Load an image as an RGB uint8 array with shape (height, width, 3)."""
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"Image not found: {path}")
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8).copy()


@dataclass(frozen=True)
class AxisCalibration:
    """Mapping between plot pixels and data coordinates.

    Pixel origin is the top-left of the image. ``left/right`` bound X and
    ``top/bottom`` bound Y. Data ranges may be descending, but log axes must
    contain positive values.
    """

    x_pixel_min: float
    x_pixel_max: float
    y_pixel_top: float
    y_pixel_bottom: float
    x_data_min: float
    x_data_max: float
    y_data_min: float
    y_data_max: float
    x_scale: str = "linear"
    y_scale: str = "linear"

    def __post_init__(self) -> None:
        if self.x_pixel_max <= self.x_pixel_min:
            raise ValueError("x_pixel_max must be greater than x_pixel_min")
        if self.y_pixel_bottom <= self.y_pixel_top:
            raise ValueError("y_pixel_bottom must be greater than y_pixel_top")
        if self.x_scale not in {"linear", "log"} or self.y_scale not in {"linear", "log"}:
            raise ValueError("scale must be 'linear' or 'log'")
        if self.x_scale == "log" and (self.x_data_min <= 0 or self.x_data_max <= 0):
            raise ValueError("log X axes require positive data limits")
        if self.y_scale == "log" and (self.y_data_min <= 0 or self.y_data_max <= 0):
            raise ValueError("log Y axes require positive data limits")

    @staticmethod
    def _interpolate(t: np.ndarray | float, low: float, high: float, scale: str) -> np.ndarray | float:
        if scale == "linear":
            return low + np.asarray(t) * (high - low)
        return np.exp(np.log(low) + np.asarray(t) * (np.log(high) - np.log(low)))

    @staticmethod
    def _fraction(value: np.ndarray | float, low: float, high: float, scale: str) -> np.ndarray | float:
        if scale == "linear":
            return (np.asarray(value) - low) / (high - low)
        return (np.log(np.asarray(value)) - math.log(low)) / (math.log(high) - math.log(low))

    def pixel_to_data(self, x_pixel: np.ndarray | float, y_pixel: np.ndarray | float) -> tuple[np.ndarray | float, np.ndarray | float]:
        """Convert image pixels to data values; image Y is inverted."""
        tx = (np.asarray(x_pixel) - self.x_pixel_min) / (self.x_pixel_max - self.x_pixel_min)
        ty = (self.y_pixel_bottom - np.asarray(y_pixel)) / (self.y_pixel_bottom - self.y_pixel_top)
        return (
            self._interpolate(tx, self.x_data_min, self.x_data_max, self.x_scale),
            self._interpolate(ty, self.y_data_min, self.y_data_max, self.y_scale),
        )

    def data_to_pixel(self, x_data: np.ndarray | float, y_data: np.ndarray | float) -> tuple[np.ndarray | float, np.ndarray | float]:
        """Convert data values to image pixels; image Y is inverted."""
        tx = self._fraction(x_data, self.x_data_min, self.x_data_max, self.x_scale)
        ty = self._fraction(y_data, self.y_data_min, self.y_data_max, self.y_scale)
        return (
            self.x_pixel_min + tx * (self.x_pixel_max - self.x_pixel_min),
            self.y_pixel_bottom - ty * (self.y_pixel_bottom - self.y_pixel_top),
        )

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict[str, object]) -> "AxisCalibration":
        return cls(**values)


def estimate_curve_color(image_rgb: np.ndarray) -> tuple[int, int, int]:
    """Estimate a saturated foreground curve color from an RGB image."""
    if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
        raise ValueError("image_rgb must have shape (height, width, 3)")
    pixels = image_rgb.reshape(-1, 3).astype(np.int16)
    spread = pixels.max(axis=1) - pixels.min(axis=1)
    brightness = pixels.mean(axis=1)
    colored = pixels[(spread >= 45) & (brightness < 245)]
    if colored.size:
        return tuple(np.median(colored, axis=0).round().astype(int).tolist())
    dark = pixels[brightness < 150]
    if dark.size:
        return tuple(np.median(dark, axis=0).round().astype(int).tolist())
    return (220, 50, 50)


def _normalise_roi(roi: Sequence[float] | None, width: int, height: int) -> tuple[int, int, int, int]:
    if roi is None:
        return 0, 0, width - 1, height - 1
    if len(roi) != 4:
        raise ValueError("roi must be [left, top, right, bottom]")
    left, top, right, bottom = [int(round(v)) for v in roi]
    left, right = sorted((max(0, left), min(width - 1, right)))
    top, bottom = sorted((max(0, top), min(height - 1, bottom)))
    if right <= left or bottom <= top:
        raise ValueError("roi must describe a non-empty rectangle")
    return left, top, right, bottom


def extract_curve_pixels(
    image_rgb: np.ndarray,
    color: Sequence[int] | None = None,
    tolerance: float = 70,
    roi: Sequence[float] | None = None,
    min_matches_per_column: int = 1,
) -> np.ndarray:
    """Return one representative ``(x_pixel, y_pixel)`` per detected column."""
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    height, width = image_rgb.shape[:2]
    left, top, right, bottom = _normalise_roi(roi, width, height)
    target = np.asarray(color if color is not None else estimate_curve_color(image_rgb), dtype=np.float32)
    if target.shape != (3,):
        raise ValueError("color must contain three RGB values")
    crop = image_rgb[top : bottom + 1, left : right + 1].astype(np.float32)
    distance = np.sqrt(np.sum((crop - target) ** 2, axis=2))
    mask = distance <= float(tolerance)
    points: list[tuple[float, float]] = []
    for x_index in range(mask.shape[1]):
        ys = np.flatnonzero(mask[:, x_index])
        if ys.size >= min_matches_per_column:
            points.append((left + x_index, top + float(np.median(ys))))
    if not points:
        return np.empty((0, 2), dtype=np.float64)
    return np.asarray(points, dtype=np.float64)


def _interpolate_missing(points: np.ndarray, x_values: np.ndarray) -> np.ndarray:
    if points.shape[0] < 2:
        return points
    known_x, known_y = points[:, 0], points[:, 1]
    valid = (x_values >= known_x[0]) & (x_values <= known_x[-1])
    y_values = np.interp(x_values[valid], known_x, known_y)
    return np.column_stack((x_values[valid], y_values))


def extract_curve_points(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    color: Sequence[int] | None = None,
    tolerance: float = 70,
    roi: Sequence[float] | None = None,
    samples: int | None = 200,
) -> list[dict[str, float]]:
    """Extract curve pixels, optionally resample, and return X/Y data rows."""
    pixels = extract_curve_pixels(image_rgb, color=color, tolerance=tolerance, roi=roi)
    if pixels.size == 0:
        return []
    pixels = pixels[np.argsort(pixels[:, 0])]
    if samples is not None:
        if samples < 2:
            raise ValueError("samples must be at least 2")
        x_values = np.linspace(pixels[0, 0], pixels[-1, 0], int(samples))
        pixels = _interpolate_missing(pixels, x_values)
    x_data, y_data = calibration.pixel_to_data(pixels[:, 0], pixels[:, 1])
    return [{"x": float(x), "y": float(y)} for x, y in zip(x_data, y_data)]


def write_points_csv(points: Iterable[dict[str, float]], output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["x", "y"])
        writer.writeheader()
        writer.writerows(points)
    return path


def write_points_json(points: Iterable[dict[str, float]], output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(points), ensure_ascii=False, indent=2), encoding="utf-8")
    return path
