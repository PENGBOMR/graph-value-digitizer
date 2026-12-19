"""Command-line interface so any vision-capable agent can run digitization without MCP setup.

Examples:
    python -m graph_digitizer.cli pdf-inspect paper.pdf --out-dir ./extracted
    python -m graph_digitizer.cli pdf-vector paper.pdf --page 3 --out-csv fig2.csv --verify fig2_verify.png
    python -m graph_digitizer.cli calib-view fig2.png --out fig2_calib.png
    python -m graph_digitizer.cli zoom fig2.png --box 80,480,180,580 --out corner_zoom.png
    python -m graph_digitizer.cli extract fig2.png --type bar --config job.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from . import __version__
from .batch import run_batch
from .compare import compare_readings
from .receipts import load_json, verify_run
from .jobs import CHART_TYPES, run_chart
from .extractors import crop_region_zoom, prepare_calibration_view
from .pdf_extract import crop_pdf_region, extract_pdf_vector_plot, inspect_pdf_figures
from .vector_features import OPTIONS as VECTOR_OPTIONS


def _ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr to UTF-8 so Chinese captions/paths never crash on Windows consoles."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError, AttributeError):
                pass


def _parse_float_list(raw: str) -> list[float]:
    return [float(x.strip()) for x in raw.split(",") if x.strip()]


def _parse_int_list(raw: str | None) -> list[int] | None:
    if not raw:
        return None
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="graph-digitizer", description="Agent-vision PDF & chart data extractor."
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser(
        "pdf-inspect", help="Scan PDF for figures, captions, vector plots, and native tables."
    )
    p_ins.add_argument("pdf", type=Path)
    p_ins.add_argument("--out-dir", type=Path, required=True)
    p_ins.add_argument("--pages", type=str, default=None, help="Comma-separated 1-based page numbers")
    p_ins.add_argument("--dpi", type=int, default=300)
    p_ins.add_argument("--no-tables", action="store_true")
    p_ins.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_crop = sub.add_parser("pdf-crop", help="Crop a single panel at high DPI from PDF + calibration grid.")
    p_crop.add_argument("pdf", type=Path)
    p_crop.add_argument("--page", type=int, required=True)
    p_crop.add_argument("--rect", type=str, required=True, help="x0,y0,x1,y1 (normalized 0..1 unless --pts)")
    p_crop.add_argument("--out", type=Path, required=True)
    p_crop.add_argument(
        "--pts", action="store_true", help="Treat rect as PDF points instead of normalized 0..1"
    )
    p_crop.add_argument("--dpi", type=int, default=350)
    p_crop.add_argument("--no-calib", action="store_true")
    p_crop.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_vec = sub.add_parser("pdf-vector", help="Read vector curves, bars, markers, boxes, bands or numeric grids.")
    p_vec.add_argument("pdf", type=Path)
    p_vec.add_argument("--page", type=int, required=True)
    p_vec.add_argument("--rect", type=str, default=None, help="Optional normalized x0,y0,x1,y1")
    p_vec.add_argument(
        "--type",
        choices=["auto", "matrix", *VECTOR_OPTIONS],
        default=None,
        help="Use auto for curves and bars, or request a specific geometry.",
    )
    p_vec.add_argument("--config", type=Path, help="Optional JSON for shared axes, masks and series.")
    p_vec.add_argument("--out-csv", type=Path, default=None)
    p_vec.add_argument("--verify", type=Path, default=None)
    p_vec.add_argument("--dpi", type=int, default=250)
    p_vec.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_cal = sub.add_parser(
        "calib-view", help="Generate pixel-ruler + palette reference image for agent vision."
    )
    p_cal.add_argument("image", type=Path)
    p_cal.add_argument("--out", type=Path, required=True)
    p_cal.add_argument("--picker", type=Path, help="Write a standalone offline point and tick editor (.html)")
    p_cal.add_argument("--grid-step", type=int, default=None)
    p_cal.add_argument("--roi", type=str, default=None)
    p_cal.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_zoom = sub.add_parser("zoom", help="Generate 4x magnifier crop with absolute pixel coordinates.")
    p_zoom.add_argument("image", type=Path)
    p_zoom.add_argument("--box", type=str, required=True, help="left,top,right,bottom in pixels")
    p_zoom.add_argument("--out", type=Path, required=True)
    p_zoom.add_argument("--scale", type=int, default=4)
    p_zoom.add_argument("--grid-step", type=int, default=10)
    p_zoom.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_ext = sub.add_parser(
        "extract", help="Read curves, bars, scatter, bands, intervals, heatmaps or marked points."
    )
    p_ext.add_argument("image", type=Path)
    p_ext.add_argument("--type", choices=CHART_TYPES, required=True)
    p_ext.add_argument(
        "--config",
        type=Path,
        required=True,
        help="JSON file with calibration + series_list / pixel_points / pixel_intervals",
    )
    p_ext.add_argument("--out-csv", type=Path, default=None)
    p_ext.add_argument("--verify", type=Path, default=None)
    p_ext.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_compare = sub.add_parser(
        "compare", help="Compare digitized CSV rows to a reference CSV using explicit identifiers and units."
    )
    p_compare.add_argument("readings", type=Path)
    p_compare.add_argument("reference", type=Path)
    p_compare.add_argument("--config", type=Path, required=True, help="JSON with keys and values to check")
    p_compare.add_argument("--out-csv", type=Path, help="Full comparison table")
    p_compare.add_argument("--html", type=Path, help="Standalone comparison report")
    p_compare.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_batch = sub.add_parser("batch", help="Run a panel manifest and generate an offline review index.")
    p_batch.add_argument("manifest", type=Path)
    p_batch.add_argument("--out-dir", type=Path, required=True)
    p_batch.add_argument("--json-out", type=Path, default=None)
    p_batch.add_argument(
        "--reuse-from", type=Path, help="Verify and reuse unchanged complete panels from a previous batch."
    )
    p_check = sub.add_parser("verify-run", help="Check a saved folder for missing or changed result files.")
    p_check.add_argument("run", type=Path)
    p_check.add_argument(
        "--manifest", type=Path, help="Optionally check the original jobs and re-read source files."
    )
    p_check.add_argument("--json-out", type=Path, default=None)
    for command in (p_ext, p_vec):
        command.add_argument("--strict", action="store_true", help="Exit 1 when the result is incomplete.")

    args = parser.parse_args(argv)
    try:
        return _execute(args)
    except (ValueError, TypeError, KeyError, OSError, OverflowError) as exc:
        parser.error(str(exc))


def _execute(args: argparse.Namespace) -> int:
    inputs = [getattr(args, k, None) for k in ("config", "image", "pdf", "manifest", "readings", "reference")]
    outputs = [getattr(args, k, None) for k in ("out", "verify", "out_csv", "json_out", "html", "picker")]
    _distinct(inputs, outputs)

    if args.cmd == "pdf-inspect":
        result: dict[str, Any] = inspect_pdf_figures(
            args.pdf,
            args.out_dir,
            pages=_parse_int_list(args.pages),
            dpi=args.dpi,
            extract_tables=not args.no_tables,
        )
    elif args.cmd == "pdf-crop":
        result = crop_pdf_region(
            args.pdf,
            args.page,
            _parse_float_list(args.rect),
            args.out,
            normalized=not args.pts,
            dpi=args.dpi,
            make_calibration_view=not args.no_calib,
        )
    elif args.cmd == "pdf-vector":
        cfg = load_json(args.config) if args.config else {}
        if not isinstance(cfg, dict):
            raise ValueError("PDF config must be an object")
        kind = cfg.pop("chart_type", args.type or "auto")
        if args.type and kind != args.type:
            raise ValueError("--type conflicts with chart_type in the config")
        result = extract_pdf_vector_plot(
            args.pdf,
            args.page,
            rect_norm=_parse_float_list(args.rect) if args.rect else None,
            chart_type=kind,
            config=cfg,
            output_csv=args.out_csv,
            verify_image=args.verify,
            dpi=args.dpi,
        )
    elif args.cmd == "calib-view":
        result = prepare_calibration_view(
            args.image,
            args.out,
            grid_step=args.grid_step,
            roi=_parse_float_list(args.roi) if args.roi else None,
            picker_html=args.picker,
        )
    elif args.cmd == "zoom":
        result = crop_region_zoom(
            args.image,
            _parse_float_list(args.box),
            args.out,
            scale=args.scale,
            grid_step=args.grid_step,
        )
    elif args.cmd == "extract":
        cfg = load_json(args.config)
        if not isinstance(cfg, dict):
            raise ValueError("Job config must be a JSON object")
        out_csv = args.out_csv or cfg.get("output_csv")
        verify = args.verify or cfg.get("verify_image")
        _distinct(inputs, [out_csv, verify, args.json_out])
        result = run_chart(args.image, args.type, cfg, output_csv=out_csv, verify_image=verify)
    elif args.cmd == "compare":
        result = compare_readings(
            args.readings, args.reference, load_json(args.config), output_csv=args.out_csv, report_html=args.html
        )
    elif args.cmd == "batch":
        if args.json_out and args.json_out.resolve().is_relative_to(args.out_dir.resolve()):
            raise ValueError("Use the automatic summary.json in the batch folder or --json-out outside it")
        if (
            args.json_out
            and args.reuse_from
            and args.json_out.resolve().is_relative_to(args.reuse_from.resolve())
        ):
            raise ValueError("Do not place reports inside the previous run")
        _protect_inputs(args)
        result = run_batch(args.manifest, args.out_dir, reuse_from=args.reuse_from)
    elif args.cmd == "verify-run":
        if args.json_out and args.json_out.resolve().is_relative_to(args.run.resolve()):
            raise ValueError("Choose --json-out outside the saved run")
        _protect_inputs(args)
        result = verify_run(args.run, args.manifest)
    else:  # pragma: no cover
        raise ValueError(f"Unknown command {args.cmd}")

    json_text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json_text, encoding="utf-8")
    print(json_text)
    strict = args.cmd in {"batch", "verify-run", "compare"} or getattr(args, "strict", False)
    return 1 if strict and not result["success"] else 0


def _protect_inputs(args: argparse.Namespace) -> None:
    if not args.json_out or not args.manifest:
        return
    spec = load_json(args.manifest)
    if not isinstance(spec, dict):
        raise ValueError("Manifest must be a JSON object")
    for job in spec.get("jobs", []):
        if isinstance(job, dict) and job.get("source"):
            if (args.manifest.resolve().parent / job["source"]).resolve() == args.json_out.resolve():
                raise ValueError("A report cannot overwrite an input")


def _distinct(inputs, outputs) -> None:
    paths = [Path(p).resolve() for p in inputs + outputs if p is not None]
    if len(set(paths)) != len(paths) or any(
        a.exists() and b.exists() and a.samefile(b) for i, a in enumerate(paths) for b in paths[i + 1:]
    ):
        raise ValueError("Each input and output must have a separate path")


if __name__ == "__main__":
    sys.exit(main())
