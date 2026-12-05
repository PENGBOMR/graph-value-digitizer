---
name: graph-value-digitizer
description: >-
  Extract structured quantitative data directly from scientific article PDFs and 2-D
  figures (multi-series curves, shaded CI/SD ribbons, vertical/horizontal/outlined bar
  charts with error bars, scatter plots, box plots, and English/Chinese PDF tables)
  using the agent's native multimodal vision combined with deterministic PDF vector
  geometry and pixel-to-data math—without launching external GetData Graph Digitizer
  or WebPlotDigitizer software. Use whenever the user asks to extract data from PDF
  figures, digitize curves/ribbons/bars/error bars/scatters/boxplots, pull
  meta-analysis values from papers, or build a dataset from journal PDFs
  (从PDF提数据、论文提数据、图表数字化、曲线提数、置信带提数、柱状图提数、误差棒提数、散点图提数、箱线图提数、Meta分析提数、替代GetData、替代WebPlotDigitizer).
---

# Graph Value Digitizer (V0.3) — Agent Native-Vision PDF Data Extraction Skill

Use the agent's **native visual understanding** together with deterministic PDF/image math (`graph-digitizer` / `python -m graph_digitizer.cli` or the local stdio MCP server `python -m graph_digitizer.mcp_server`) to turn scientific PDF figures and tables into verified CSV/JSON datasets. Never invent or eyeball raw data numbers without calibration and visual overlay verification.

## Installation Modes (Core vs Optional Desktop GUI)

- **Headless core (CLI + MCP + PDF/image extraction, no Qt/PySide6 required)**: `pip install -e .` (or `pip install -r requirements.txt`)
- **With pytest & synthetic chart test suite**: `pip install -e ".[dev]"` (`pytest` + `matplotlib`)
- **Optional PySide6 desktop GUI**: `pip install -e ".[gui]"`

All 6 CLI subcommands (`pdf-inspect`, `pdf-crop`, `pdf-vector`, `calib-view`, `zoom`, `extract`) automatically enforce UTF-8 stdio on Windows and accept `--json-out <path>` to save UTF-8 JSON results cleanly.

## 5-Stage Agent Workflow (Mandatory Order)

### Stage 1: Discover Useful Figures & Tables in the PDF
Run `pdf_inspect_figures` (MCP) or:
```bash
graph-digitizer pdf-inspect paper.pdf --out-dir ./work_extract --dpi 300 --json-out ./work_extract/inspect.json
```
- V0.3 detects both **English** (`Figure 1`, `Fig. 2a`, `Extended Data Fig. 1`, letter-spaced Wiley `FI G U R E 3`, `Supplementary Table S1`) and **Chinese** (`图1`, `图 2`, `图２`, `附图1`, `表1`, `表１`, `附表1`, `续表1`) captions while filtering prose mentions (`Figure 5 demonstrates...`, `图1中看出...`), and falls back to text-column parsing for three-line academic tables.
- Inspect the returned `figures` captions, `tables` CSV previews, and `page_previews` PNGs with your native vision.
- Select **only** the figures and tables that contain the data the user actually asked for (skip conceptual schematics, maps without legends, or irrelevant panels).
- For multi-panel figures (Panel a, b, c, d), crop each target panel cleanly at 350 DPI with `pdf_crop_panel` / `pdf-crop` (`--rect x0,y0,x1,y1` normalized `0..1`, generates `*_calib.png` automatically unless `--no-calib` is passed):
```bash
graph-digitizer pdf-crop paper.pdf --page 3 --rect 0.08,0.10,0.49,0.52 --out ./work_extract/fig2a.png --dpi 350
```

### Stage 2: Try the PDF Vector Fast-Path First (Zero Pixel Noise)
If `has_vector_paths` is `true` for the target figure or panel, run `pdf_extract_vector_plot` / `pdf-vector` first:
```bash
graph-digitizer pdf-vector paper.pdf --page 3 --rect 0.08,0.10,0.92,0.52 \
  --out-csv ./work_extract/fig2a.csv --verify ./work_extract/fig2a_verify.png \
  --json-out ./work_extract/fig2a_vector.json
```
- V0.3 vector extraction supports:
  - **Linear & automatic log-scale axes** (`x_scale`, `y_scale` in JSON output; scientific ticks like `10^n`, `10⁻²`, `10³`, commas, `%`, and vector minus signs);
  - **Vertical and horizontal vector bar charts** (`bar_orientation` in JSON output; including top X-axis depth profiles and filled thin-rect Origin/Illustrator axes);
  - **Colored, black, gray, white, and outlined vector bars** + **short (`>= 0.8 pt`), compound T-cap, colored, and filled-capsule error bars**;
  - **Straight, cubic Bezier (`op == "c"`), and monochrome dark curves** (while filtering faint pastel/transparent watermarks);
  - **Mixed bar + curve panels** (exports both with an `element_type` column; bar-only and curve-only CSV schemas stay unchanged).
- Only trust the vector output when `success=true` AND `y_fit_r2 >= 0.995` (and `x_fit_r2 >= 0.995` for continuous X axes) AND your native visual inspection of `fig2a_verify.png` confirms every bar, error bar, or curve matches the original figure.
- If `success=false` (scanned PDF, raster image, outlined-glyph tick labels, or complex layout), immediately proceed to Stage 3.

### Stage 3: Calibrate Axes With Pixel Ruler & Magnifier (Never Blind-Guess Pixels)
Generate a pixel-ruler calibration image with `chart_calibration_view` / `calib-view`:
```bash
graph-digitizer calib-view panel_a.png --out panel_a_calib.png
```
1. **View `panel_a_calib.png` with native vision.** Read:
   - X/Y axis quantities, units, scale (`linear` or `log`), and tick labels;
   - Legend mapping (which RGB swatch `C1, C2, ...` corresponds to which treatment/series);
   - Whether the auto-detected magenta `suggested_plot_box` aligns with the true axis lines;
   - Pixel bounding boxes (`[left, top, right, bottom]`) of any **in-plot legends, `R²/p` regression text, or panel letters (`(a)`)** to place in `exclude_boxes`.
2. **Use 2-tick calibration (`x_ticks` + `y_ticks`) whenever axis limits do not sit exactly on the frame corners.**
3. **Zoom in (`chart_zoom_region` / `zoom`, 4× magnifier)** on any uncertain tick mark, origin intersection, or boxplot whisker/median before extracting:
```bash
graph-digitizer zoom panel_a.png --box 40,420,140,520 --out origin_zoom.png --scale 4 --grid-step 10
```

### Stage 4: Run Deterministic Chart Extraction
Pick the exact extractor matching the chart geometry (`extract_chart_series` / `extract --type curve|bar|scatter|ribbon` or `digitize_agent_points` / `extract --type points`):

```bash
graph-digitizer extract panel_a.png --type bar --config job.json \
  --out-csv ./work_extract/panel_a.csv --verify ./work_extract/panel_a_verify.png
```

- **Curves (`--type curve`)**: Pass `series_list` with `name`, `color`, `tolerance` (`20–30` in `lab`, `55–80` in `rgb`), `samples`, `track_continuity`, and `exclude_boxes`.
- **Bar charts + error bars (`--type bar`)**: Supports `orientation` (`"vertical"` or `"horizontal"`), `baseline_data`, `detect_error_bars`, `error_bar_color`, `error_bar_tolerance`, `category_labels`, `exclude_boxes`, `bar_mode` (`"auto"`, `"filled"`, or `"outlined"` globally or per series for white/hollow bars), and `require_baseline_anchor` (`true` by default; set `false` for upper stacked segments).
- **Scatter plots (`--type scatter`)**: Pass `series_list`, optional `min_area`/`max_area`, `detect_error_bars`, and `exclude_boxes`.
- **Shaded CI/SD ribbons (`--type ribbon`)**: Extracts `(series, x, y_low, y_mid, y_high)` with optional `min_band_height`, `exclude_boxes`, and per-series `line_color` / `line_tolerance` / `max_internal_gap`.
- **Box plots / monochrome overlapping markers (`--type points` / `digitize_agent_points`)**: Use `zoom` on each group, read exact pixel coordinates with native vision, and pass `pixel_points` with optional `group` and `stat` (`min`/`q1`/`median`/`q3`/`max`) labels preserved in CSV/JSON.

#### V0.3 `job.json` Templates

**1) Outlined white + colored bar chart with legend masking (`--type bar`):**
```json
{
  "calibration": {
    "x_ticks": [[120, 0], [820, 100]],
    "y_ticks": [[540, 0], [90, 80]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "orientation": "vertical",
  "baseline_data": 0.0,
  "detect_error_bars": true,
  "require_baseline_anchor": true,
  "exclude_boxes": [[560, 95, 810, 185]],
  "series_list": [
    {"name": "Control", "color": [255, 255, 255], "bar_mode": "outlined", "tolerance": 25},
    {"name": "Warming", "color": [214, 39, 40], "bar_mode": "filled", "tolerance": 25}
  ],
  "category_labels": ["Forest", "Grassland", "Wetland"]
}
```

**2) Shaded 95% CI / SD ribbon (`--type ribbon`):**
```json
{
  "calibration": {
    "x_ticks": [[110, 2000], [860, 2020]],
    "y_ticks": [[520, -2.0], [80, 4.0]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "samples": 80,
  "min_band_height": 2,
  "exclude_boxes": [[130, 90, 340, 155]],
  "series_list": [
    {
      "name": "95% CI",
      "color": [185, 195, 205],
      "tolerance": 22,
      "line_color": [35, 35, 35],
      "line_tolerance": 25
    }
  ]
}
```

**3) Boxplot five-number summary via visual point reading (`--type points`):**
```json
{
  "calibration": {
    "x_ticks": [[120, 1], [680, 3]],
    "y_ticks": [[520, 0], [80, 100]],
    "x_scale": "linear",
    "y_scale": "linear"
  },
  "exclude_boxes": [[500, 85, 670, 150]],
  "pixel_points": [
    {"label": "CK_min", "group": "Control", "stat": "min", "x_pixel": 210, "y_pixel": 432},
    {"label": "CK_q1", "group": "Control", "stat": "q1", "x_pixel": 210, "y_pixel": 365},
    {"label": "CK_med", "group": "Control", "stat": "median", "x_pixel": 210, "y_pixel": 310},
    {"label": "CK_q3", "group": "Control", "stat": "q3", "x_pixel": 210, "y_pixel": 248},
    {"label": "CK_max", "group": "Control", "stat": "max", "x_pixel": 210, "y_pixel": 175}
  ]
}
```

### Stage 5: Mandatory Visual Verification Loop
**Always open `*_verify.png` with native vision before reporting numbers:**
- Verify the lime-green calibration box matches the stated `Xmin/Xmax/Ymin/Ymax` ticks.
- Verify any `exclude_boxes` (dashed orange `EXCL` overlays) cleanly cover in-plot legends/annotations without clipping real data.
- Verify extracted curves (cyan/yellow), ribbon envelopes, bar tops (magenta), numeric labels, and error-bar caps (red) sit squarely on the original graphic elements.
- If any point, bar, ribbon, or error bar deviates visibly, adjust calibration ticks, `roi`, `exclude_boxes`, `bar_mode`, or color `tolerance`, re-run, and re-inspect `*_verify.png`.
- Report final CSV/JSON paths along with figure source (PDF filename, page, figure/panel ID, axis units, extraction mode, and any points that could not be resolved reliably).

## Complete MCP Tool Reference (10 Tools)

When connected via stdio (`python -m graph_digitizer.mcp_server`), the server exposes:
1. `pdf_inspect_figures` — scan PDF captions (EN/ZH), crop figures, preview pages, extract native & three-line tables.
2. `pdf_crop_panel` — crop a panel at high DPI + optional `*_calib.png`.
3. `pdf_extract_vector_plot` — vector PDF extraction (linear/log axes, vertical/horizontal/white/outlined bars, compound/colored error bars, Bezier/monochrome curves, mixed panels).
4. `chart_calibration_view` — generate pixel-ruler + palette `*_calib.png`.
5. `chart_zoom_region` — 4× pixel magnifier with absolute coordinates.
6. `extract_chart_series` — raster extractor for `curve`, `bar`, `scatter`, and `ribbon` (supports `exclude_boxes`, `bar_mode`, `require_baseline_anchor`).
7. `digitize_agent_points` — pixel-to-data conversion preserving `group`/`stat` labels (supports `exclude_boxes`).
8. `image_info` — V0.1 compatible image metadata, plot box, and palette.
9. `extract_graph_data` — V0.1 compatible single-curve extractor.
10. `export_graph_data` — V0.1 compatible CSV/JSON exporter.
