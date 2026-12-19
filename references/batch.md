# Batch digitization

Prepare a local UTF-8 JSON manifest. Every panel needs a unique id, a source path relative to the manifest (or absolute), and a type. Use validated pixel coordinates for each individual crop. All numbers below are examples.

```json
{
  "version": 1,
  "jobs": [
    {"id":"Fig 2a", "source":"article.pdf", "page":3, "rect":[0.08,0.10,0.49,0.52],
     "type":"pdf-vector", "metadata":{"unit":"kg","panel":"a"}},
    {"id":"Fig 2b", "source":"panel.png", "type":"points",
     "config":{
       "calibration":{"x_ticks":[[100,0],[500,4]],"y_ticks":[[400,0],[100,3]]},
       "pixel_points":[{"label":"Control","stat":"median","x_pixel":200,"y_pixel":180}],
       "expected_count":1
     }}
  ]
}
```

```sh
graph-digitizer batch panels.json --out-dir review
```

MCP exposes `digitize_batch(manifest_path, output_dir)`. Choose a fresh directory per run. For raster jobs use the [same config](chart-jobs.md) as `extract`, embedded inline without output paths. A PDF source with a raster type is cropped first. Supply the same one-based page, normalized rect and dpi as used for calibration (default 350 dpi, whole page). Vector jobs use 250 dpi by default and do not silently switch methods. For specific geometries add [vector options](vector-jobs.md) to the inline config. For [numeric grids](grid-jobs.md), keep selectable PDF labels and heatmap colors in separate jobs. Specify the DPI used during calibration. Keep one calibration per series on dual-axis panels.

Open `review.html` locally. Follow the verification image links and compare each with the source. Check warnings, counts and omitted bounds even on successful panels. `summary.json` indexes the numbered panel folders. Each contains `result.json`, plus `data.csv` and `verify.png` when available. For successful jobs, JSON retains the job, source file SHA-256, software version, metadata and calibration. The manifest snapshot preserves the supplied paths. Rerun from the original manifest location to resolve relative inputs.

## Resume or check a run

```sh
graph-digitizer batch panels.json --out-dir review-new --reuse-from review
graph-digitizer verify-run review-new --manifest panels.json
```

Use the original input manifest (relative paths start there). The earlier output can be an interrupted batch. A panel's `receipt.json` is written only after its data, images and JSON have been saved. Unchanged complete panels are copied into the new folder even if the order changed. The input bytes, job including id, code, runtime versions and result files must match. Missing receipts, partial extractions, changed files and adjusted settings cause a fresh extraction. The previous run stays intact. Decisions are separate and are never copied to a different review. Check `processing` and `reused_count` in the summary.

`verify-run` checks the saved files relative to the batch folder. Without `--manifest` it does not open original inputs. `integrity_ok` means files match the recorded digests. `all_panels_complete` refers to extraction status. Exit 1 covers changes and incomplete panels. An interrupted run without a final inventory can be resumed but not verified as a complete archive. Receipts detect accidental changes. They do not authenticate data or establish scientific validity.

MCP equivalents are `digitize_batch(..., reuse_from=...)` and `verify_digitization_run(directory, manifest_path)`.

## Using the offline reviewer

Open `review.html` with the numbered folders beside it. Each successful job has an unmarked `panel.png` and a `verify.png` of exactly the same size. The toolbar switches layers, adjusts opacity, zooms and resets the view. Click a table row to mark its image location. Click near a plotted point to find its row. The displayed cursor readings use the fitted axes. Do not use extrapolated cursor positions without checking against the source.

- Mark each panel as accepted, recheck, excluded or pending. Incomplete results cannot be accepted. These decisions belong to the current session until you choose **Save review**. Import the downloaded JSON to restore notes in that same batch. An unrelated review file is rejected.
- **Export accepted** creates a separate CSV containing only accepted panels, their source names, page numbers, review notes, source fingerprints and supplied metadata. This is a union of columns across different plot types. Separate incompatible variables or units before analysis. Text beginning with a formula prefix gets an apostrophe in this spreadsheet-oriented export. The original data files stay unchanged.
- The report includes the input data and may include sensitive filenames or metadata. Keep the entire directory local unless authorized to share it. Do not edit the generated files in place.

Exit 0 means every panel produced the requested data for review. Exit 1 means at least one panel was incomplete. Exit 2 indicates a command or manifest error. Invalid manifests and nonempty output folders are rejected before extraction. A failed panel does not suppress the rest. Do not pool partial results. Keep source paths and any private annotations local unless authorized to share them.
