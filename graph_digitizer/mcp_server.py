"""Local MCP server exposing graph digitization tools to Codex.

Run with ``python -m graph_digitizer.mcp_server`` from the project directory.
The server uses stdio transport so a desktop MCP client can launch it locally.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .core import (
    AxisCalibration,
    estimate_curve_color,
    extract_curve_points,
    load_image_rgb,
    write_points_csv,
    write_points_json,
)

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:  # pragma: no cover - exercised in a missing-dependency environment
    FastMCP = None  # type: ignore[assignment,misc]


if FastMCP is not None:
    mcp = FastMCP("graph-value-digitizer")

    @mcp.tool()
    def image_info(image_path: str) -> dict[str, Any]:
        """Return image dimensions and an estimated foreground curve color."""
        image = load_image_rgb(image_path)
        height, width = image.shape[:2]
        return {
            "image_path": str(Path(image_path).resolve()),
            "width": width,
            "height": height,
            "estimated_curve_color_rgb": list(estimate_curve_color(image)),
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
    ) -> dict[str, Any]:
        """Extract a colored curve from a calibrated 2-D graph.

        ``calibration`` must contain x_pixel_min, x_pixel_max, y_pixel_top,
        y_pixel_bottom, x_data_min, x_data_max, y_data_min, y_data_max and
        optional x_scale/y_scale values (linear or log). ``color`` is RGB.
        """
        image = load_image_rgb(image_path)
        axis = AxisCalibration.from_dict(calibration)
        points = extract_curve_points(
            image,
            axis,
            color=color,
            tolerance=tolerance,
            roi=roi,
            samples=samples,
        )
        result: dict[str, Any] = {
            "image_path": str(Path(image_path).resolve()),
            "calibration": axis.to_dict(),
            "color_rgb": color or list(estimate_curve_color(image)),
            "point_count": len(points),
            "points": points,
        }
        if output_csv:
            result["output_csv"] = str(write_points_csv(points, output_csv).resolve())
        return result

    @mcp.tool()
    def export_graph_data(points: list[dict[str, float]], output_path: str, format: str = "csv") -> dict[str, str]:
        """Write previously extracted points to CSV or JSON."""
        normalized = [{"x": float(point["x"]), "y": float(point["y"])} for point in points]
        if format.lower() == "csv":
            path = write_points_csv(normalized, output_path)
        elif format.lower() == "json":
            path = write_points_json(normalized, output_path)
        else:
            raise ValueError("format must be csv or json")
        return {"output_path": str(path.resolve()), "format": format.lower(), "point_count": str(len(normalized))}


def main() -> None:
    if FastMCP is None:
        raise SystemExit("MCP dependency is missing. Run: python -m pip install -r requirements.txt")
    mcp.run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
