"""Shared row/column coordinates for labelled tables of plotted cells."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Grid:
    """Centers in original crop pixels. Order is top to bottom and left to right."""

    rows: list[float]
    columns: list[float]
    heights: list[float]
    widths: list[float]

    @property
    def shape(self):
        return [len(self.rows), len(self.columns)]

    def rect(self, i, j):
        x, y = self.columns[j], self.rows[i]
        w, h = self.widths[j] / 2, self.heights[i] / 2
        return x - w, y - h, x + w, y + h

    def bounds(self):
        """Compact hit regions for the offline reviewer, in source crop pixels."""

        def limits(positions, widths):
            return [[round(v - w / 2, 3), round(v + w / 2, 3)] for v, w in zip(positions, widths)]

        return {"rows": limits(self.rows, self.heights), "columns": limits(self.columns, self.widths)}

    def validate(self, size, shape):
        if shape is not None and (
            not isinstance(shape, list) or len(shape) != 2 or not all(type(n) is int and n > 0 for n in shape)
        ):
            raise ValueError("shape must be [row_count, column_count]")
        if shape is not None and shape != self.shape:
            raise ValueError(f"Detected {self.shape} cells, expected shape {shape}. Check the grid.")
        for positions, widths, limit in (
            (self.rows, self.heights, size[1]),
            (self.columns, self.widths, size[0]),
        ):
            if (
                not positions
                or not all(type(v) in (int, float) and 0 <= v < limit for v in positions)
                or any(b - a < 1 for a, b in zip(positions, positions[1:]))
            ):
                raise ValueError("Cell centers must increase in image order and lie inside the image")
            if not all(math.isfinite(w) and w >= 2 for w in widths):
                raise ValueError("Grid cells must span at least two pixels")
        if len(self.rows) * len(self.columns) > size[0] * size[1] // 4:
            raise ValueError("Grid is denser than the original pixels")


def manual_grid(config, size):
    if config.get("image_size") != size or not all(type(v) is int for v in config["image_size"]):
        raise ValueError(f"image_size must match the input {size}. Check the crop and DPI.")
    if "grid_rect" in config:
        if "row_centers" in config or "column_centers" in config:
            raise ValueError("Either provide grid_rect or explicit centers")
        shape = config.get("shape")
        if not isinstance(shape, list) or len(shape) != 2 or not all(type(n) is int and n > 0 for n in shape):
            raise ValueError("grid_rect requires shape [rows,columns]")
        r, c = shape
        rect = config["grid_rect"]
        if not isinstance(rect, list) or len(rect) != 4 or not all(type(v) in (int, float) for v in rect):
            raise ValueError("grid_rect must contain [left,top,right,bottom] in crop pixels")
        l, t, right, bottom = rect
        if not (0 <= l < right <= size[0] and 0 <= t < bottom <= size[1]):
            raise ValueError("grid_rect must be inside the image, excluding labels and color bar")
        w, h = (right - l) / c, (bottom - t) / r
        if min(w, h) < 2:
            raise ValueError("Cell dimensions must be at least two pixels")
        grid = Grid(
            [t + (i + 0.5) * h for i in range(r)], [l + (i + 0.5) * w for i in range(c)], [h] * r, [w] * c
        )
    else:

        def extent(items):
            if not isinstance(items, list) or not items:
                raise ValueError("Supply nonempty row_centers and column_centers")
            if not all(type(v) in (int, float) and math.isfinite(v) for v in items):
                raise ValueError("Use finite numeric cell centers")
            if len(items) == 1:
                return [5.0]
            steps = np.diff(np.asarray(items, dtype=float))
            return np.minimum(np.r_[steps[0], steps], np.r_[steps, steps[-1]]).tolist()

        ys, xs = config.get("row_centers"), config.get("column_centers")
        grid = Grid(ys, xs, extent(ys), extent(xs))
    grid.validate(size, config.get("shape"))
    return grid


def labels(config, grid, *, row_defaults=None, column_defaults=None):
    def get(key, count, defaults=None):
        if key not in config:
            return defaults if defaults is not None else [None] * count
        items = config[key]
        if (
            not isinstance(items, list)
            or len(items) != count
            or not all(isinstance(v, str) and v.strip() for v in items)
        ):
            raise ValueError(f"{key} must contain {count} nonempty labels in image order")
        return items

    r, c = grid.shape
    return (
        get("row_labels", r, row_defaults),
        get("column_labels", c, column_defaults),
        get("column_groups", c),
    )


def missing_cells(cfg, grid):
    cells = set()
    values = cfg.get("missing_cells", [])
    if not isinstance(values, list):
        raise ValueError("missing_cells must be a list of [row, column] pairs")
    for pair in values:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(type(n) is int for n in pair)
            or not 1 <= pair[0] <= len(grid.rows)
            or not 1 <= pair[1] <= len(grid.columns)
        ):
            raise ValueError("Use one-based missing_cells positions inside the grid")
        cells.add((pair[0] - 1, pair[1] - 1))
    return cells


def cell_info(grid, i, j, names):
    rows, cols, groups = names
    return {
        "row_index": i + 1,
        "column_index": j + 1,
        "row_label": rows[i],
        "column_label": cols[j],
        "column_group": groups[j],
    }


def locate_cell(grid, i, j):
    return {"x_pixel": grid.columns[j], "y_pixel": grid.rows[i]}


def grid_overlay(image, grid, records, output, scale_ticks=None):
    img = Image.fromarray(image)
    draw = ImageDraw.Draw(img)
    for row in records:
        i, j = row["row_index"] - 1, row["column_index"] - 1
        l, t, r, b = grid.rect(i, j)
        pad = min(3.0, (r - l) * 0.12, (b - t) * 0.12)
        color = {"read": (0, 145, 109), "missing": (115, 120, 126)}.get(row["status"], (226, 77, 28))
        draw.rectangle((l + pad, t + pad, r - pad, b - pad), outline=color, width=1)
        if min(r - l, b - t) > 15:
            draw.rectangle((l + pad, t + pad, l + pad + 3, t + pad + 3), fill=color)
    for x, y, _ in scale_ticks or ():
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), outline=(17, 25, 27), width=2)
        draw.ellipse((x - 2, y - 2, x + 2, y + 2), outline=(255, 255, 255))
    output.parent.mkdir(parents=True, exist_ok=True)
    img.save(output)
