---
name: graph-value-digitizer
description: >-
  Extract calibrated data from scientific PDF figures, image plots, or native PDF tables.
  Use for curves, bands, bars, error bars, scatter plots, box plots, forest plots, heatmaps, numeric grids,
  multi-panel digitization, CSV reference checks, JSON and review overlays.
  Supports English and Chinese captions. 论文图表提数、曲线数字化、柱状图与误差棒、
  森林图、箱线图、置信带、散点提数、热图数字、色标估读、交互标定、手动取点、批量提取、源表核对、读数误差、Meta 分析图表读数、GetData、WebPlotDigitizer。
---

# Graph Value Digitizer

Use the printed table or labels when they give the requested values directly. Otherwise recover values from the axes and plotted geometry. Report the distinction. Never turn coordinates sampled along a drawn line into independent observations.

## Choose the input and tool

Run `python -B -m graph_digitizer.cli --version` **from the folder containing this file** to use this copy. Use absolute input and output paths when changing directories. The examples use the equivalent installed command `graph-digitizer`. If dependencies are missing, install the core with `python -m pip install -e .` in an appropriate environment. The GUI is optional. A local MCP server is available via `python -B -m graph_digitizer.mcp_server`.

- **PDF**. Inspect only relevant pages if known. Match the caption, units, footnotes, multipliers, and panel letter against the page preview. Check cell boundaries and column labels in extracted tables. Scans require visual reading or calibration.
- **Numeric grids or heatmaps**. Read [grid jobs](references/grid-jobs.md). Use `pdf-vector --type matrix` for selectable cell labels. Use `extract --type heatmap` for a continuous color scale and specify the quantity it represents. The printed number and the fill may encode different variables. Verify white cells individually. Preserve confirmed missing cells and annotations.
- **Image**. Go straight to calibration. Work on the original resolution. Use one crop per panel and one calibration per distinct pair of axes.
- **Several panels**. First calibrate and check a representative panel. Use `batch --reuse-from` with a fresh output directory to resume an interrupted run. Use `verify-run <directory> --manifest <original-manifest>` to check the sources and recorded outputs. See [batch jobs](references/batch.md) for a reproducible manifest, per-panel outputs and the offline review index.
- **Printed statistical intervals or box plots**. Check the caption before assigning statistical meaning. See [chart jobs](references/chart-jobs.md) for input examples, units and missing endpoints.

## PDF panels

```sh
graph-digitizer pdf-inspect paper.pdf --pages 2,3 --out-dir work --json-out work/inspect.json
graph-digitizer pdf-vector paper.pdf --page 3 --rect 0.08,0.10,0.49,0.52 --out-csv work/a.csv --verify work/a_verify.png --json-out work/a.json
```

Pages start at 1. The rectangle is left, top, right, bottom in fractions of the page. Include tick labels, any exponent, and just the target panel. MCP equivalents are `pdf_inspect_figures` and `pdf_extract_vector_plot`.

For rectangular box plots try `pdf-vector --type box`. For a specific curve or a shaded interval, select `--type curve` or `--type ribbon` with explicit ink colors. Use `x_values` for requested time points, depths or doses on either vector or raster curves. Inspect `x_coverage` for gaps and overlaps.

For scatter plots and lines with symbols, use `pdf-vector --type scatter` to separate the printed markers from any fitted curve. For plots sharing ticks across panels, manual calibration can also be used with PDF geometry. See [vector job examples](references/vector-jobs.md) for error lines, masks and crop coordinates.

Try vectors on plots with selectable ticks and vector paths. Check `success`, `axis_diagnostics`, tick values, axis sides, scale, offset, multiplier and the overlay. Require a fit for each numeric axis (R² at least 0.995). Two positive ticks alone cannot distinguish linear and log scales. Check the reported minor ticks, or calibrate manually when unresolved. A high R² cannot verify the units or the series assignment. If a numeric axis is missing, competing scales exist or the overlay misses an element, calibrate it separately.

```sh
graph-digitizer pdf-crop paper.pdf --page 3 --rect 0.08,0.10,0.49,0.52 --out work/a.png --dpi 350
```

`pdf_crop_panel` also produces a calibration view. Save the page, rectangle and DPI. Changing any of them changes the pixels.

## Calibrate images

```sh
graph-digitizer calib-view panel.png --out work/calib.png --json-out work/palette.json
graph-digitizer zoom panel.png --box 40,420,140,520 --out work/origin.png --scale 4
```

For interactive work, generate an [offline picker](references/offline-picker.md) with `calib-view panel.png --out work/ruler.png --picker work/pick.html`. It marks ticks, points, one- or two-sided intervals and series colors. Keep the exported `source_check` when running a job. Use the same original image. For unattended extraction, read the ruler and prepare a config directly.

Open the ruler and any needed magnified areas (`chart_calibration_view`, `chart_zoom_region`). Use original-image pixel coordinates from the rulers. X increases rightward and Y downward. Keep labels and units with their series. Mask legends and annotations with `exclude_boxes`.

Supply at least two distinct [pixel, value] pairs per axis. Prefer widely spaced ticks plus another printed tick for an independent check. Use `x_scale` or `y_scale` set to `log` for positive logarithmic axes. Enter actual displayed values including any multiplier. Descending axes are supported. Split broken axes at their breaks, and extract each side of a dual axis separately with its own series. Never apply one calibration across incompatible scales.

## Extract and verify

```sh
graph-digitizer extract panel.png --type curve --config job.json --out-csv work/data.csv --verify work/verify.png --json-out work/result.json
```

Use `--strict` on `extract` and `pdf-vector` in scripts that need an exit code for incomplete extraction. Partial results still require inspection.

Choose `curve`, `ribbon`, `bar` or `scatter` for colored geometry (`extract_chart_series`). Use `points` for marked locations (`digitize_agent_points`) and `interval` for point estimates with bounds (`digitize_agent_intervals`). Try `interval_style` for distinct filled markers with same-color capped lines. For overlapping, incomplete or multicolor intervals supply `pixel_intervals`. Read the relevant [configuration examples](references/chart-jobs.md) before preparing a job. Use distinct output names for each attempt.

1. Inspect the returned status, counts, tick residuals and warnings. Check for missing groups, duplicate markers, and gaps. When a curve has multiple segments, preserve segment IDs and leave the gaps open. A generated overlay still needs a visual check.
2. Open each verification image alongside its source. Check reference ticks, axis direction, masks, legend colors, bar ends, interval caps, and the first, middle and last visible values of each series. Check a non-reference tick or printed value independently where available. For tables compare headers and cells with the page. For grids inspect the row and column order, the legend, cell statuses and read_count.
3. Correct bad calibration, colors, crop or masks and inspect again. If a feature remains ambiguous, leave it missing and identify it. Do not infer a missing error bound, convert a whisker to an extreme, or treat a band's geometric centre as the reported mean.
4. For a batch, open `review.html` with all numbered folders beside it. Switch between original and overlay and locate rows on the plot. Notes and decisions can be saved and imported as a separate review JSON. A successful extraction is still pending until reviewed. Do not mark panels accepted on behalf of a user who asked to review them personally.
5. When an independent reference exists, use [reference checks](references/reference-checks.md) after extraction. Match the group identifiers, units and statistic first. Set tolerances from chart resolution or printed precision. Report unmatched groups and discrepancies independently for each variable. Never use reference numbers to choose a label by proximity and then claim independent agreement.
6. Deliver CSV, JSON and overlay paths with the source, page, panel, units, method, any unresolved points and the scope of visual checks. Distinguish graphical reading precision from study uncertainty. Round to the precision supported by the chart.
