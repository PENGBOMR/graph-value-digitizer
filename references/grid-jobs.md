# Numeric grids and heatmaps

Read the caption and legend first. A cell may print a mean while its color shows a change from a reference group. Extract the two quantities separately and keep their units and definitions. Never fill a missing printed label with an estimate from the background. These coordinates are examples.

## Printed PDF labels

```sh
graph-digitizer pdf-vector article.pdf --page 6 --rect 0.08,0.10,0.92,0.76 --dpi 200 --type matrix --config labels.json --out-csv printed.csv --verify printed.png --json-out printed.json --strict
```

```json
{
  "shape": [3, 4],
  "column_groups": ["Carbon", "Carbon", "Nitrogen", "Nitrogen"],
  "missing_cells": [[2, 4]],
  "metadata": {"figure":"2", "unit":"‰", "quantity":"Mean"}
}
```

- Use a crop with one grid, its row labels on the left and headings above or below it. Automatic discovery uses repeated PDF tile rectangles. Give the expected `shape` as rows then columns to catch omitted blocks. Some plots have unfilled outer rows or columns that geometry alone cannot recover. Use `roi` in crop pixels to limit automatic tile discovery.
- For a known regular grid, supply `image_size`, `grid_rect` and `shape` as below. For separated blocks or unequal gaps give `row_centers` and `column_centers` instead of `grid_rect`. Use the original crop coordinates, including all margins. Manual grids require the exact `image_size` and cannot use `roi`.
- Check the detected names. Supply `row_labels` or `column_labels` in image order when headers are rotated, combined, on the right or unclear. Use `column_groups` for repeated headings. Each list must have one item per row or column.
- `printed_text` preserves the extracted tokens with spaces normalized. `printed_value` is the displayed number. For `12%**` it is 12, with `printed_unit` equal to `%` and `annotation` equal to `**`. Interpret symbols only from the caption. The default decimal separator is a point. For decimal commas set `decimal_separator` to `","`. Grouping commas, inequalities, multiple measurements and unrecognized units require review.
- Confirm missing cells visually before listing their **one-based** row and column indices. A number where a missing cell was declared is a conflict. An unconfirmed blank, a conflict or an ambiguous string retains its place and source text with no numeric output. Scanned numbers and outlines without selectable text need visual transcription.

For an inline batch job use `"type":"pdf-vector"`, add `"chart_type":"matrix"` inside `config`, and include the PDF page, crop and DPI. The MCP tool is `pdf_extract_vector_plot` with `chart_type="matrix"`.

## Colors on a continuous scale

```sh
graph-digitizer extract grid.png --type heatmap --config colors.json --out-csv color.csv --verify color.png --json-out color.json --strict
```

```json
{
  "image_size":[640,440],
  "grid_rect":[120,80,520,380],
  "shape":[3,4],
  "row_labels":["A","B","C"],
  "column_labels":["Control","Low","Medium","High"],
  "missing_cells":[[2,4]],
  "color_quantity":"Change from control (K)",
  "colorbar":{
    "ticks":[[574,90,2],[574,220,0],[574,350,-2]],
    "check_ticks":[[574,155,1]],
    "scale":"linear"
  }
}
```

1. Use the original image, including the entire colorbar. `image_size` is width and height. `grid_rect` is the outer left, top, right and bottom of the cells, excluding labels. The equivalent centers in this example are `"row_centers":[130,230,330]` and `"column_centers":[170,270,370,470]`. A single supplied center has a five-pixel sampling width along that dimension. Prefer a rectangle when the full cell dimensions are known.
2. Choose a horizontal or vertical **continuous** scale. For each labeled position give `[x_pixel,y_pixel,value]` along a clean line through the gradient, clear of tick marks and borders. Two distinct ticks are required. Reserve at least one other tick for `check_ticks` when possible. Default maximum residual is 2 pixels. For log scales set `scale` to `log` and use positive data values. Never share one colorbar across blocks that use different scales.
3. Confirm all white or transparent cells. They can indicate zero, a legitimate pale level, or a missing measurement. List confirmed absences in `missing_cells`. Supply an empty list only after confirming none are missing. For nonwhite missing symbols also give explicit positions.
4. Inspect the outlined cells and reference circles in the overlay. Green indicates a reading, gray indicates declared missing data and orange indicates an unresolved cell. In the batch reviewer, filter the table by status and click a cell to locate its source. `expected_count` and `record_count` include all positions, even blanks. `read_count` includes numeric readings only.

The reader takes the dominant interior color, avoiding borders and small text. `dominant_fraction` measures how much of that interior resembles it. It compares the color against a strip through the calibrated legend in CIE L*a*b* using CIE76 distance. `strip_radius` defaults to 1 pixel on each side. `max_distance` defaults to 4. The match interval includes locations within 0.25 distance units of the best match. It records **color ambiguity only**. It is neither a statistical interval nor a bound on measurement error.

| Status | Interpretation |
|---|---|
| `read` | A single supported reading. An exact endpoint color has `at_limit=true` and can indicate saturation. |
| `missing` | Explicitly confirmed absence. No value is assigned. |
| `blank`, `conflict` | Check a white cell, missing text or a disagreement with the supplied missing list. |
| `ambiguous` | Multiple interpretations of the text or distinct positions with similar colors. |
| `edge`, `unmatched` | A near endpoint or no sufficiently close legend sample. No clamping or extrapolation. |
| `range_only` | A broad color plateau. Keep the limits without inventing a midpoint. |
| `mixed` | No dominant interior fill. Check grid position, text, patterns and overlaps. |

Use this method only for a continuous quantitative legend. A discrete or categorical legend needs its printed bins or categories. Cropping, compression, transparency, lighting and palette saturation can change estimates. Report sensible precision. For source data, prefer the published table when available.

The MCP tool is `extract_heatmap`. Batch jobs use `"type":"heatmap"` with the same config. A PDF source is rendered using the specified page, crop and DPI first.
