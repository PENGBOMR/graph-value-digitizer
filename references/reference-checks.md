# Check digitized values against a separate table

Use `compare` only after extraction. Start from a published data table, a separately verified label transcription or known synthetic values. Match variables, groups, summary statistics and units first. A second export of the same readings does not independently verify accuracy.

## Prepare the inputs

Export two UTF-8, comma-separated tables. Both need a header and one row per unique combination of identifiers. For a bar chart the measured table might contain the following rows.

```csv
category,series,value,err_plus
Hill,C,2.53,0.23
Hill,T,3.61,0.51
```

The reference table can use different names and any row order.

```csv
site,treatment,mean,upper_length
Hill,T,3.6,0.5
Hill,C,2.5,0.4
```

Use a separate configuration file such as `check.json`. Numbers here illustrate the format. Choose tolerances that reflect the calibrated scale and printed precision before inspecting the discrepancies.

```json
{
  "keys": {"category":"site", "series":"treatment"},
  "values": [
    {"read":"value", "reference":"mean", "unit":"mg/g", "abs_tol":0.05},
    {"read":"err_plus", "reference":"upper_length", "unit":"mg/g", "abs_tol":0.1}
  ]
}
```

```sh
graph-digitizer compare readings.csv reference.csv --config check.json --out-csv differences.csv --html comparison.html --json-out comparison.json
```

The example returns exit code 1. Both heights agree within 0.05 mg/g, but the upper length for the control differs by 0.17 mg/g. The comparison preserves all four checks and keeps each source unchanged. The MCP tool is `compare_digitized_readings(readings_csv, reference_csv, config, output_csv, report_html)`.

## Decide what to compare

- `keys` maps reading columns to reference columns. Match exact text including capitalization, spaces and leading zeros. Empty or duplicate identifiers stop the comparison. For multiple panels include a panel ID. Avoid order-based identifiers when row order is uncertain. Unlabeled scatter plots require separate identification. The tool never chooses a pair by proximity of the numbers being tested.
- `values` names each pair of data columns and its shared unit. Use a common unit before running the comparison. No scaling or statistical conversion is performed. Check a length against a length and an endpoint against an endpoint. Use a consistent definition of the standard error, including the sample count when values are missing.
- For signed difference `d = reading - reference`, the acceptance rule is `abs(d) <= abs_tol + rel_tol * abs(reference)`. Give a nonnegative `abs_tol` for each measure. Optional `rel_tol` is a fraction (0.01 means 1%). The default is 0. A zero reference uses only the absolute allowance. These allowances describe reading precision. They carry no statistical significance.
- For a grid, set `"status_column":"status"`. The original grid export columns also enable this check automatically. Only rows marked `read` enter numeric checks. A declared `missing` with both values blank counts as confirmed missing. A blank, conflict, ambiguous color or unmatched key needs review. Two blanks alone cannot verify a value.
- Input numbers can include a decimal point, sign and scientific notation. Preserve censored values and missing codes as text until their meaning is known. Percent signs, decimal commas, infinity and nonnumeric text are never silently converted. For percentages use the numeric column in the same percentage units on both sides.

## Read the report

`comparison.html` works offline in Chinese and English. It opens the rows that need attention and previews up to 100 rows per section. JSON and CSV retain all checks, including keys only present in one source. Use them for precise values and large tables. Line numbers refer to the last physical line of each CSV record, counting the header. The CSV adds an apostrophe to text that might become a spreadsheet formula. The JSON keeps the source strings.

`metrics` reports counts, signed and absolute mean differences, maximum absolute difference and the corresponding identifiers separately for each measure. Only numeric pairs with valid status enter these summaries. `warnings` flags identical tables even if their encoding or row order differs. Similarity to a reference cannot establish its provenance. Never silently replace a plotted value with a reference value.

Exit 0 means that every measure had at least one valid numeric pair, all compared pairs met their tolerances, and no unresolved rows remain. Exit 1 includes mismatches, missing identifiers on either side, invalid values and checks with no valid numbers. Exit 2 means invalid inputs or settings. Keep the settings, source tables and audit output in separate files.
