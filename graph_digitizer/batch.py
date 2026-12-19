"""Repeatable local panel jobs with isolated failures and an offline review index."""

from __future__ import annotations

import hashlib
from html import escape
import json
from pathlib import Path
from typing import Any

from . import __version__
from .jobs import run_chart
from .pdf_extract import crop_pdf_region, extract_pdf_vector_plot


def _save(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _panel(job: dict, source: Path, folder: Path) -> dict:
    extra = job.keys() - {"id", "source", "type", "config", "page", "rect", "dpi", "metadata"}
    if extra:
        raise ValueError(f"Unknown panel keys: {', '.join(sorted(extra))}")
    kind = job["type"]
    config = job.get("config", {})
    if not isinstance(config, dict) or not isinstance(job.get("metadata", {}), dict):
        raise ValueError("config and metadata must be objects")
    if {"output_csv", "verify_image"} & config.keys():
        raise ValueError("Omit output paths in batch configs. Files go inside the panel folder.")
    with source.open("rb") as f:
        fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
    out = {"output_csv": folder / "data.csv", "verify_image": folder / "verify.png"}
    image = source
    crop = None
    if source.suffix.lower() == ".pdf":
        page = job.get("page")
        rect = job.get("rect", [0, 0, 1, 1])
        dpi = job.get("dpi", 250 if kind == "pdf-vector" else 350)
        if type(page) is not int or page < 1 or type(dpi) is not int or dpi <= 0:
            raise ValueError("PDF jobs require a one-based page and a positive integer dpi")
        if (len(rect) != 4 or not all(0 <= v <= 1 for v in rect)
                or rect[0] >= rect[2] or rect[1] >= rect[3]):
            raise ValueError("Use an ordered, normalized PDF rect [left, top, right, bottom]")
        if kind != "pdf-vector":
            image = folder / "panel.png"
            crop = crop_pdf_region(source, page, rect, image, dpi=dpi, make_calibration_view=False)
    elif kind == "pdf-vector" or {"page", "rect", "dpi"} & job.keys():
        raise ValueError("pdf-vector, page, rect and dpi require a PDF source")
    if kind == "pdf-vector":
        options = dict(config)
        mode = options.pop("chart_type","auto")
        result = extract_pdf_vector_plot(source, page, rect_norm=rect, dpi=dpi, chart_type=mode,
                                         config=options, original_image=folder/"panel.png", **out)
        result.setdefault("record_count",0)
        result.setdefault("warnings", result.get("axis_diagnostics", {}).get("warnings", []))
    else:
        result = run_chart(image, kind, config, **out)
        if crop:
            result["crop"] = crop
    result.update(source_sha256=fingerprint, job=job, version=__version__, review_required=True,
                  metadata={**config.get("metadata", {}), **job.get("metadata", {})})
    return result


def _review_index(summary: dict) -> str:
    panels = []
    for item in summary["panels"]:
        folder = item["folder"]
        links = [f'<a href="{folder}/result.json">JSON</a>']
        if item["has_data"]:
            links.append(f'<a href="{folder}/data.csv">CSV</a>')
        image = ""
        if item["has_overlay"]:
            image = (f'<a href="{folder}/verify.png"><img loading="lazy" src="{folder}/verify.png" '
                     f'alt="Verification overlay"></a>')
        issues = "".join(f"<li>{escape(str(w))}</li>" for w in item["warnings"])
        state = "Review" if item["success"] else "Incomplete"
        panels.append(
            f'<section><h2>{escape(item["id"])} <small>{state}</small></h2>'
            f'<p>{escape(item["source"])} · {item["record_count"]} rows · {" · ".join(links)}</p>'
            f'<ul>{issues}</ul>{image}</section>'
        )
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Digitization review</title><style>
body{font:16px/1.5 system-ui;color:#153243;background:#f5f7fb;margin:4% auto;padding:0 4%;max-width:1100px}
section{background:white;padding:1rem 1.6rem;margin:1.2rem 0;border:1px solid #d7e1e8;border-radius:10px}
small{color:#a0490d;font-size:1rem}img{max-width:100%;height:auto}a{color:#006476}
h2,p,li{overflow-wrap:anywhere}li{color:#823e12}</style><main><h1>Digitization review</h1>
<p>Check ticks, units, legends, masks and every overlay against the original.
Incomplete panels may contain partial measurements.</p>""" + "".join(panels) + "</main></html>"


def run_batch(manifest: str | Path, output_dir: str | Path) -> dict[str, Any]:
    """Resolve inputs from the manifest directory. Never derive output paths from user labels."""
    path = Path(manifest).resolve()
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(spec, dict) or spec.keys() - {"version", "jobs"} or spec.get("version") != 1:
        raise ValueError("Expected a version 1 manifest containing jobs")
    jobs = spec.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("jobs must be a nonempty array")
    seen = set()
    for job in jobs:
        if not isinstance(job, dict) or not all(isinstance(job.get(k), str) and job[k].strip()
                                                for k in ("id", "source", "type")):
            raise ValueError("Each job needs id, source and type strings")
        if job["id"] in seen:
            raise ValueError(f"Duplicate panel id {job['id']!r}")
        seen.add(job["id"])
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Batch output folder must be new or empty")
    _save(root / "manifest.json", spec)
    panels = []
    for number, job in enumerate(jobs, 1):
        folder = root / f"panel-{number:04d}"
        folder.mkdir()
        try:
            source = (path.parent / job["source"]).resolve()
            result = _panel(job, source, folder)
            _save(folder / "result.json", result)
        except Exception as exc:
            # Each panel is independent. Never turn a missing panel into zero-valued data.
            result = {"success": False, "job": job, "version": __version__,
                      "reason": f"{type(exc).__name__}: {exc}"}
            _save(folder / "result.json", result)
        messages = list(result.get("warnings", []))
        if result.get("reason"):
            messages.insert(0, result["reason"])
        panels.append({"id": job["id"], "source": job["source"], "folder": folder.name,
                       "success": result["success"], "record_count": result.get("record_count", 0),
                       "warnings": messages, "has_data": (folder / "data.csv").is_file(),
                       "has_overlay": (folder / "verify.png").is_file()})
    failed = sum(not p["success"] for p in panels)
    summary = {"version": __version__, "manifest": str(path), "panel_count": len(jobs),
               "success": not failed, "incomplete_count": failed, "review_required": True,
               "review_index": str(root / "review.html"), "panels": panels}
    _save(root / "summary.json", summary)
    (root / "review.html").write_text(_review_index(summary), encoding="utf-8")
    return summary
