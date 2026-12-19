"""Generate a portable, local review workspace with no third-party assets."""

from __future__ import annotations

import csv
import hashlib
from html import escape
from importlib import resources
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .core import AxisCalibration
from .receipts import ASSETS, digest


def _csv_rows(path: Path, result: dict) -> tuple[list[str], list[list[Any]]]:
    if not path.is_file():
        return [], []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        fields = next(reader, [])
        values = list(reader)
    records = _records(result)
    if len(records) != len(values) or any(len(r) != len(fields) for r in values):
        raise ValueError("CSV and JSON row counts or column widths differ")
    # Restore genuine numbers from JSON. Keep printed identifiers like 001 as text.
    for row, record in zip(values, records):
        for i, key in enumerate(fields):
            v = record.get(key)
            if type(v) in (int, float) and str(v) == row[i]:
                row[i] = v
    return fields, values


def _records(result: dict) -> list[dict]:
    if "records" in result:
        return result["records"]
    return result.get("bars", []) + result.get("curves", [])


def _locations(result: dict) -> list:
    """Image coordinates in CSV order. Omit a location rather than guess it."""
    if result.get("chart_type") in {"matrix", "heatmap"}:
        return [[round(r["x_pixel"], 3), round(r["y_pixel"], 3)] for r in _records(result)]
    if not result.get("calibration"):
        return []
    axis = AxisCalibration.from_dict(result["calibration"])
    points = []
    scale = result.get("dpi", 72) / 72
    raw_origin = result.get("render_origin", [0, 0])
    for r in _records(result):
        x = y = None
        if "x_pixel" in r and "y_pixel" in r:
            x, y = r["x_pixel"], r["y_pixel"]
        elif "tip_pixel" in r and "center_pixel" in r:
            x, y = r["center_pixel"], r["tip_pixel"]
            if r.get("orientation") == "horizontal" or ("y" in r and "x" not in r):
                x, y = y, x
        elif "median" in r and "center_pt" in r:
            if r["orientation"] == "vertical":
                x = r["center_pt"] * scale - raw_origin[0]
                _, y = axis.data_to_pixel(axis.x_data_min, r["median"])
            else:
                y = r["center_pt"] * scale - raw_origin[1]
                x, _ = axis.data_to_pixel(r["median"], axis.y_data_min)
        elif "x" in r and "y" in r:
            x, y = axis.data_to_pixel(r["x"], r["y"])
        elif "y_high" in r and "x" in r:
            position = r.get("y_mid") if r.get("mid_source") == "line" else None
            x, y = axis.data_to_pixel(r["x"], r["y_high"] if position is None else position)
        if x is None or y is None or not np.isfinite([x, y]).all():
            points.append(None)
        else:
            points.append([round(float(x), 3), round(float(y), 3)])
    return points


def review_panel(folder: Path, item: dict, result: dict) -> dict:
    """Only use fixed, generated filenames in links and image sources."""
    original = folder / "panel.png"
    overlay = folder / "verify.png"
    table = folder / "data.csv"
    discarded = "record_count" not in result
    fields,values=([],[]) if discarded else _csv_rows(table,result)
    if discarded:
        item["has_data"]=item["has_overlay"]=False
    if not discarded and original.is_file() and overlay.is_file():
        with Image.open(original) as src, Image.open(overlay) as check:
            if src.size != check.size:
                raise ValueError("Original and overlay image dimensions differ")
    job = result.get("job", {})
    assets = {
        name: digest(folder / name)
        for name in ASSETS
        if (folder / name).is_file()
    }
    return {
        **item,
        "source": Path(item["source"]).name,
        "type": result.get("chart_type") or job.get("type"),
        "vector": bool(result.get("is_vector")),
        "page": job.get("page"),
        "metadata": result.get("metadata", {}),
        "has_original": original.is_file(),
        "calibration": result.get("calibration"),
        "grid": result.get("shape"),
        "cell_bounds": result.get("cell_bounds"),
        "colorbar": result.get("colorbar"),
        "status_counts": result.get("status_counts"),
        "numeric": result.get("numeric_axes", {"x": True, "y": True}),
        "coverage": result.get("x_coverage", {}),
        "columns": fields,
        "rows": values,
        "points": _locations(result) if values else [],
        "assets": assets,
        "source_sha256": result.get("source_sha256"),
    }


def _fallback(panels: list[dict]) -> str:
    blocks = []
    for item in panels:
        base = item["folder"]
        links = [f'<a href="{base}/result.json">JSON</a>']
        if item["has_data"]:
            links.append(f'<a href="{base}/data.csv">CSV</a>')
        if item["has_overlay"]:
            links.append(f'<a href="{base}/verify.png">Overlay</a>')
        issues = "".join(f"<li>{escape(str(w))}</li>" for w in item["warnings"])
        blocks.append(f"<section><h2>{escape(item['id'])}</h2>{' · '.join(links)}<ul>{issues}</ul></section>")
    return "".join(blocks)


def build_review(root: Path, summary: dict, panels: list[dict]) -> None:
    """Render an offline HTML page. Content from the job stays inert JSON."""
    template = resources.files("graph_digitizer").joinpath("review")
    html = template.joinpath("page.html").read_text(encoding="utf-8")
    js = template.joinpath("app.js").read_text(encoding="utf-8")
    css = template.joinpath("style.css").read_text(encoding="utf-8")
    identity = json.dumps([(p["id"], p["assets"]) for p in panels], sort_keys=True, separators=(",", ":"))
    summary["review_id"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    data = {"review_id": summary["review_id"], "version": summary["version"], "panels": panels}
    packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    packed = packed.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    html = html.replace("/*STYLE*/", css).replace("/*APP*/", js)
    html = html.replace("<!--STATIC-->", _fallback(panels)).replace("__REVIEW_DATA__", packed, 1)
    (root / "review.html").write_text(html, encoding="utf-8", newline="\n")
