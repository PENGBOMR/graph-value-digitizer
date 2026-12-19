"""Deterministic image-to-data extraction primitives.

Supports both explicit 4-corner plot-box calibration and multi-tick
calibration (like GetData Graph Digitizer / WebPlotDigitizer), linear and log
scales, perceptual CIE Lab or RGB color matching, automatic plot-box detection,
and dominant curve/bar palette discovery.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import csv
import json
import math
from pathlib import Path
from typing import Any, Iterable, Sequence

import cv2
import numpy as np
from PIL import Image


def load_image_rgb(image_path: str | Path) -> np.ndarray:
    """Load an image as an RGB uint8 array with shape (height, width, 3)."""
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"Image not found: {path}")
    with Image.open(path) as image:
        # Transparent canvas pixels often contain black RGB; avoid detecting a
        # solid black plot or a line that is actually fully transparent.
        if "A" in image.getbands() or "transparency" in image.info:
            background = Image.new("RGBA", image.size, "white")
            image = Image.alpha_composite(background, image.convert("RGBA"))
        return np.asarray(image.convert("RGB"), dtype=np.uint8).copy()


def save_image_rgb(image_rgb: np.ndarray, output_path: str | Path) -> Path:
    """Save an RGB uint8 numpy array to disk."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.asarray(image_rgb, dtype=np.uint8)).save(path)
    return path


@dataclass(frozen=True)
class AxisCalibration:
    """Mapping between plot pixels and data coordinates.

    Pixel origin is the top-left of the image. ``x_pixel_min/x_pixel_max`` bound
    the calibrated X reference span and ``y_pixel_top/y_pixel_bottom`` bound the
    calibrated Y reference span. Data ranges may be descending, but log axes must
    contain strictly positive values.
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
        limits = self.plot_box() + [self.x_data_min, self.x_data_max, self.y_data_min, self.y_data_max]
        if not all(math.isfinite(v) for v in limits):
            raise ValueError("Calibration pixels and data limits must be finite")
        if self.x_data_min == self.x_data_max or self.y_data_min == self.y_data_max:
            raise ValueError("Each axis needs two distinct data limits")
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

    def pixel_to_data(
        self, x_pixel: np.ndarray | float, y_pixel: np.ndarray | float
    ) -> tuple[np.ndarray | float, np.ndarray | float]:
        """Convert image pixels to data values; image Y is inverted."""
        tx = (np.asarray(x_pixel, dtype=np.float64) - self.x_pixel_min) / (self.x_pixel_max - self.x_pixel_min)
        ty = (self.y_pixel_bottom - np.asarray(y_pixel, dtype=np.float64)) / (self.y_pixel_bottom - self.y_pixel_top)
        return (
            self._interpolate(tx, self.x_data_min, self.x_data_max, self.x_scale),
            self._interpolate(ty, self.y_data_min, self.y_data_max, self.y_scale),
        )

    def data_to_pixel(
        self, x_data: np.ndarray | float, y_data: np.ndarray | float
    ) -> tuple[np.ndarray | float, np.ndarray | float]:
        """Convert data values to image pixels; image Y is inverted."""
        tx = self._fraction(x_data, self.x_data_min, self.x_data_max, self.x_scale)
        ty = self._fraction(y_data, self.y_data_min, self.y_data_max, self.y_scale)
        return (
            self.x_pixel_min + tx * (self.x_pixel_max - self.x_pixel_min),
            self.y_pixel_bottom - ty * (self.y_pixel_bottom - self.y_pixel_top),
        )

    def plot_box(self) -> list[float]:
        """Return ``[left, top, right, bottom]`` pixel bounding box."""
        return [self.x_pixel_min, self.y_pixel_top, self.x_pixel_max, self.y_pixel_bottom]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_tick_points(
        cls,
        x_tick_1: tuple[float, float],
        x_tick_2: tuple[float, float],
        y_tick_1: tuple[float, float],
        y_tick_2: tuple[float, float],
        x_scale: str = "linear",
        y_scale: str = "linear",
    ) -> "AxisCalibration":
        """Build calibration from any two known X tick points and any two Y tick points.

        Each tick is ``(pixel_coordinate, data_value)``. Order does not matter;
        pixel coordinates are sorted automatically (left->right for X, top->bottom for Y).
        """
        (xp1, xv1), (xp2, xv2) = sorted([x_tick_1, x_tick_2], key=lambda pair: pair[0])
        (yp_top, yv_top), (yp_bot, yv_bot) = sorted([y_tick_1, y_tick_2], key=lambda pair: pair[0])
        return cls(
            x_pixel_min=float(xp1),
            x_pixel_max=float(xp2),
            y_pixel_top=float(yp_top),
            y_pixel_bottom=float(yp_bot),
            x_data_min=float(xv1),
            x_data_max=float(xv2),
            y_data_min=float(yv_bot),
            y_data_max=float(yv_top),
            x_scale=x_scale,
            y_scale=y_scale,
        )

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "AxisCalibration":
        """Create a mapping from explicit limits or two or more ticks per axis."""
        return calibrate_axes(values)[0]


def _tick_array(raw: Any, name: str, scale: str, minimum: int) -> np.ndarray:
    ticks = np.asarray(raw, dtype=float)
    if ticks.ndim != 2 or ticks.shape[1] != 2 or len(ticks) < minimum:
        raise ValueError(f"{name} needs at least {minimum} [pixel, value] pairs")
    if not np.isfinite(ticks).all():
        raise ValueError(f"{name} contains a non-finite pixel or value")
    if scale not in {"linear", "log"}:
        raise ValueError("scale must be 'linear' or 'log'")
    if scale == "log" and np.any(ticks[:, 1] <= 0):
        raise ValueError(f"{name} on a log axis requires positive data")
    ticks = ticks[np.argsort(ticks[:, 0])]
    if np.any(np.diff(ticks[:, 0]) == 0):
        raise ValueError(f"{name} needs distinct pixel positions")
    return ticks


def _fit_ticks(
    ticks: np.ndarray, scale: str, name: str,
) -> tuple[tuple[float, float], tuple[float, float]]:
    pixels, values = ticks.T
    delta = np.diff(values)
    if not (np.all(delta > 0) or np.all(delta < 0)):
        raise ValueError(f"{name} must be strictly monotone in pixel order")
    if len(ticks) == 2:
        return (float(pixels[0]), float(values[0])), (float(pixels[1]), float(values[1]))
    # Values are printed labels. Fit the uncertain pixel positions as the
    # response, then invert the fit at the outermost marked pixels.
    z = np.log(values) if scale == "log" else values
    centered = z - z.mean()
    slope = float(centered @ (pixels - pixels.mean()) / (centered @ centered))
    if not math.isfinite(slope) or slope == 0:
        raise ValueError(f"Cannot fit {name} at this numeric precision")
    ends = z.mean() + (pixels[[0, -1]] - pixels.mean()) / slope
    if scale == "log":
        ends = np.exp(ends)
    return (float(pixels[0]), float(ends[0])), (float(pixels[-1]), float(ends[1]))


def validate_calibration_options(cal: dict) -> None:
    """Reject typos or conflicting representations in extraction job files."""
    if not isinstance(cal, dict):
        raise ValueError("calibration must be an object")
    allowed_cal = {"x_scale", "y_scale", "x_check_ticks", "y_check_ticks", "max_residual_px"}
    if {"x_ticks", "y_ticks"} & cal.keys():
        allowed_cal.update(("x_ticks", "y_ticks"))
    else:
        allowed_cal.update(AxisCalibration.__dataclass_fields__)
    if extra := cal.keys() - allowed_cal:
        raise ValueError(f"Unknown or conflicting calibration options: {', '.join(sorted(extra))}")


def calibrate_axes(values: dict[str, Any]) -> tuple[AxisCalibration, dict[str, Any]]:
    """Fit marked ticks and test independent check ticks in original pixels."""
    if not isinstance(values, dict):
        raise ValueError("calibration must be an object")
    limit = float(values.get("max_residual_px", 2.0))
    if not math.isfinite(limit) or limit < 0:
        raise ValueError("max_residual_px must be finite and nonnegative")
    scales = {a: str(values.get(f"{a}_scale", "linear")) for a in "xy"}
    ticks = {}
    if "x_ticks" in values or "y_ticks" in values:
        if not {"x_ticks", "y_ticks"} <= values.keys():
            raise ValueError("Supply both x_ticks and y_ticks")
        for a in "xy":
            ticks[a] = _tick_array(values[f"{a}_ticks"], f"{a}_ticks", scales[a], 2)
        axis = AxisCalibration.from_tick_points(
            *_fit_ticks(ticks["x"], scales["x"], "x_ticks"),
            *_fit_ticks(ticks["y"], scales["y"], "y_ticks"),
            x_scale=scales["x"], y_scale=scales["y"],
        )
    else:
        required = AxisCalibration.__dataclass_fields__.keys() - {"x_scale", "y_scale"}
        missing = required - values.keys()
        if missing:
            raise ValueError(f"Missing calibration limits: {', '.join(sorted(missing))}")
        axis = AxisCalibration(**{k: float(values[k]) for k in required},
                               x_scale=scales["x"], y_scale=scales["y"])
        ticks["x"] = np.array([[axis.x_pixel_min, axis.x_data_min], [axis.x_pixel_max, axis.x_data_max]])
        ticks["y"] = np.array([[axis.y_pixel_top, axis.y_data_max], [axis.y_pixel_bottom, axis.y_data_min]])
    diagnostics = {}
    for a in "xy":
        check_key = f"{a}_check_ticks"
        check = (_tick_array(values[check_key], check_key, scales[a], 1)
                 if check_key in values else np.empty((0, 2)))
        if any(np.intersect1d(ticks[a][:, i], check[:, i]).size for i in (0, 1)):
            raise ValueError(f"{check_key} must be independent of fitted ticks")
        pairs = np.vstack([ticks[a], check])
        predicted = (axis.data_to_pixel(pairs[:, 1], axis.y_data_min)[0] if a == "x" else
                     axis.data_to_pixel(axis.x_data_min, pairs[:, 1])[1])
        errors = predicted - pairs[:, 0]
        worst = int(np.argmax(np.abs(errors)))
        maximum = abs(float(errors[worst]))
        if not np.isfinite(errors).all() or maximum > limit + 1e-9:
            px, value = pairs[worst]
            raise ValueError(f"{a} tick {value:g} at {px:g} px has residual {maximum:.3g} px "
                             f"(limit {limit:g} px). Check scale, labels, and pixel positions.")
        lo, hi = ticks[a][[0, -1], 0]
        initial, final = ((axis.x_data_min, axis.x_data_max) if a == "x"
                          else (axis.y_data_max, axis.y_data_min))
        resolution = ({"units_per_pixel": abs(final - initial) / float(hi - lo)}
                      if scales[a] == "linear" else
                      {"factor_per_pixel": math.exp(abs(math.log(final) - math.log(initial)) / (hi - lo))})
        diagnostics[a] = {
            "scale": scales[a], "tick_count": len(ticks[a]), "check_count": len(check),
            "max_residual_px": maximum, "limit_px": limit, **resolution,
            "ticks": [{"pixel": float(p), "value": float(v), "residual_px": float(e),
                       "role": "fit" if i < len(ticks[a]) else "check"}
                      for i, ((p, v), e) in enumerate(zip(pairs, errors))],
        }
    return axis, diagnostics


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
    left, right = sorted((left, right))
    top, bottom = sorted((top, bottom))
    left, right = max(0, left), min(width - 1, right)
    top, bottom = max(0, top), min(height - 1, bottom)
    if right <= left or bottom <= top:
        raise ValueError("roi must describe a non-empty rectangle")
    return left, top, right, bottom


def color_distance_map(
    crop_rgb: np.ndarray,
    target_rgb: Sequence[int],
    color_space: str = "rgb",
) -> np.ndarray:
    """Compute per-pixel color distance in RGB or CIE Lab space."""
    target = np.asarray(target_rgb, dtype=np.float32)
    if target.shape != (3,) or not np.isfinite(target).all() or (target < 0).any() or (target > 255).any():
        raise ValueError("color must contain three finite RGB values in [0, 255]")
    if color_space.lower() == "rgb":
        # Keep scratch space proportional to a single channel and reuse it.
        distance=np.zeros(crop_rgb.shape[:2],dtype=np.float32)
        tmp=np.empty_like(distance)
        for i in range(3):
            np.subtract(crop_rgb[:,:,i],target[i],out=tmp,dtype=np.float32)
            np.square(tmp,out=tmp)
            np.add(distance,tmp,out=distance)
        return np.sqrt(distance,out=distance)
    if color_space.lower() == "lab":
        crop_lab = cv2.cvtColor(crop_rgb.astype(np.uint8,copy=False), cv2.COLOR_RGB2Lab).astype(np.float32)
        t_patch = np.clip(target, 0, 255).astype(np.uint8).reshape(1, 1, 3)
        t_lab = cv2.cvtColor(t_patch, cv2.COLOR_RGB2Lab).astype(np.float32).reshape(1, 1, 3)
        # Scale OpenCV Lab (L:0-255, a/b:0-255 centered at 128) to standard CIE Lab units
        crop_lab-=t_lab
        crop_lab[:, :, 0] *= 100.0 / 255.0
        np.square(crop_lab,out=crop_lab)
        return np.sqrt(np.sum(crop_lab,axis=2))
    raise ValueError("color_space must be 'rgb' or 'lab'")


def detect_plot_box(image_rgb: np.ndarray) -> dict[str, Any]:
    """Detect the primary rectangular plot-axis bounding box in a 2-D chart image.

    Uses morphological line extraction (long horizontal and vertical dark segments)
    to locate the left Y axis, bottom X axis, and optional top/right frame lines.
    Returns ``{"plot_box": [left, top, right, bottom], "confidence": float, "method": str}``.
    """
    height, width = image_rgb.shape[:2]
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    # Dark lines relative to white/light background
    dark = (gray < 170).astype(np.uint8) * 255

    min_h_len = max(25, int(width * 0.25))
    min_v_len = max(25, int(height * 0.25))
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (min_h_len, 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, min_v_len))
    h_lines = cv2.morphologyEx(dark, cv2.MORPH_OPEN, h_kernel)
    v_lines = cv2.morphologyEx(dark, cv2.MORPH_OPEN, v_kernel)

    row_counts = (h_lines > 0).sum(axis=1)
    col_counts = (v_lines > 0).sum(axis=0)

    def _cluster_indices(indices: np.ndarray) -> list[int]:
        if indices.size == 0:
            return []
        groups: list[list[int]] = [[int(indices[0])]]
        for idx in indices[1:]:
            if int(idx) - groups[-1][-1] <= 3:
                groups[-1].append(int(idx))
            else:
                groups.append([int(idx)])
        return [int(round(float(np.median(g)))) for g in groups]

    h_candidates = _cluster_indices(np.flatnonzero(row_counts >= min_h_len))
    v_candidates = _cluster_indices(np.flatnonzero(col_counts >= min_v_len))

    # Filter out outer page frame borders within 2 px of image edges unless nothing else exists
    inner_h = [y for y in h_candidates if 2 < y < height - 3] or h_candidates
    inner_v = [x for x in v_candidates if 2 < x < width - 3] or v_candidates

    # Journal frames run nearly the entire width and height. A faint or
    # clipped fourth side may disappear at some render resolutions. Require
    # three outer edges AND a supported inner frame before ignoring them.
    outer_h={y for y in h_candidates if min(y,height-1-y)<.02*height and row_counts[y]>.93*width}
    outer_v={x for x in v_candidates if min(x,width-1-x)<.02*width and col_counts[x]>.93*height}
    sides=len({y<height/2 for y in outer_h})+len({x<width/2 for x in outer_v})
    if sides>=3:
        inset_h=[y for y in h_candidates if y not in outer_h]
        inset_v=[x for x in v_candidates if x not in outer_v]
        if (len(inset_h)>=2 and len(inset_v)>=2 and
                inset_h[-1]-inset_h[0]>.4*height and inset_v[-1]-inset_v[0]>.4*width
                and min(row_counts[inset_h[0]],row_counts[inset_h[-1]])>.45*width
                and min(col_counts[inset_v[0]],col_counts[inset_v[-1]])>.45*height):
            inner_h,inner_v=inset_h,inset_v

    if not inner_h or not inner_v:
        pad_x = max(1, int(round(width * 0.12)))
        pad_y = max(1, int(round(height * 0.12)))
        return {
            "plot_box": [pad_x, pad_y, width - pad_x, height - pad_y],
            "confidence": 0.1,
            "method": "fallback_margin",
        }

    # Bottom axis: strongest horizontal line in lower half; left axis: strongest vertical line in left half
    bottom_pool = [y for y in inner_h if y >= height * 0.45] or inner_h
    bottom = max(bottom_pool, key=lambda y: (int(row_counts[y]), y))

    left_pool = [x for x in inner_v if x <= width * 0.55] or inner_v
    left = max(left_pool, key=lambda x: (int(col_counts[x]), -x))

    # Top boundary: anchor to top extent of left vertical axis; only use a top frame line near that extent
    # (prevents horizontal bar edges or in-plot legend borders from truncating open L-shaped axes).
    ys_on_left = np.flatnonzero(v_lines[:, max(0, left - 2) : min(width, left + 3)].any(axis=1))
    left_top = int(ys_on_left[0]) if ys_on_left.size else None
    top_tol = max(12, int(round(height * 0.03)))
    top_pool = [
        y
        for y in inner_h
        if y < bottom - height * 0.2
        and int(row_counts[y]) >= int(row_counts[bottom] * 0.65)
        and (left_top is None or y <= left_top + top_tol)
    ]
    if top_pool:
        top = min(top_pool, key=lambda y: (y, -int(row_counts[y])))
    elif left_top is not None:
        top = left_top
    else:
        top = max(0, int(round(height * 0.08)))

    # Right boundary: anchor to rightmost extent of bottom horizontal axis; only use a right frame line
    # near or beyond that extent (prevents tall dark bar edges from truncating open L-shaped axes).
    xs_on_bottom = np.flatnonzero(h_lines[max(0, bottom - 2) : min(height, bottom + 3), :].any(axis=0))
    bottom_right = int(xs_on_bottom[-1]) if xs_on_bottom.size else None
    right_tol = max(12, int(round(width * 0.03)))
    right_pool = [
        x
        for x in inner_v
        if x > left + width * 0.2
        and int(col_counts[x]) >= int(col_counts[left] * 0.65)
        and (bottom_right is None or x >= bottom_right - right_tol)
    ]
    if right_pool:
        right = max(right_pool, key=lambda x: (x, int(col_counts[x])))
    elif bottom_right is not None:
        right = bottom_right
    else:
        right = min(width - 1, int(round(width * 0.92)))

    if right <= left + 10 or bottom <= top + 10:
        pad_x = max(1, int(round(width * 0.12)))
        pad_y = max(1, int(round(height * 0.12)))
        return {
            "plot_box": [pad_x, pad_y, width - pad_x, height - pad_y],
            "confidence": 0.15,
            "method": "fallback_degenerate",
        }

    h_ratio = min(1.0, float(row_counts[bottom]) / max(1.0, float(right - left)))
    v_ratio = min(1.0, float(col_counts[left]) / max(1.0, float(bottom - top)))
    confidence = round(0.5 * (h_ratio + v_ratio), 3)
    return {
        "plot_box": [int(left), int(top), int(right), int(bottom)],
        "confidence": confidence,
        "method": "morphological_axes",
    }


def detect_plot_palette(
    image_rgb: np.ndarray,
    roi: Sequence[float] | None = None,
    max_colors: int = 8,
    include_achromatic_dark: bool = True,
) -> list[dict[str, Any]]:
    """Discover dominant foreground curve/bar/marker colors inside the plot region."""
    height, width = image_rgb.shape[:2]
    left, top, right, bottom = _normalise_roi(roi, width, height)
    # Inset slightly when ROI is large to avoid counting the plot border box
    if right - left > 20 and bottom - top > 20:
        left, top, right, bottom = left + 3, top + 3, right - 3, bottom - 3
    crop = image_rgb[top : bottom + 1, left : right + 1]
    pixels = crop.reshape(-1, 3).astype(np.int16)
    total_px = max(1, pixels.shape[0])

    spread = pixels.max(axis=1) - pixels.min(axis=1)
    brightness = pixels.mean(axis=1)

    # Chromatic foreground pixels
    chrom_mask = (spread >= 30) & (brightness < 245) & (brightness > 15)
    chrom_px = pixels[chrom_mask]

    entries: list[dict[str, Any]] = []
    if chrom_px.shape[0] >= 10:
        # Group nearby 24-unit colors without sorting millions of pixel triples.
        codes=(chrom_px[:,0]//24)*121+(chrom_px[:,1]//24)*11+chrom_px[:,2]//24
        bins=np.bincount(codes,minlength=11**3)
        used=np.flatnonzero(bins)
        counts=bins[used]
        uniq=np.column_stack([used//121,(used//11)%11,used%11])*24+12
        order = np.argsort(-counts)
        merged: list[tuple[np.ndarray, int]] = []
        for idx in order:
            c_bin = uniq[idx].astype(np.float64)
            cnt = int(counts[idx])
            if cnt < max(8, int(total_px * 0.0002)):
                continue
            # Merge bins close in RGB space (distance < 48)
            placed = False
            for m_i, (m_rgb, m_cnt) in enumerate(merged):
                if float(np.linalg.norm(m_rgb - c_bin)) < 48.0:
                    merged[m_i] = ((m_rgb * m_cnt + c_bin * cnt) / (m_cnt + cnt), m_cnt + cnt)
                    placed = True
                    break
            if not placed and len(merged) < max_colors * 3:
                merged.append((c_bin, cnt))

        refined: list[dict[str, Any]] = []
        for center, cnt in sorted(merged, key=lambda x: -x[1]):
            # Refine representative RGB as median of matching pixels
            dists = np.linalg.norm(chrom_px - center, axis=1)
            near = chrom_px[dists <= 40]
            rep = np.median(near, axis=0).round().astype(int).tolist() if near.size else center.round().astype(int).tolist()
            r, g, b = [int(max(0, min(255, v))) for v in rep]
            rep_vec = np.array([r, g, b], dtype=np.float64)
            # Deduplicate antialiasing clusters that converge to the same or nearly identical refined RGB
            dup = False
            for existing in refined:
                ex_vec = np.array(existing["rgb"], dtype=np.float64)
                if float(np.linalg.norm(rep_vec - ex_vec)) < 36.0:
                    existing["pixel_count"] += cnt
                    existing["ratio"] = round(existing["pixel_count"] / total_px, 5)
                    dup = True
                    break
            if not dup:
                refined.append(
                    {
                        "rgb": [r, g, b],
                        "hex": f"#{r:02x}{g:02x}{b:02x}",
                        "pixel_count": cnt,
                        "ratio": round(cnt / total_px, 5),
                        "kind": "chromatic",
                    }
                )
        entries.extend(sorted(refined, key=lambda x: -x["pixel_count"])[: max(1, max_colors - (1 if include_achromatic_dark else 0))])

    if include_achromatic_dark:
        dark_mask = (spread < 30) & (brightness < 90)
        dark_cnt = int(dark_mask.sum())
        if dark_cnt >= max(15, int(total_px * 0.0004)):
            dark_rep = np.median(pixels[dark_mask], axis=0).round().astype(int).tolist()
            r, g, b = [int(max(0, min(255, v))) for v in dark_rep]
            entries.append(
                {
                    "rgb": [r, g, b],
                    "hex": f"#{r:02x}{g:02x}{b:02x}",
                    "pixel_count": dark_cnt,
                    "ratio": round(dark_cnt / total_px, 5),
                    "kind": "dark_achromatic",
                }
            )

        # Distinct gray fills can carry the entire legend. Select only
        # broad, flat interior regions rather than antialiasing or gridlines.
        neutral = ((spread<30)&(brightness>=90)&(brightness<246)).reshape(crop.shape[:2])
        interior=cv2.erode(neutral.astype(np.uint8),np.ones((5,5),np.uint8)).ravel()>0
        if interior.any():
            levels=np.rint(brightness[interior]).astype(np.int16)
            colors=pixels[interior]
            counts=np.bincount(levels,minlength=256)
            minimum=max(24,int(total_px*.002))
            for _ in range(max_colors-len(entries)):
                i=int(counts.argmax())
                if counts[i]<minimum:
                    break
                take=np.abs(levels-i)<=5
                counts[max(0,i-10):i+11]=0
                count=int(take.sum())
                if count>total_px*.5:
                    continue
                rgb=np.median(colors[take],axis=0).round().astype(int).tolist()
                entries.append({"rgb":rgb,"hex":"#%02x%02x%02x"%tuple(rgb),"pixel_count":count,
                                "ratio":round(count/total_px,5),"kind":"gray_fill"})

    return entries[:max_colors]


def extract_curve_pixels(
    image_rgb: np.ndarray,
    color: Sequence[int] | None = None,
    tolerance: float = 70,
    roi: Sequence[float] | None = None,
    min_matches_per_column: int = 1,
    color_space: str = "rgb",
    track_continuity: bool = False,
) -> np.ndarray:
    """Return one representative ``(x_pixel, y_pixel)`` per detected column."""
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    height, width = image_rgb.shape[:2]
    left, top, right, bottom = _normalise_roi(roi, width, height)
    target = color if color is not None else estimate_curve_color(image_rgb)
    crop = image_rgb[top : bottom + 1, left : right + 1]
    distance = color_distance_map(crop, target, color_space=color_space)
    mask = distance <= float(tolerance)

    points: list[tuple[float, float]] = []
    prev_y: float | None = None
    max_jump = max(12.0, mask.shape[0] * 0.18)

    for x_index in range(mask.shape[1]):
        ys = np.flatnonzero(mask[:, x_index])
        if ys.size < min_matches_per_column:
            prev_y = None
            continue
        if not track_continuity or prev_y is None:
            # Group vertical runs and pick the tightest/largest cluster if spread is wide
            y_val = float(np.median(ys))
            if track_continuity and ys[-1] - ys[0] > 10:
                splits = np.where(np.diff(ys) > 3)[0] + 1
                clusters = np.split(ys, splits)
                best = max(clusters, key=lambda c: c.size)
                y_val = float(np.median(best))
        else:
            splits = np.where(np.diff(ys) > 3)[0] + 1
            clusters = np.split(ys, splits)
            medians = [float(np.median(c)) for c in clusters]
            best_y = min(medians, key=lambda m: abs(m - prev_y))
            if abs(best_y - prev_y) > max_jump and len(points) >= 3:
                continue
            y_val = best_y
        prev_y = y_val
        points.append((left + x_index, top + y_val))

    if not points:
        return np.empty((0, 2), dtype=np.float64)
    return np.asarray(points, dtype=np.float64)


def _sample_segments(
    pixel_rows: Sequence[tuple[float, ...]],
    samples: int | None,
    max_gap: int,
    excluded: np.ndarray | None,
) -> list[np.ndarray]:
    """Sample a common X grid only inside supported runs, in original image coordinates.

    Rows contain X followed by one or more Y coordinates. Missing columns split
    a run unless the caller explicitly allows short gaps. Never interpolate
    over an exclusion rectangle intersecting the trace or ribbon.
    """
    if samples is not None and samples < 2:
        raise ValueError("samples must be at least 2")
    if not len(pixel_rows):
        return []
    rows = np.asarray(pixel_rows, dtype=np.float64)
    gaps = np.diff(rows[:, 0]) - 1
    breaks = gaps > max_gap
    if excluded is not None and max_gap:
        for i in np.flatnonzero((gaps > 0) & ~breaks):
            x0, x1 = int(rows[i, 0]), int(rows[i + 1, 0])
            ys = rows[i : i + 2, 1:]
            breaks[i] = excluded[math.floor(ys.min()) : math.ceil(ys.max()) + 1, x0 + 1 : x1].any()

    segments = np.split(rows, np.flatnonzero(breaks) + 1)
    if samples is None or len(rows) < 2:
        return segments
    grid = np.linspace(rows[0, 0], rows[-1, 0], int(samples))
    sampled = []
    for segment in segments:
        start = grid.searchsorted(segment[0, 0])
        end = grid.searchsorted(segment[-1, 0], side="right")
        xs = grid[start:end]
        if xs.size:
            ys = [np.interp(xs, segment[:, 0], col) for col in segment[:, 1:].T]
            sampled.append(np.column_stack([xs, *ys]))
    return sampled


def extract_curve_points(
    image_rgb: np.ndarray,
    calibration: AxisCalibration,
    color: Sequence[int] | None = None,
    tolerance: float = 70,
    roi: Sequence[float] | None = None,
    samples: int | None = 200,
    color_space: str = "rgb",
    track_continuity: bool = False,
    *,
    max_gap: int = 0,
) -> list[dict[str, float]]:
    """Return X/Y rows, adding a segment ID for disconnected runs.

    The common sampling grid skips missing pixels. Only a positive max_gap
    explicitly authorizes interpolation through that many missing columns.
    """
    if type(max_gap) is not int or max_gap < 0:
        raise ValueError("max_gap must be a nonnegative integer")
    if samples is not None and (type(samples) is not int or samples < 2):
        raise ValueError("samples must be null or an integer >= 2")
    pixels = extract_curve_pixels(
        image_rgb,
        color=color,
        tolerance=tolerance,
        roi=roi,
        color_space=color_space,
        track_continuity=track_continuity,
    )
    segments = _sample_segments(pixels, samples, max_gap, None)
    points = []
    for index, segment in enumerate(segments, 1):
        xs, ys = calibration.pixel_to_data(segment[:, 0], segment[:, 1])
        for x, y in zip(xs, ys):
            if not (math.isfinite(x) and math.isfinite(y)):
                raise ValueError("Curve values outside the finite numeric range")
            item = {"x": float(x), "y": float(y)}
            if len(segments) > 1:
                item["segment_id"] = index
            points.append(item)
    return points


def write_points_csv(points: Iterable[dict[str, float]], output_path: str | Path) -> Path:
    rows = list(points)
    if any(row.keys() - {"x", "y", "segment_id"} for row in rows):
        raise ValueError("Use write_records_csv for additional columns")
    names = ["x", "y"]
    if any("segment_id" in row for row in rows):
        names.append("segment_id")
    return write_records_csv(rows, output_path, fieldnames=names)


def write_records_csv(
    records: Sequence[dict[str, Any]],
    output_path: str | Path,
    fieldnames: Sequence[str] | None = None,
) -> Path:
    """Write arbitrary tabular extraction records (curves, bars, scatters, tables) to CSV."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(records)
    if fieldnames is None:
        keys: list[str] = []
        for row in rows:
            for k in row.keys():
                if k not in keys:
                    keys.append(k)
        fieldnames = keys or ["x", "y"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_points_json(points: Iterable[dict[str, Any]], output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(points), ensure_ascii=False, indent=2), encoding="utf-8")
    return path
