---
name: graph-value-digitizer
description: >-
  Extract structured quantitative data directly from scientific article PDFs and 2-D
  figures (multi-series curves, vertical/horizontal bar charts with error bars, scatter
  plots, box plots, and PDF tables) using the agent's native multimodal vision combined
  with deterministic PDF vector geometry and pixel-to-data math—without launching
  external GetData Graph Digitizer or WebPlotDigitizer software. Use whenever the user
  asks to extract data from PDF figures, digitize curves/bars/error bars/scatters,
  pull meta-analysis values from papers, or build a dataset from journal PDFs
  (从PDF提数据、论文提数据、图表数字化、曲线提数、柱状图提数、误差棒提数、散点图提数、Meta分析提数、替代GetData、替代WebPlotDigitizer).
---

# Graph Value Digitizer — Agent Native-Vision PDF Data Extraction Skill

Use the agent's **native visual understanding** together with deterministic PDF/image math (`graph_digitizer` CLI or MCP server) to turn scientific PDF figures and tables into verified CSV/JSON datasets. Never invent or eyeball raw data numbers without calibration and visual overlay verification.

## 5-Stage Agent Workflow (Mandatory Order)

### Stage 1: Discover Useful Figures & Tables in the PDF
Run `pdf_inspect_figures` (MCP) or:
```bash
python -m graph_digitizer.cli pdf-inspect paper.pdf --out-dir ./work_extract --dpi 300
```
- Inspect the returned `figures` captions, `tables` CSV previews, and `page_previews` PNGs with your native vision.
- Select **only** the figures and tables that contain the data the user actually asked for (skip conceptual schematics, maps without legends, or irrelevant panels).
- For multi-panel figures (Panel a, b, c, d), crop each target panel cleanly at 350 DPI with `pdf_crop_panel` / `pdf-crop` (`normalized=True`, `make_calibration_view=True`).

### Stage 2: Try the PDF Vector Fast-Path First (Zero Pixel Noise)
If `has_vector_paths` is `true` for the target figure or panel, run `pdf_extract_vector_plot` / `pdf-vector` first:
```bash
python -m graph_digitizer.cli pdf-vector paper.pdf --page 3 --rect 0.08,0.10,0.92,0.52 \
  --out-csv ./work_extract/fig2a.csv --verify ./work_extract/fig2a_verify.png
```
- Only trust the vector output when `success=true` AND `y_fit_r2 >= 0.995` (and `x_fit_r2 >= 0.995` for continuous X axes) AND your native visual inspection of `fig2a_verify.png` confirms every bar, error bar, or curve matches the original figure.
- If `success=false` (scanned PDF, raster image, log scale, or complex layout), immediately proceed to Stage 3.

### Stage 3: Calibrate Axes With Pixel Ruler & Magnifier (Never Blind-Guess Pixels)
Generate a pixel-ruler calibration image with `chart_calibration_view` / `calib-view`:
```bash
python -m graph_digitizer.cli calib-view panel_a.png --out panel_a_calib.png
```
1. **View `panel_a_calib.png` with native vision.** Read:
   - X/Y axis quantities, units, scale (`linear` or `log`), and tick labels;
   - Legend mapping (which RGB swatch `C1, C2, ...` corresponds to which treatment/series);
   - Whether the auto-detected magenta `suggested_plot_box` aligns with the true axis lines.
2. **Use 2-tick calibration (`x_ticks` + `y_ticks`) whenever axis limits do not sit exactly on the frame corners.**
3. **Zoom in (`chart_zoom_region` / `zoom`, 4× magnifier)** on any uncertain tick mark or origin intersection to reach ±0.5–1 px accuracy before extracting.

### Stage 4: Run Deterministic Chart Extraction
Pick the exact extractor matching the chart geometry (`extract_chart_series` / `extract` or `digitize_agent_points`):
- **Single or multi-series curves (`--type curve`)**: Pass `series_list` with `name`, `color` (RGB from palette), `tolerance` (20–30 in `lab`, 55–80 in `rgb`), `samples`, and `verify_image`.
- **Bar charts + error bars (`--type bar`)**: Set `orientation` (`vertical` or `horizontal`), `baseline_data` (usually `0.0`), `detect_error_bars: true`, `category_labels` read from the X/Y axis by native vision, and `verify_image`.
- **Scatter plots (`--type scatter`)**: Pass `series_list` and optional `detect_error_bars: true`.
- **Box plots / monochrome overlapping markers / complex panels (`--type points` / `digitize_agent_points`)**: Use `zoom` on each group, read exact pixel coordinates with native vision, and pass `pixel_points` for deterministic conversion and overlay rendering.

### Stage 5: Mandatory Visual Verification Loop
**Always open `*_verify.png` with native vision before reporting numbers:**
- Verify the lime-green calibration box matches the stated `Xmin/Xmax/Ymin/Ymax` ticks.
- Verify extracted curves (cyan/yellow), bar tops (magenta), numeric labels, and error-bar caps (red) sit squarely on the original graphic elements.
- If any point, bar, or error bar deviates visibly, adjust calibration ticks, `roi`, or color `tolerance`, re-run, and re-inspect `*_verify.png`.
- Report final CSV/JSON paths along with figure source (PDF filename, page, figure/panel ID, axis units, extraction mode, and any points that could not be resolved reliably).
