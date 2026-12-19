"""Local MCP server exposing PDF & image graph digitization tools for native-vision agents.

Run with ``python -m graph_digitizer.mcp_server`` from the project directory.
Uses stdio transport so Codex, Claude Code, Antigravity, or other MCP clients can
extract publication-grade data from scientific PDFs and chart images using native
multimodal vision + deterministic pixel/vector math (without external GetData or
WebPlotDigitizer apps).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .core import (
    AxisCalibration,
    detect_plot_box,
    detect_plot_palette,
    estimate_curve_color,
    extract_curve_points,
    load_image_rgb,
    write_points_csv,
    write_points_json,
    write_records_csv,
)
from .extractors import crop_region_zoom, prepare_calibration_view, render_verification_overlay
from .jobs import run_chart
from .batch import run_batch
from .compare import compare_readings
from .receipts import verify_run
from .pdf_extract import crop_pdf_region, extract_pdf_vector_plot, inspect_pdf_figures

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:  # pragma: no cover - exercised in a missing-dependency environment
    FastMCP = None  # type: ignore[assignment,misc]


if FastMCP is not None:
    mcp = FastMCP("graph-value-digitizer")

    # ------------------------------------------------------------------
    # Backward-compatible V0.1 tools
    # ------------------------------------------------------------------

    @mcp.tool()
    def image_info(image_path: str) -> dict[str, Any]:
        """Return image dimensions, auto-detected plot box, estimated color, and dominant palette."""
        image = load_image_rgb(image_path)
        height, width = image.shape[:2]
        box_info = detect_plot_box(image)
        palette = detect_plot_palette(image, roi=box_info["plot_box"], max_colors=8)
        return {
            "image_path": str(Path(image_path).resolve()),
            "width": width,
            "height": height,
            "estimated_curve_color_rgb": list(estimate_curve_color(image)),
            "suggested_plot_box": box_info["plot_box"],
            "plot_box_confidence": box_info["confidence"],
            "palette": palette,
        }

    @mcp.tool()
    def extract_graph_data(
        image_path: str,
        calibration: dict[str, Any],
        color: list[int] | None = None,
        tolerance: float = 70,
        samples: int = 200,
        roi: list[float] | None = None,
        output_csv: str | None = None,
        verify_image: str | None = None,
        max_gap: int = 0,
    ) -> dict[str, Any]:
        """Extract a single colored curve from a calibrated 2-D graph (V0.1 compatible).

        ``calibration`` accepts either the classic 4-edge dict (x_pixel_min,
        x_pixel_max, y_pixel_top, y_pixel_bottom, x_data_min, x_data_max,
        y_data_min, y_data_max) or 2-tick-per-axis pairs (``x_ticks``, ``y_ticks``),
        with optional linear/log ``x_scale`` and ``y_scale``.
        Missing columns split the output into segments unless max_gap is set explicitly.
        """
        paths = [Path(p).resolve() for p in (image_path, output_csv, verify_image) if p]
        if len(set(paths)) != len(paths) or any(
            a.exists() and b.exists() and a.samefile(b) for i, a in enumerate(paths) for b in paths[i + 1:]
        ):
            raise ValueError("Source, CSV and verification image must be distinct files")
        image = load_image_rgb(image_path)
        axis = AxisCalibration.from_dict(calibration)
        points = extract_curve_points(
            image,
            axis,
            color=color,
            tolerance=tolerance,
            roi=roi,
            samples=samples,
            max_gap=max_gap,
        )
        count = len({row.get("segment_id", 1) for row in points})
        warnings = []
        if not points:
            warnings.append("No matching curve. Check color, ROI and calibration.")
        if count > 1:
            warnings.append(f"Found {count} separate curve segments. Do not join them across gaps.")
        if max_gap:
            warnings.append(f"Interpolation enabled across up to {max_gap} missing columns.")
        result: dict[str, Any] = {
            "success": bool(points),
            "warnings": warnings,
            "review_required": True,
            "segment_count": count,
            "image_path": str(Path(image_path).resolve()),
            "calibration": axis.to_dict(),
            "color_rgb": color or list(estimate_curve_color(image)),
            "point_count": len(points),
            "points": points,
        }
        if output_csv:
            result["output_csv"] = str(write_points_csv(points, output_csv).resolve())
        if verify_image:
            result["verify_image"] = str(
                render_verification_overlay(image, axis, verify_image, curves=points).resolve()
            )
        return result

    @mcp.tool()
    def export_graph_data(
        points: list[dict[str, Any]], output_path: str, format: str = "csv"
    ) -> dict[str, str]:
        """Write previously extracted data rows (curves, bars, scatters, or tables) to CSV or JSON."""
        if format.lower() == "csv":
            if points and set(points[0].keys()) == {"x", "y"}:
                normalized = [{"x": float(point["x"]), "y": float(point["y"])} for point in points]
                path = write_points_csv(normalized, output_path)
            else:
                path = write_records_csv(points, output_path)
        elif format.lower() == "json":
            path = write_points_json(points, output_path)
        else:
            raise ValueError("format must be csv or json")
        return {
            "output_path": str(path.resolve()),
            "format": format.lower(),
            "point_count": str(len(points)),
        }

    # ------------------------------------------------------------------
    # V0.2 PDF paper discovery & vector fast-path tools
    # ------------------------------------------------------------------

    @mcp.tool()
    def pdf_inspect_figures(
        pdf_path: str,
        output_dir: str,
        pages: list[int] | None = None,
        dpi: int = 300,
        extract_tables: bool = True,
    ) -> dict[str, Any]:
        """Scan a scientific PDF for figures, captions, vector plots, and native tables.

        Saves high-DPI figure PNG crops, 150-DPI page previews, and extracted table CSVs
        so a native-vision agent can pick only the useful figures and tables to digitize.
        """
        return inspect_pdf_figures(
            pdf_path=pdf_path,
            output_dir=output_dir,
            pages=pages,
            dpi=dpi,
            extract_tables=extract_tables,
        )

    @mcp.tool()
    def pdf_crop_panel(
        pdf_path: str,
        page_number: int,
        rect: list[float],
        output_path: str,
        normalized: bool = True,
        dpi: int = 350,
        make_calibration_view: bool = True,
    ) -> dict[str, Any]:
        """Render a high-DPI crop of a single figure panel directly from PDF vector graphics.

        When ``make_calibration_view=True``, also outputs ``*_calib.png`` with a pixel
        coordinate ruler, suggested plot box, and RGB color palette for native agent vision.
        """
        return crop_pdf_region(
            pdf_path=pdf_path,
            page_number=page_number,
            rect=rect,
            output_path=output_path,
            normalized=normalized,
            dpi=dpi,
            make_calibration_view=make_calibration_view,
        )

    @mcp.tool()
    def pdf_extract_vector_plot(
        pdf_path: str,
        page_number: int,
        rect_norm: list[float] | None = None,
        output_csv: str | None = None,
        verify_image: str | None = None,
        dpi: int = 250,
        chart_type: str = "auto",
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Use auto for curves and bars, scatter for markers, box for rectangular box plots,
        curve or ribbon with a series_list for selected paths and optional x_values.
        Use matrix with shape [rows, columns] for selectable numbers in PDF cells.
        Matrix reads printed labels, including annotation symbols, independently of color.
        Supply config with calibration, image_size and roi in crop pixels for shared axes.

        Validates linear tick calibration with R^2 >= 0.995. Returns ``success=False`` cleanly
        on scanned/raster plots so the agent can switch to visual calibration without guessing.
        """
        return extract_pdf_vector_plot(
            pdf_path=pdf_path,
            page_number=page_number,
            rect_norm=rect_norm,
            chart_type=chart_type,
            config=config,
            output_csv=output_csv,
            verify_image=verify_image,
            dpi=dpi,
        )

    # ------------------------------------------------------------------
    # V0.2 Agent-vision calibration & multi-chart extraction tools
    # ------------------------------------------------------------------

    @mcp.tool()
    def chart_calibration_view(
        image_path: str,
        output_path: str,
        grid_step: int | None = None,
        roi: list[float] | None = None,
        picker_html: str | None = None,
    ) -> dict[str, Any]:
        """Generate the pixel ruler. Pass picker_html for a self-contained editor of ticks,
        points, visible interval endpoints and series colors. Retain its source_check in the job.
        """
        return prepare_calibration_view(
            image_path=image_path,
            output_path=output_path,
            grid_step=grid_step,
            roi=roi,
            picker_html=picker_html,
        )

    @mcp.tool()
    def chart_zoom_region(
        image_path: str,
        box: list[float],
        output_path: str,
        scale: int = 4,
        grid_step: int = 10,
    ) -> dict[str, Any]:
        """Render a 4x pixel magnifier with absolute coordinates for ±0.5 px tick/point reading."""
        return crop_region_zoom(
            image_path=image_path,
            box=box,
            output_path=output_path,
            scale=scale,
            grid_step=grid_step,
        )

    @mcp.tool()
    def extract_chart_series(
        image_path: str,
        chart_type: str,
        calibration: dict[str, Any],
        series_list: list[dict[str, Any]],
        roi: list[float] | None = None,
        samples: int | None = 100,
        color_space: str = "lab",
        orientation: str = "vertical",
        baseline_data: float = 0.0,
        detect_error_bars: bool = True,
        category_labels: list[str] | None = None,
        output_csv: str | None = None,
        verify_image: str | None = None,
        exclude_boxes: list[list[float]] | None = None,
        bar_mode: str = "auto",
        require_baseline_anchor: bool = True,
        track_continuity: bool = True,
        error_bar_color: list[int] | None = None,
        error_bar_tolerance: float = 85.0,
        min_area: int = 6,
        max_area: int = 2500,
        min_bar_width: int = 6,
        min_bar_height: int = 4,
        min_band_height: int = 2,
        metadata: dict[str, Any] | None = None,
        expected_count: int | None = None,
        x_values: list[float] | None = None,
        frame_inset: int | None = None,
        source_check: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Unified multi-chart extractor for ``curve``, ``bar``, ``scatter``, or ``ribbon`` plots + visual QA overlay.

        ``series_list`` items have ``{"name": "...", "color": [R, G, B], "tolerance": 22}``
        (with optional ``"bar_mode": "outlined"`` for hollow/white bars or ``"line_color"`` for ribbons).
        Pass ``exclude_boxes=[[left, top, right, bottom], ...]`` in image pixels to mask in-plot legends
        or annotations. Always pass ``verify_image`` so the agent can visually verify fit accuracy.
        """
        kind = chart_type.strip().lower()
        if kind not in {"bar", "curve", "ribbon", "scatter"}:
            raise ValueError("chart_type must be bar, curve, ribbon or scatter")
        cfg = dict(
            calibration=calibration,
            series_list=series_list,
            roi=roi,
            color_space=color_space,
            exclude_boxes=exclude_boxes,
            metadata=metadata or {},
        )
        if source_check is not None:
            cfg["source_check"] = source_check
        if expected_count is not None:
            cfg["expected_count"] = expected_count
        if kind in {"curve", "ribbon"}:
            cfg["track_continuity"] = track_continuity
            if x_values is None:
                cfg["samples"] = samples
            else:
                cfg["x_values"] = x_values
            if frame_inset is not None:
                cfg["frame_inset"] = frame_inset
        elif x_values is not None or frame_inset is not None:
            raise ValueError("x_values and frame_inset require a curve or ribbon")
        if kind == "ribbon":
            cfg.update(min_band_height=min_band_height)
        if kind in {"bar", "scatter"}:
            cfg.update(detect_error_bars=detect_error_bars, error_bar_tolerance=error_bar_tolerance)
            if error_bar_color is not None:
                cfg["error_bar_color"] = error_bar_color
        if kind == "bar":
            cfg.update(
                orientation=orientation,
                baseline_data=baseline_data,
                category_labels=category_labels,
                bar_mode=bar_mode,
                require_baseline_anchor=require_baseline_anchor,
                min_bar_width=min_bar_width,
                min_bar_height=min_bar_height,
            )
        if kind == "scatter":
            cfg.update(min_area=min_area, max_area=max_area)
        return run_chart(image_path, kind, cfg, output_csv=output_csv, verify_image=verify_image)

    @mcp.tool()
    def digitize_agent_points(
        image_path: str,
        calibration: dict[str, Any],
        pixel_points: list[dict[str, Any]],
        output_csv: str | None = None,
        verify_image: str | None = None,
        exclude_boxes: list[list[float]] | None = None,
        metadata: dict[str, Any] | None = None,
        expected_count: int | None = None,
        source_check: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Convert agent-read pixel coordinates directly into calibrated X/Y data + visual overlay.

        Ideal for box plots (preserving optional ``group`` and ``stat`` fields such as
        ``min``/``q1``/``median``/``q3``/``max``), monochrome overlapping symbols, or complex
        annotated panels where native vision reads coordinates from ``chart_calibration_view`` /
        ``chart_zoom_region``.
        """
        cfg = dict(
            calibration=calibration,
            pixel_points=pixel_points,
            exclude_boxes=exclude_boxes,
            metadata=metadata or {},
        )
        if source_check is not None:
            cfg["source_check"] = source_check
        if expected_count is not None:
            cfg["expected_count"] = expected_count
        return run_chart(image_path, "points", cfg, output_csv=output_csv, verify_image=verify_image)

    @mcp.tool()
    def digitize_agent_intervals(
        image_path: str,
        calibration: dict[str, Any],
        pixel_intervals: list[dict[str, Any]] | None = None,
        orientation: str = "horizontal",
        output_csv: str | None = None,
        verify_image: str | None = None,
        exclude_boxes: list[list[float]] | None = None,
        metadata: dict[str, Any] | None = None,
        interval_style: dict[str, Any] | None = None,
        roi: list[float] | None = None,
        expected_count: int | None = None,
        source_check: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Convert marked intervals (e.g. forest plots). Each row needs label, x_pixel, y_pixel
        and one or both of start_pixel, end_pixel along the value axis. Omitted bounds stay null.
        Alternatively supply interval_style with a color [R,G,B] to find same-color capped intervals.
        """
        cfg = dict(
            calibration=calibration,
            orientation=orientation,
            exclude_boxes=exclude_boxes,
            metadata=metadata or {},
        )
        if pixel_intervals is not None:
            cfg["pixel_intervals"] = pixel_intervals
        if interval_style is not None:
            cfg["interval_style"] = interval_style
        if roi is not None:
            cfg["roi"] = roi
        if source_check is not None:
            cfg["source_check"] = source_check
        if expected_count is not None:
            cfg["expected_count"] = expected_count
        return run_chart(image_path, "interval", cfg, output_csv=output_csv, verify_image=verify_image)

    @mcp.tool()
    def extract_heatmap(
        image_path: str,
        config: dict[str, Any],
        output_csv: str | None = None,
        verify_image: str | None = None,
    ) -> dict[str, Any]:
        """Read cell colors against a continuous horizontal or vertical legend.
        Supply image_size, grid_rect and shape, or explicit row_centers and column_centers.
        State color_quantity and give colorbar.ticks as [x_pixel, y_pixel, value] triples.
        Verify missing_cells visually using one-based [row, column] pairs. Inspect status
        for unresolved cells. Printed numeric labels require PDF matrix mode instead.
        """
        return run_chart(image_path, "heatmap", config, output_csv=output_csv, verify_image=verify_image)

    @mcp.tool()
    def digitize_batch(manifest_path: str, output_dir: str, reuse_from: str | None = None) -> dict[str, Any]:
        """Run a local JSON manifest in a new or empty folder. Inspect the offline review index
        and read each panel's warnings before using any results. Failures are isolated by panel.
        """
        return run_batch(manifest_path, output_dir, reuse_from=reuse_from)

    @mcp.tool()
    def compare_digitized_readings(
        readings_csv: str,
        reference_csv: str,
        config: dict[str, Any],
        output_csv: str | None = None,
        report_html: str | None = None,
    ) -> dict[str, Any]:
        """Compare a readings CSV with an independent reference by exact key columns.
        Supply keys mapping reading IDs to reference IDs and a values list of objects with
        read, reference, unit and abs_tol, plus optional rel_tol. For matrix and heatmap
        exports set status_column to status. No matching by nearest value or row position.
        Inspect missing keys and out-of-tolerance differences. Inputs remain unchanged.
        """
        return compare_readings(
            readings_csv, reference_csv, config, output_csv=output_csv, report_html=report_html
        )

    @mcp.tool()
    def verify_digitization_run(directory: str, manifest_path: str | None = None) -> dict[str, Any]:
        """Check archived files and completion. Pass an original manifest to check inputs as well."""
        return verify_run(directory, manifest_path)


def main() -> None:
    if FastMCP is None:
        raise SystemExit("MCP dependency is missing. Run: python -m pip install -r requirements.txt")
    mcp.run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
