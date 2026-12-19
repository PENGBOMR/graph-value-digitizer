# Raster job examples

Replace every example coordinate and color with measurements from the actual crop. The axis values and labels below are illustrative. The suggested plot box is only a starting point.

## Coordinates and review

Use `x_ticks` and `y_ticks` inside `calibration`. Two pairs define a mapping. Three or more fit pixel position against printed value (or its logarithm) by least squares. `x_check_ticks` and `y_check_ticks` are held out of the fit. The default maximum absolute residual is 2 original pixels per tick, set by `max_residual_px`. Inspect incorrect labels, scale and crop before retrying. This threshold is a reading tolerance, not a confidence interval. `axis_diagnostics` reports signed pixel residuals, units per pixel for linear axes or a factor per pixel for logarithmic axes.

The outermost fit ticks define the default extraction region. Supply `roi` as [left, top, right, bottom] to extend or restrict it. A wider region requires extrapolation. Use `expected_count` for a known total number of rows. `success` is false for a missing series, an empty result or a count mismatch. Partial rows remain available for inspection. Always inspect `warnings`. `metadata` is a JSON object for panel identifiers, units and the caption's definition of each interval.

## Forest plot or asymmetric error bars

Use `--type interval`. For separated, filled square or round markers connected to two visible caps of the same color, use `"interval_style": {"color":[8,79,120], "tolerance":30, "labels":["Study A","Study B"]}` in place of `pixel_intervals` in the example below. The tolerance is Euclidean RGB distance. Supply `roi` to exclude text and legends. The default region is the whole image. List labels top to bottom for horizontal intervals or left to right for vertical intervals. Ambiguous components or a count mismatch prevent automatic labeling.

For missing caps, mixed colors, hollow markers or overlapping rows, magnify the image and supply the centre and visible caps manually. The JSON output for points and intervals includes `one_pixel_ranges` in record order. Each pair gives the values obtained by moving that position one pixel either way, holding calibration fixed. These bounds measure sensitivity to reading position. They do not estimate sampling error.

```json
{
  "metadata": {"panel":"2b", "x_unit":"ratio", "interval":"95% CI as labeled"},
  "calibration": {
    "x_scale": "log",
    "x_ticks": [[100,0.25],[300,1],[500,4]],
    "x_check_ticks": [[200,0.5],[400,2]],
    "y_ticks": [[50,1],[150,3]]
  },
  "orientation": "horizontal",
  "pixel_intervals": [
    {"label":"Study A","x_pixel":300,"y_pixel":50,"start_pixel":200,"end_pixel":450},
    {"label":"Study B","x_pixel":400,"y_pixel":100,"start_pixel":350}
  ]
}
```

The endpoints are absolute X pixels for horizontal intervals or Y pixels for vertical intervals. The order is arbitrary. One missing endpoint stays null, including on a reversed axis. Never use a truncation arrow as a cap. For categorical rows, keep `label` and use explicit row indices for the nonnumeric coordinate. Report `estimate`, `low`, `high` and units. Only call an interval a confidence interval if the source says so.

## Read only the requested X positions

For raster curves or ribbons, replace `samples` with `"x_values": [0, 7, 14, 28]` in axis units. Each position must be distinct. The reader checks the original columns before sampling. Interpolation follows the displayed trace in linear or logarithmic coordinates, within a single segment. A row describes a plot reading, never a study replicate. Each series lists missing or ambiguous X positions in `x_coverage`. Partial coverage sets `success` to false.

With `x_values` the default frame inset is zero to keep endpoints. Other jobs normally exclude two pixels at the edges to avoid dark axes. Set `frame_inset` in original pixels to override it. Inspect any point sitting on an axis or tick line.

For raster ribbons check `mid_source` in JSON. A visible centre line is labeled `line`, a pixel midpoint `geometric`, and a mixture `mixed`. The original five-column CSV format is preserved unless `x_values` or segmentation adds fields. Never substitute a geometric midpoint for a measured central estimate.

## Curves and scatter

```json
{
  "calibration": {
    "x_ticks": [[80,0],[380,5],[680,10]],
    "y_ticks": [[480,0],[80,100]],
    "y_check_ticks": [[280,50]]
  },
  "samples": 101,
  "color_space": "lab",
  "series_list": [{"name":"Control","color":[35,112,165],"tolerance":18,"max_gap":0}]
}
```

- Use `--type curve` for lines. Set `samples` to null for native visible columns. With resampling, skipped regions can reduce the row count. For curves and bands, `max_gap` per series is the number of missing pixel columns to bridge (default 0). Keep gaps for absent observations. Masks take precedence. Distinct spans can have a `segment_id`. Do not connect them in downstream plots. From 0.12 the single-curve MCP tool `extract_graph_data` also preserves gaps unless a positive `max_gap` is specified. The desktop viewer uses the segmented default. The `x,y` CSV gains a `segment_id` column for disconnected runs.
- For `--type scatter`, remove `samples` and `max_gap`. Use `min_area` and `max_area` in pixels to constrain marker sizes. Specify `detect_error_bars` explicitly (legacy MCP defaults to true, CLI to false).
- For bars, the default `edge_mode` of `auto` looks for a consistent dark border on a colored fill and uses the border center. Use `edge_mode` of `fill` in a series to keep the original last fill pixel. Check any outlines against the image. Set `orientation`, the actual `baseline_data` (positive for log axes), and `category_labels` in image order. Check for shifted labels if a bar is missing. Stacked segment tips give cumulative values. Use `require_baseline_anchor: false` only when the segment lies above the baseline.
- For bands, `line_color` targets a visible centre line. Without a match `y_mid` can represent the geometric midpoint in pixel space. Do not report a central estimate without checking the line. For box plots, use whisker labels until the figure defines the whiskers.

## Bars, bands and points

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

**3) Boxplot whiskers and quartiles via visual point reading (`--type points`):**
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
    {"label": "CK_lower", "group": "Control", "stat": "lower_whisker", "x_pixel": 210, "y_pixel": 432},
    {"label": "CK_q1", "group": "Control", "stat": "q1", "x_pixel": 210, "y_pixel": 365},
    {"label": "CK_med", "group": "Control", "stat": "median", "x_pixel": 210, "y_pixel": 310},
    {"label": "CK_q3", "group": "Control", "stat": "q3", "x_pixel": 210, "y_pixel": 248},
    {"label": "CK_upper", "group": "Control", "stat": "upper_whisker", "x_pixel": 210, "y_pixel": 175}
  ]
}
```
