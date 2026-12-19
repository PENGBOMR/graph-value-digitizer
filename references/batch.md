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

MCP exposes `digitize_batch(manifest_path, output_dir)`. Choose a fresh directory per run. For raster jobs use the [same config](chart-jobs.md) as `extract`, embedded inline without output paths. A PDF source with a raster type is cropped first. Supply the same one-based page, normalized rect and dpi as used for calibration (default 350 dpi, whole page). Vector jobs use 250 dpi by default and do not silently switch methods. For specific geometries add [vector options](vector-jobs.md) to the inline config. Specify the DPI used during calibration. Keep one calibration per series on dual-axis panels.

Open `review.html` locally. Follow the verification image links and compare each with the source. Check warnings, counts and omitted bounds even on successful panels. `summary.json` indexes the numbered panel folders. Each contains `result.json`, plus `data.csv` and `verify.png` when available. For successful jobs, JSON retains the job, source file SHA-256, software version, metadata and calibration. The manifest snapshot preserves the supplied paths. Rerun from the original manifest location to resolve relative inputs.

Exit 0 means every panel produced the requested data for review. Exit 1 means at least one panel was incomplete. Exit 2 indicates a command or manifest error. Invalid manifests and nonempty output folders are rejected before extraction. A failed panel does not suppress the rest. Do not pool partial results. Keep source paths and any private annotations local unless authorized to share them.
