# Offline calibration and marking

Use this when a person needs to mark a small number of difficult points or intervals, correct a calibration, or sample exact colors. Automated extraction with a verified config is still available without opening the editor.

```sh
graph-digitizer calib-view panel.png --out work/ruler.png --picker work/pick.html --json-out work/view.json
```

The MCP tool `chart_calibration_view` accepts `picker_html`. For PDF images first run `pdf-crop` on one panel. Mark the saved crop and keep its DPI, page and crop rectangle. The calibration view contains extra margins. Never use that annotated view as the input image.

## Mark the source

Open `pick.html` locally in a modern browser. It embeds the decoded image, including any sensitive data in the original crop. It does not contact a server.

1. Select the reading mode. Under **X ticks**, choose the appropriate scale. Click the position of a printed tick line on the original, enter the value and select **Add**. Repeat for a distant tick. Reserve a third, independently identified tick as a check when available. Do the same under **Y ticks**. An axis with categories still needs positions, for example consecutive row numbers for the centers of a forest plot. Keep the true row names as labels.
2. Check the residuals in pixels. At least two fitted ticks per axis are required. The editor reports the largest discrepancy and checks the two-pixel default limit. A good fit cannot identify mislabeled units or detect all scale choices. Use the displayed units consistently, including any printed multiplier. For a logarithmic scale enter values on the original positive scale.
3. Click **Data** and choose the marks. Add each one separately. Drag to pan. Zoom with the buttons or Ctrl and the mouse wheel. Use the magnifier, pixel boxes and arrow keys to refine the current selection. Hold Shift with the arrows for 0.1 pixel steps. Decimal coordinates are for marking a center between pixels. They do not imply that much accuracy.
4. Use **Save draft** to continue later. It saves the committed marks and settings in a separate JSON file. Finish or clear an active mark first. **Load draft** checks the decoded image before applying the saved marks. A draft is specific to this editor. **Export job** downloads the extraction configuration.
5. Keep the downloaded configuration with the original image. Use the command shown at the bottom of the editor with the correct filenames. Choose new output paths. Check the values and the overlay before accepting them.

## Available reading modes

| Mode | What to mark |
|---|---|
| Marked points | Click the center and give it a label. For box plots use group and statistic names with unambiguous labels. |
| Intervals | Set horizontal or vertical orientation. Click the center. Select **End 1**, then click the first visible endpoint. Repeat with **End 2** only if visible. A single observed endpoint leaves the other blank. |
| Curve or scatter by color | Choose one solid interior pixel and a unique name per series. Check the RGB swatch. When same-colored marks overlap, use manual points or separate crops. |
| Bars by color | Set the direction and actual baseline, then choose a solid fill per series. Add outline, category and error line options to the exported config when required. |

```sh
graph-digitizer extract panel.png --type interval --config interval.json --out-csv work/data.csv --verify work/check.png --json-out work/result.json --strict
```

Use `points`, `curve`, `scatter` or `bar` in the command for the other modes. For more controls, see [single chart options](chart-jobs.md). For [batch extraction](batch.md) use the downloaded JSON object as the job's `config`. Keep `source_check`. It verifies the selected chart type, dimensions and SHA-256 of the decoded RGB pixels. A lossless copy with identical pixels works. Re-encoding, cropping or rendering a different image may require new marks. A matching image cannot confirm that the ticks or labels were chosen correctly.
