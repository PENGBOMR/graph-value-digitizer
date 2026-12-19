"""Graph value digitizer package for native-vision agents and desktop use."""

__version__ = "0.10.0"

from .core import (
    calibrate_axes,
    AxisCalibration,
    detect_plot_box,
    detect_plot_palette,
    extract_curve_points,
    load_image_rgb,
)
from .intervals import detect_intervals, digitize_intervals
from .extractors import (
    extract_curve_band,
    crop_region_zoom,
    digitize_pixel_points,
    extract_bar_chart,
    extract_multi_curves,
    extract_scatter_points,
    prepare_calibration_view,
    render_verification_overlay,
)
from .pdf_extract import crop_pdf_region, extract_pdf_vector_plot, inspect_pdf_figures

__all__ = [
    "calibrate_axes",
    "detect_intervals",
    "digitize_intervals",
    "extract_curve_band",
    "AxisCalibration",
    "crop_pdf_region",
    "crop_region_zoom",
    "detect_plot_box",
    "detect_plot_palette",
    "digitize_pixel_points",
    "extract_bar_chart",
    "extract_curve_points",
    "extract_multi_curves",
    "extract_pdf_vector_plot",
    "extract_scatter_points",
    "inspect_pdf_figures",
    "load_image_rgb",
    "prepare_calibration_view",
    "render_verification_overlay",
]
