"""Repeatable local panel jobs with isolated failures and an offline review index."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import __version__
from .jobs import run_chart
from .receipts import (
    InputFiles,
    identity,
    inventory,
    load_json,
    panel_receipt,
    previous_panels,
    reuse_panel,
    runtime,
)
from .review_page import build_review, review_panel
from .pdf_extract import crop_pdf_region, extract_pdf_vector_plot


def _save(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _panel(job: dict, source: Path, folder: Path, fingerprint: str) -> dict:
    extra = job.keys() - {"id", "source", "type", "config", "page", "rect", "dpi", "metadata"}
    if extra:
        raise ValueError(f"Unknown panel keys: {', '.join(sorted(extra))}")
    kind = job["type"]
    config = job.get("config", {})
    if not isinstance(config, dict) or not isinstance(job.get("metadata", {}), dict):
        raise ValueError("config and metadata must be objects")
    if {"output_csv", "verify_image"} & config.keys():
        raise ValueError("Omit output paths in batch configs. Files go inside the panel folder.")
    out = {"output_csv": folder / "data.csv", "verify_image": folder / "verify.png"}
    image = source
    crop = None
    if source.suffix.lower() == ".pdf":
        page = job.get("page")
        rect = job.get("rect", [0, 0, 1, 1])
        dpi = job.get("dpi", 250 if kind == "pdf-vector" else 350)
        if type(page) is not int or page < 1 or type(dpi) is not int or dpi <= 0:
            raise ValueError("PDF jobs require a one-based page and a positive integer dpi")
        if len(rect) != 4 or not all(0 <= v <= 1 for v in rect) or rect[0] >= rect[2] or rect[1] >= rect[3]:
            raise ValueError("Use an ordered, normalized PDF rect [left, top, right, bottom]")
        if kind != "pdf-vector":
            image = folder / "panel.png"
            crop = crop_pdf_region(source, page, rect, image, dpi=dpi, make_calibration_view=False)
    elif kind == "pdf-vector" or {"page", "rect", "dpi"} & job.keys():
        raise ValueError("pdf-vector, page, rect and dpi require a PDF source")
    if kind == "pdf-vector":
        options = dict(config)
        mode = options.pop("chart_type", "auto")
        result = extract_pdf_vector_plot(
            source,
            page,
            rect_norm=rect,
            dpi=dpi,
            chart_type=mode,
            config=options,
            original_image=folder / "panel.png",
            **out,
        )
        result.setdefault("record_count", 0)
        result.setdefault("warnings", result.get("axis_diagnostics", {}).get("warnings", []))
    else:
        result = run_chart(image, kind, config, original_image=None if crop else folder / "panel.png", **out)
        if crop:
            result["crop"] = crop
    result.update(
        source_sha256=fingerprint,
        job=job,
        version=__version__,
        review_required=True,
        metadata={**config.get("metadata", {}), **job.get("metadata", {})},
    )
    return result


def run_batch(
    manifest: str | Path, output_dir: str | Path, *, reuse_from: str | Path | None = None
) -> dict[str, Any]:
    """Resolve inputs from the manifest directory. Never derive output paths from user labels."""
    path = Path(manifest).resolve()
    spec = load_json(path)
    if not isinstance(spec, dict) or spec.keys() - {"version", "jobs"} or spec.get("version") != 1:
        raise ValueError("Expected a version 1 manifest containing jobs")
    jobs = spec.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("jobs must be a nonempty array")
    seen = set()
    for job in jobs:
        if not isinstance(job, dict) or not all(
            isinstance(job.get(k), str) and job[k].strip() for k in ("id", "source", "type")
        ):
            raise ValueError("Each job needs id, source and type strings")
        if job["id"] in seen:
            raise ValueError(f"Duplicate panel id {job['id']!r}")
        seen.add(job["id"])
    root = Path(output_dir).resolve()
    if reuse_from is not None and root.is_relative_to(Path(reuse_from).resolve()):
        raise ValueError("Choose an output directory outside the earlier batch")
    prior = previous_panels(reuse_from) if reuse_from is not None else {}
    for job in jobs:
        if (path.parent / job["source"]).resolve().is_relative_to(root):
            raise ValueError("Keep input files outside the new output folder")
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Batch output folder must be new or empty")
    _save(root / "manifest.json", spec)
    environment = runtime()
    _save(root / "environment.json", environment)
    env_id = identity(environment)
    inputs = InputFiles()
    panels = []
    review_items = []
    for number, job in enumerate(jobs, 1):
        folder = root / f"panel-{number:04d}"
        folder.mkdir()
        action = "new"
        result = None
        fingerprint = None
        try:
            source = (path.parent / job["source"]).resolve()
            fingerprint = inputs.fingerprint(source)
            if job["id"] in prior:
                result, action = reuse_panel(prior[job["id"]], folder, job, fingerprint, env_id, source)
            if result is None:
                result = _panel(job, source, folder, fingerprint)
            inputs.fingerprint(source)
            _save(folder / "result.json", result)
        except Exception as exc:
            # Each panel is independent. Never turn a missing panel into zero-valued data.
            result = {
                "success": False,
                "job": job,
                "version": __version__,
                "reason": f"{type(exc).__name__}: {exc}",
                "source_sha256": fingerprint,
            }
            _save(folder / "result.json", result)
        messages = list(result.get("warnings", []))
        if result.get("reason"):
            messages.insert(0, result["reason"])
        panels.append(
            {
                "id": job["id"],
                "source": job["source"],
                "folder": folder.name,
                "processing": action,
                "success": result["success"],
                "record_count": result.get("record_count", 0),
                "warnings": messages,
                "has_data": (folder / "data.csv").is_file(),
                "has_overlay": (folder / "verify.png").is_file(),
            }
        )
        review = review_panel(folder, panels[-1], result)
        review_items.append(review)
        # A receipt is the final file for a completed panel. Even if the process
        # stops before the index, earlier panels are available to --reuse-from.
        _save(folder / "receipt.json", panel_receipt(job, result, env_id, review["assets"]))
    failed = sum(not p["success"] for p in panels)
    summary = {
        "version": __version__,
        "manifest": str(path),
        "panel_count": len(jobs),
        "success": not failed,
        "incomplete_count": failed,
        "reused_count": sum(p["processing"] == "reused" for p in panels),
        "review_required": True,
        "review_index": str(root / "review.html"),
        "panels": panels,
    }
    build_review(root, summary, review_items)
    _save(root / "summary.json", summary)
    _save(root / "inventory.json", inventory(root, [p["folder"] for p in panels]))
    return summary
