# Vector feature jobs

## Scatter plots, measured symbols and error lines

Choose `pdf-vector --type scatter` to measure symbols independently of fitted lines or connecting paths. This mode uses the original drawing operations in the PDF. It does not infer replicate counts or identify subjects from point labels.

```sh
graph-digitizer pdf-vector paper.pdf --page 4 --rect 0.12,0.32,0.55,0.72 --type scatter --config markers.json --dpi 300 --out-csv results/a.csv --verify results/a.png --json-out results/a.json
```

Without a config the reader looks for all supported shapes, with error-line detection off. To collect both horizontal and vertical error lines and select specific styles, use a config like this one.

```json
{
  "expected_count": 12,
  "error_axes": "xy",
  "min_marker_pt": 1,
  "max_marker_pt": 18,
  "series_list": [
    {"name":"Control","shape":"circle","hollow":true},
    {"name":"Warming","color":[204,51,33],"tolerance":8,"shape":"square"}
  ]
}
```

- Supported symbols are circle, square, diamond and triangle-up, triangle-down, triangle-left or triangle-right. The default size bounds are in PDF points (72 per inch). A style can restrict the shape, hollow fill, and RGB distance from the PDF ink color. Color after transparency blending may differ from PDF ink. Omit `series_list` on the first pass to see the detected styles.
- Choose `error_axes` from `none`, `x`, `y` or `xy`. A capped line or a symmetric centered stroke can define endpoints. Verify them before using `x_low`, `x_high`, `y_low` and `y_high`. Fields contain numeric limits in axis units, never distances from the estimate. Confirm the meaning (SE, SD, CI, range or other) from the original caption. On a log scale the endpoints may be asymmetric in data units even if symmetric on the page.
- `path_count` counts coinciding PDF paint operations. Outline and fill may be separate operations. Coincidence cannot establish sample size. Check suspicious overlaps against the original. `x_pt` and `y_pt` are page coordinates from the upper left.
- Small boxed text areas inside the plot are flagged and excluded as possible legends. Check orange masks. Use `"exclude_legends":false` to disable this, then provide `exclude_boxes` manually where necessary. Unboxed legends and unsupported marker shapes require particular attention.
- Both axes must be numeric for scatter plots. When the PDF combines graphics with a raster layer, the symbols may exist only in that layer. Use calibrated image extraction if the number, shape or positions of the recovered points disagree with the panel.

## Box plots

Select `pdf-vector --type box` for rectangular boxes. The default orientation is vertical. Use `"orientation":"horizontal"` for horizontal boxes. Only the value axis must be numeric. If the PDF labels are fragmented, supply `category_labels` in image order (left to right or top to bottom), one label per box. Labels are withheld if the counts disagree.

```json
{"chart_type":"box","orientation":"vertical","category_labels":["Control","Warm"],"expected_count":2}
```

Read `q1`, `median`, `q3`, `whisker_low` and `whisker_high` only after confirming the plot's convention. A full-width line inside the rectangle identifies a median candidate. A visible centered stem and cap identify each whisker. Means, notches and outliers are not automatically assigned. Use image-based `points` if the median overlaps an edge or a box has no matching cap.

## Selected curves and shaded bands

The default PDF mode reads curves and bars. For specific X positions or a shaded band, provide a named `series_list` with explicit PDF ink colors. For `--type curve` match the stroke. For `--type ribbon` match the fill before transparency blending and, when present, give the distinct centre line color. Tolerance is RGB distance (default 10). Set `min_span_pt` to restrict short paths. Paths that double back in X, step discontinuities and non-monotone polygon sides require separate handling.

```json
{
  "chart_type":"ribbon",
  "series_list":[{"name":"A","color":[26,145,165],"line_color":[18,69,121]}],
  "x_values":[1,2,5,7,9,10]
}
```

Omit `x_values` for the recovered geometry. With explicit X coordinates check `x_coverage` for missing and ambiguous positions. The reader interpolates within each visible path in displayed coordinates. A disconnected path starts a new `segment_id`. A band is defined by its two boundaries. If a separate centre line is absent, ambiguous or interrupted, `y_mid` is null. This differs from the older raster ribbon convention. Sampled geometry includes curve approximations and is not the original study data.

## Shared ticks and outlined labels

If labels are printed only on a neighboring panel, verify that the grid positions, axis spacing and units agree. Crop the panel with `pdf-crop` and supply the exact `image_size` [width, height] and a pixel calibration measured on this crop. Reuse the same page, rectangle and DPI for `pdf-vector`. These commands have different default DPIs. Specify the same DPI explicitly. Never transfer pixel positions across resized images.

```json
{
  "chart_type": "scatter",
  "image_size": [960,720],
  "calibration": {
    "x_ticks": [[80,0],[480,5],[880,10]],
    "y_ticks": [[640,0],[340,5],[40,10]],
    "x_check_ticks": [[280,2.5]],
    "y_check_ticks": [[190,7.5]]
  },
  "roi": [70,32,900,660],
  "exclude_boxes": [[725,45,870,118]],
  "metadata": {"panel":"b","x_unit":"day","y_unit":"mg"}
}
```

The manual calibration replaces embedded tick fitting. The default search region in this mode is the entire crop. Restrict `roi` to the plotting area. All four-element rectangles in a feature config are [left, top, right, bottom] in crop pixels. The separate command option `--rect` always uses fractions of the PDF page. If axes are broken or have different scales, process each span or series separately.

For MCP use `pdf_extract_vector_plot` with `chart_type` as an argument and the other fields inside `config`. For a batch job set `type` to `pdf-vector`, put `chart_type` inside `config`, and specify page, rect and dpi on the job itself.
