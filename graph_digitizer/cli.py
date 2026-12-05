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

from .core import AxisCalibration, load_image_rgb, write_records_csv
from .extractors import (
    crop_region_zoom,
    digitize_pixel_points,
    extract_bar_chart,
    extract_curve_band,
    extract_multi_curves,
    extract_scatter_points,
    prepare_calibration_view,
    render_verification_overlay,
)
from .pdf_extract import crop_pdf_region, extract_pdf_vector_plot, inspect_pdf_figures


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
    parser = argparse.ArgumentParser(prog="graph-digitizer", description="Agent-vision PDF & chart data extractor.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("pdf-inspect", help="Scan PDF for figures, captions, vector plots, and native tables.")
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
    p_crop.add_argument("--pts", action="store_true", help="Treat rect as PDF points instead of normalized 0..1")
    p_crop.add_argument("--dpi", type=int, default=350)
    p_crop.add_argument("--no-calib", action="store_true")
    p_crop.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_vec = sub.add_parser("pdf-vector", help="Extract exact vector curves or bars+error bars from a PDF page.")
    p_vec.add_argument("pdf", type=Path)
    p_vec.add_argument("--page", type=int, required=True)
    p_vec.add_argument("--rect", type=str, default=None, help="Optional normalized x0,y0,x1,y1")
    p_vec.add_argument("--out-csv", type=Path, default=None)
    p_vec.add_argument("--verify", type=Path, default=None)
    p_vec.add_argument("--dpi", type=int, default=250)
    p_vec.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    p_cal = sub.add_parser("calib-view", help="Generate pixel-ruler + palette reference image for agent vision.")
    p_cal.add_argument("image", type=Path)
    p_cal.add_argument("--out", type=Path, required=True)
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

    p_ext = sub.add_parser("extract", help="Extract curve, bar, scatter, ribbon, or manual points using a JSON job config.")
    p_ext.add_argument("image", type=Path)
    p_ext.add_argument("--type", choices=["curve", "bar", "scatter", "ribbon", "points"], required=True)
    p_ext.add_argument("--config", type=Path, required=True, help="JSON file with calibration + series_list / pixel_points")
    p_ext.add_argument("--out-csv", type=Path, default=None)
    p_ext.add_argument("--verify", type=Path, default=None)
    p_ext.add_argument("--json-out", type=Path, default=None, help="Write UTF-8 JSON output to file")

    args = parser.parse_args(argv)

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
        result = extract_pdf_vector_plot(
            args.pdf,
            args.page,
            rect_norm=_parse_float_list(args.rect) if args.rect else None,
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
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
        img = load_image_rgb(args.image)
        axis = AxisCalibration.from_dict(cfg["calibration"])
        out_csv = args.out_csv or (Path(cfg["output_csv"]) if cfg.get("output_csv") else None)
        verify = args.verify or (Path(cfg["verify_image"]) if cfg.get("verify_image") else None)
        exclude_boxes = cfg.get("exclude_boxes")
        curves = bars = scatters = ribbons = mpts = None
        if args.type == "curve":
            records = extract_multi_curves(
                img,
                axis,
                series_list=cfg["series_list"],
                roi=cfg.get("roi"),
                samples=cfg.get("samples", 100),
                color_space=cfg.get("color_space", "lab"),
                track_continuity=bool(cfg.get("track_continuity", True)),
                exclude_boxes=exclude_boxes,
            )
            curves = records
        elif args.type == "bar":
            records = extract_bar_chart(
                img,
                axis,
                series_list=cfg["series_list"],
                orientation=cfg.get("orientation", "vertical"),
                baseline_data=float(cfg.get("baseline_data", 0.0)),
                detect_error_bars=bool(cfg.get("detect_error_bars", True)),
                error_bar_color=cfg.get("error_bar_color", (0, 0, 0)),
                error_bar_tolerance=float(cfg.get("error_bar_tolerance", 85.0)),
                roi=cfg.get("roi"),
                min_bar_width=int(cfg.get("min_bar_width", 6)),
                min_bar_height=int(cfg.get("min_bar_height", 4)),
                color_space=cfg.get("color_space", "lab"),
                category_labels=cfg.get("category_labels"),
                exclude_boxes=exclude_boxes,
                bar_mode=str(cfg.get("bar_mode", "auto")),
                require_baseline_anchor=bool(cfg.get("require_baseline_anchor", True)),
            )
            bars = records
        elif args.type == "scatter":
            records = extract_scatter_points(
                img,
                axis,
                series_list=cfg["series_list"],
                roi=cfg.get("roi"),
                min_area=int(cfg.get("min_area", 6)),
                max_area=int(cfg.get("max_area", 2500)),
                color_space=cfg.get("color_space", "lab"),
                detect_error_bars=bool(cfg.get("detect_error_bars", False)),
                error_bar_color=cfg.get("error_bar_color", (0, 0, 0)),
                error_bar_tolerance=float(cfg.get("error_bar_tolerance", 85.0)),
                exclude_boxes=exclude_boxes,
            )
            scatters = records
        elif args.type == "ribbon":
            records = extract_curve_band(
                img,
                axis,
                series_list=cfg["series_list"],
                roi=cfg.get("roi"),
                samples=cfg.get("samples", 100),
                color_space=cfg.get("color_space", "lab"),
                track_continuity=bool(cfg.get("track_continuity", True)),
                exclude_boxes=exclude_boxes,
                min_band_height=int(cfg.get("min_band_height", 2)),
            )
            ribbons = records
        else:
            records = digitize_pixel_points(cfg["pixel_points"], axis)
            mpts = records

        csv_str = None
        if out_csv:
            skip_keys = {"bar_box", "err_top_pixel", "err_bottom_pixel", "err_left_pixel", "err_right_pixel"}
            clean_rows = [{k: v for k, v in r.items() if k not in skip_keys} for r in records]
            csv_str = str(write_records_csv(clean_rows, out_csv).resolve())
        verify_str = (
            str(
                render_verification_overlay(
                    img,
                    axis,
                    verify,
                    curves=curves,
                    bars=bars,
                    scatters=scatters,
                    pixel_points=mpts,
                    ribbons=ribbons,
                    exclude_boxes=exclude_boxes,
                ).resolve()
            )
            if verify
            else None
        )
        result = {
            "chart_type": args.type,
            "record_count": len(records),
            "output_csv": csv_str,
            "verify_image": verify_str,
            "records": records,
        }
    else:  # pragma: no cover
        parser.error(f"Unknown command: {args.cmd}")

    json_text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json_text, encoding="utf-8")
    print(json_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
