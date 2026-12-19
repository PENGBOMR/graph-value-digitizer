"""Extract selectable PDF cell labels independently from the color underneath them."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

import numpy as np

from .core import write_records_csv
from .grid import Grid, cell_info, grid_overlay, labels, locate_cell, manual_grid, missing_cells
from .vector_geometry import ink, rect_of, subpaths, within


def _cluster(centers, tol):
    clusters = []
    for value in sorted(centers):
        if not clusters or value - clusters[-1][0] > tol:
            clusters.append([value])
        else:
            clusters[-1].append(value)
    return [float(np.median(cluster)) for cluster in clusters]


def _tile_grid(drawings, panel, config):
    rects = []
    bounds = panel.page_box(config["roi"]) if "roi" in config else tuple(panel.clip)
    for d in drawings:
        if ink(d) is None and ink(d, True) is None:
            continue
        for kind, points in subpaths(d):
            if kind != "line" or len(points) not in (4, 5):
                continue
            if len(points) == 4 and ink(d) is None and not d.get("closePath"):
                continue
            l, t, r, b = rect_of(points)
            if (
                min(r - l, b - t) < 2
                or not within(((l + r) / 2, (t + b) / 2), bounds)
                or r - l > 0.7 * panel.clip.width
                or b - t > 0.7 * panel.clip.height
            ):
                continue
            if any(
                min(abs(x - l), abs(x - r)) > 0.03 or min(abs(y - t), abs(y - b)) > 0.03 for x, y in points
            ):
                continue
            rects.append((l, t, r, b))
    if len(rects) < 3:
        raise ValueError(
            "No repeated PDF tiles. Supply grid_rect and shape or explicit centers for text-only cells."
        )
    # Use the modal cell size, allowing for nonidentical printing widths
    # across neighboring blocks, hairline outlines and repeated fills.
    width, height = Counter((round(r - l), round(b - t)) for l, t, r, b in rects).most_common(1)[0][0]
    selected = [
        (l, t, r, b)
        for l, t, r, b in rects
        if abs(r - l - width) <= max(0.65, width * 0.18) and abs(b - t - height) <= max(0.65, height * 0.18)
    ]
    xs = _cluster([(l + r) / 2 for l, t, r, b in selected], width * 0.18)
    ys = _cluster([(t + b) / 2 for l, t, r, b in selected], height * 0.18)
    if len(xs) < 2 or len(ys) < 2:
        raise ValueError("Expected multiple aligned rows and columns. Supply the grid manually.")
    if len(xs) * len(ys) > 4 * len(selected):
        raise ValueError("Sparse rectangular shapes. Supply the grid manually.")
    widths = [
        float(np.median([r - l for l, t, r, b in selected if abs((l + r) / 2 - x) < width * 0.2])) for x in xs
    ]
    heights = [
        float(np.median([b - t for l, t, r, b in selected if abs((t + b) / 2 - y) < height * 0.2]))
        for y in ys
    ]
    if min(np.diff(xs)) < 0.7 * width or min(np.diff(ys)) < 0.7 * height:
        raise ValueError("Overlapping cell grids. Crop one matrix at a time.")
    grid = Grid(
        [panel.to_pixels(0, y)[1] for y in ys],
        [panel.to_pixels(x, 0)[0] for x in xs],
        [v * panel.scale for v in heights],
        [v * panel.scale for v in widths],
    )
    grid.validate(panel.size, config.get("shape"))
    return grid


def _pdf_words(page, panel):
    words = []
    for l, t, r, b, word, *_ in page.get_text("words", clip=panel.clip):
        x0, y0 = panel.to_pixels(l, t)
        x1, y1 = panel.to_pixels(r, b)
        words.append((x0, x1, (x0 + x1) / 2, (y0 + y1) / 2, word))
    return words


def _header_line(grid, words, top, bottom):
    """Choose one coherent header line. Nearby legend ticks are not column labels."""
    candidates = []
    empty = [None] * len(grid.columns)
    for edge, height, above in ((top, grid.heights[0], True), (bottom, grid.heights[-1], False)):
        side = [token for token in words if (token[0] < top) == above]
        for center in _cluster([y for y, *_ in side], height * 0.16):
            headings = [[] for _ in grid.columns]
            for y, j, x, text in side:
                if abs(y - center) <= height * 0.16:
                    headings[j].append((x, text))
            line = [" ".join(t for _, t in sorted(group)) or None for group in headings]
            coverage = sum(v is not None for v in line)
            candidates.append((coverage, abs(edge - center), above, line))
    if not candidates:
        return empty
    # Never mix two sides. Distinct and equally complete sets of headings
    # need confirmation instead of an arbitrary preference for either side.
    best = max(item[0] for item in candidates)
    eligible = [c for c in candidates if c[0] == best]
    closest = min(eligible, key=lambda c: c[1])
    if any(c[2] != closest[2] and c[3] != closest[3] for c in eligible):
        return empty
    return closest[3]


def _cell_words(grid, words):
    rows = [[] for _ in grid.rows]
    columns = []
    cells = {}
    left, top, *_ = grid.rect(0, 0)
    *_, bottom = grid.rect(len(rows) - 1, len(columns) - 1)
    ys, xs = np.asarray(grid.rows), np.asarray(grid.columns)
    for x0, x1, x, y, text in words:
        i = int(abs(ys - y).argmin())
        j = int(abs(xs - x).argmin())
        in_row = abs(y - ys[i]) <= grid.heights[i] / 2
        in_col = abs(x - xs[j]) <= grid.widths[j] / 2
        if in_row and in_col:
            cells.setdefault((i, j), []).append((x0, y, text))
        elif in_row and x1 <= left + 1 and left - x1 < grid.widths[0] * 3:
            rows[i].append((x0, text))
        elif in_col and (
            bottom < y < bottom + grid.heights[-1] * 1.25 or top - grid.heights[0] * 1.25 < y < top
        ):
            columns.append((y, j, x0, text))
    names = [" ".join(text for x, text in sorted(row)) or None for row in rows]
    return cells, names, _header_line(grid, columns, top, bottom)


def _parse_cell(tokens, parse_number, decimal):
    text = " ".join(item[2] for item in sorted(tokens, key=lambda w: w[0])).strip()
    marker = re.search(r"([*∗†‡](?:\s*[*∗†‡])*)\s*$", text)
    symbols = "".join(marker.group(1).split()) if marker else ""
    value_text = text[: marker.start()].strip() if marker else text
    unit = "%" if value_text.endswith("%") else ""
    # Keep comparators, multiple values, units and other unparsed text in
    # the source column. Never coerce a missing value or '<0.1' to zero.
    raw = value_text.replace("−", "-").replace("–", "-")
    if decimal == ",":
        raw = raw.replace(",", ".") if "." not in raw else ""
    elif "," in raw:
        raw = ""  # Ambiguous grouping vs decimal separator in a narrow cell.
    raw = re.sub(r"^([+-])\s+(?=\d)", r"\1", raw)
    number = parse_number(raw) if raw else None
    if number == 0 and re.search(r"[1-9]", re.split(r"[eE×x·]", raw, maxsplit=1)[0]):
        # A printed nonzero mantissa must not become a zero by underflow.
        number = None
    return dict(printed_value=number, printed_unit=unit, annotation=symbols, printed_text=text)


def read_matrix(page, panel, drawings, config, parse_number, output_csv, verify_image, original_image):
    allowed = {
        "row_labels",
        "column_labels",
        "column_groups",
        "missing_cells",
        "shape",
        "image_size",
        "row_centers",
        "column_centers",
        "grid_rect",
        "roi",
        "decimal_separator",
        "expected_count",
        "metadata",
    }
    extra = config.keys() - allowed
    if extra:
        raise ValueError(f"Unsupported matrix keys: {', '.join(sorted(extra))}")
    decimal = config.get("decimal_separator", ".")
    if decimal not in (".", ","):
        raise ValueError("decimal_separator must be . or ,")
    if "image_size" in config and config["image_size"] != panel.size:
        raise ValueError(f"image_size must match the PDF crop {panel.size}")
    explicit = bool({"grid_rect", "row_centers", "column_centers"} & config.keys())
    if explicit and "roi" in config:
        raise ValueError("Use roi only for automatic PDF tile discovery")
    grid = manual_grid(config, panel.size) if explicit else _tile_grid(drawings, panel, config)
    cells, rows, headers = _cell_words(grid, _pdf_words(page, panel))
    names = labels(config, grid, row_defaults=rows, column_defaults=headers)
    missing = missing_cells(config, grid)
    image = panel.image(page, original_image)
    records = []
    warnings = []
    for i in range(len(grid.rows)):
        for j in range(len(grid.columns)):
            row = cell_info(grid, i, j, names)
            parsed = _parse_cell(cells.get((i, j), []), parse_number, decimal)
            row.update(parsed)
            text = row["printed_text"]
            value = row["printed_value"]
            if (i, j) in missing:
                status = (
                    "missing"
                    if text.strip().casefold() in ("", "-", "—", "–", "na", "n/a", "nan", "−")
                    else "conflict"
                )
            elif value is not None:
                status = "read"
            else:
                status = "blank" if not text else "ambiguous"
            if status == "conflict":
                row["printed_value"] = None
            row["status"] = status
            row.update(locate_cell(grid, i, j))
            records.append(row)
    counts = Counter(row["status"] for row in records)
    unresolved = len(records) - counts["read"] - counts["missing"]
    if unresolved:
        warnings.append(
            f"{unresolved} blank, conflicting or ambiguous cell(s). Verify raw text and missing_cells."
        )
    if None in names[0] or None in names[1]:
        warnings.append(
            "Some row or column labels are unresolved. Check grid indices or supply explicit labels."
        )
    repeated = len(set(zip(names[1], names[2]))) < len(names[1])
    if repeated:
        warnings.append("Repeated column names. Use column_groups or keep numeric column indices.")
    expected = config.get("expected_count", len(records))
    if expected != len(records):
        warnings.append(f"Expected {expected} cells, found {len(records)}.")
    csv_path, overlay = None, None
    if output_csv:
        csv_path = str(write_records_csv(records, output_csv).resolve())
    if verify_image:
        grid_overlay(image, grid, records, Path(verify_image))
        overlay = str(Path(verify_image).resolve())
    return {
        "success": not unresolved and counts["read"] > 0 and len(records) == expected,
        "chart_type": "matrix",
        "is_vector": True,
        "review_required": True,
        "page": page.number + 1,
        "pdf_path": str(Path(page.parent.name).resolve()),
        "image_size": panel.size,
        "rect_pts": list(panel.clip),
        "dpi": panel.dpi,
        "grid_source": "manual" if explicit else "pdf_tiles",
        "shape": grid.shape,
        "cell_bounds": grid.bounds(),
        "record_count": len(records),
        "read_count": counts["read"],
        "status_counts": dict(counts),
        "records": records,
        "metadata": config.get("metadata", {}),
        "warnings": warnings,
        "output_csv": csv_path,
        "verify_image": overlay,
    }
