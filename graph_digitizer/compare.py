"""Compare already digitized rows to a separate table, without making any corrections."""

from __future__ import annotations

from collections import Counter
import csv
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from io import StringIO
import json
import math
from pathlib import Path
import re

from . import __version__
from .core import write_records_csv

_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_OK = {"within", "confirmed_missing"}


def _number(raw: str) -> Decimal | None:
    text = raw.strip().replace("−", "-")
    if not _NUMBER.fullmatch(text):
        return None
    try:
        val = Decimal(text)
        if not math.isfinite(float(val)) or (val and not float(val)):
            return None
        return val
    except (InvalidOperation, OverflowError):
        return None


def _numeric(val: Decimal | None) -> float | None:
    if val is None:
        return None
    result = float(val)
    if not math.isfinite(result) or (val and not result):
        raise ValueError("Comparison result outside the finite numeric range")
    return result


def _label(s):
    return isinstance(s, str) and s.strip()


def _validate(config):
    if not isinstance(config, dict) or config.keys() - {"keys", "values", "status_column"}:
        raise ValueError("Comparison config accepts keys, values and status_column")
    keys = config.get("keys")
    metrics = config.get("values")
    if not isinstance(keys, dict) or not keys or not all(_label(a) and _label(b) for a, b in keys.items()):
        raise ValueError("keys must map reading identifiers to reference identifiers")
    if len(set(keys.values())) != len(keys):
        raise ValueError("Use distinct reference identifiers")
    if "status_column" in config and not _label(config["status_column"]):
        raise ValueError("status_column must be a nonempty column name")
    if not isinstance(metrics, list) or not metrics:
        raise ValueError("Supply a nonempty values list")
    seen = set()
    for m in metrics:
        if not isinstance(m, dict) or m.keys() - {"read", "reference", "unit", "abs_tol", "rel_tol"}:
            raise ValueError("Use read, reference, unit, abs_tol and optional rel_tol for each value")
        if not all(_label(m.get(k)) for k in ("read", "reference", "unit")):
            raise ValueError("Each value needs read, reference and unit")
        if m["read"] in seen or m["read"] in keys or m["reference"] in keys.values():
            raise ValueError("Value columns must differ from keys. Compare each reading column once.")
        seen.add(m["read"])
        for field, value in [("abs_tol", m.get("abs_tol")), ("rel_tol", m.get("rel_tol", 0))]:
            if type(value) not in (float, int) or value < 0 or not math.isfinite(value):
                raise ValueError(f"{field} must be finite and nonnegative")
    return keys, metrics


def _read(path, keys, required):
    """Use the same bytes for parsing and the source fingerprint. Keep row identifiers as text."""
    data = path.read_bytes()
    reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    rows = {}
    try:
        header = next(reader, [])
        if not header or not all(_label(k) for k in header) or len(set(header)) != len(header):
            raise ValueError(f"{path.name} requires unique, nonempty column names")
        if absent := set(required).difference(header):
            raise ValueError(f"{path.name} lacks required columns: {', '.join(sorted(absent))}")
        for values in reader:
            if not values:
                continue
            line = reader.line_num
            if len(values) != len(header):
                raise ValueError(f"Unexpected row width at {path.name} line {line}")
            row = dict(zip(header, values))
            key = tuple(row[k] for k in keys)
            if not all(map(_label, key)):
                raise ValueError(f"Empty identifier at {path.name} line {line}")
            if key in rows:
                raise ValueError(f"Duplicate identifier in {path.name} lines {rows[key][0]} and {line}")
            rows[key] = (line, row)
    except csv.Error as exc:
        raise ValueError(f"Invalid CSV in {path.name} at line {reader.line_num}: {exc}") from exc
    return rows, {"file": path.name, "sha256": sha256(data).hexdigest(), "row_count": len(rows)}


def _measure(left, right, status_column, metric):
    li, raw = left or (None, {})
    ri, ref = right or (None, {})
    actual = raw.get(metric["read"], "")
    expected = ref.get(metric["reference"], "")
    state = raw.get(status_column) if status_column else None
    a, b = _number(actual), _number(expected)
    diff = limit = None
    if left is None:
        state_out = "reference_only"
    elif right is None:
        state_out = "reading_only"
    elif state == "missing" and not actual.strip() and not expected.strip():
        state_out = "confirmed_missing"
    elif status_column and state != "read":
        state_out = "unresolved"
    elif not actual.strip() and not expected.strip():
        state_out = "both_blank"
    elif not actual.strip():
        state_out = "no_reading"
    elif not expected.strip():
        state_out = "no_reference"
    elif a is None or b is None:
        state_out = "invalid_number"
    else:
        diff = a - b
        limit = Decimal(str(metric["abs_tol"])) + abs(b) * Decimal(str(metric.get("rel_tol", 0)))
        state_out = "within" if abs(diff) <= limit else "outside"
    return {
        "reading_line": li,
        "reference_line": ri,
        "read_column": metric["read"],
        "reference_column": metric["reference"],
        "unit": metric["unit"],
        "reading": actual,
        "reference": expected,
        "difference": _numeric(diff),
        "absolute_difference": _numeric(abs(diff)) if diff is not None else None,
        "allowed": _numeric(limit),
        "status": state_out,
        "source_status": state,
    }


def _summary(rows):
    counts = Counter(row["status"] for row in rows)
    differences = [Decimal(str(r["difference"])) for r in rows if r["difference"] is not None]
    n = len(differences)
    worst = max(
        (r for r in rows if r["difference"] is not None), key=lambda r: r["absolute_difference"], default=None
    )
    return {
        "success": n > 0 and set(counts) <= _OK,
        "counts": dict(counts),
        "compared": n,
        "unresolved": len(rows) - n - counts["confirmed_missing"],
        "mean_difference": _numeric(sum(differences) / n) if n else None,
        "mean_absolute_difference": _numeric(sum(map(abs, differences)) / n) if n else None,
        "max_absolute_difference": worst["absolute_difference"] if n else None,
        "max_at": {k: v for k, v in worst.items() if k.startswith("key.")} if n else None,
    }


def _csv_safe(row):
    result = {}
    for key, value in row.items():
        if isinstance(value, str) and re.match(r"^[\s\ufeff]*[=+@-]", value) and _number(value) is None:
            value = "'" + value
        result[key] = value
    return result


def compare_readings(readings_csv, reference_csv, config, *, output_csv=None, report_html=None):
    """Match identifiers one-to-one, reporting incomplete, extra and out-of-tolerance observations."""
    keys, metrics = _validate(config)
    src, ref = Path(readings_csv).resolve(), Path(reference_csv).resolve()
    paths = [src, ref] + [Path(p).resolve() for p in (output_csv, report_html) if p]
    if len(paths) != len(set(paths)) or any(
        a.exists() and b.exists() and a.samefile(b) for i, a in enumerate(paths) for b in paths[i + 1 :]
    ):
        raise ValueError("Comparison inputs and outputs must be distinct files")
    status = config.get("status_column")
    observed, src_info = _read(
        src, keys, [*keys, *(v["read"] for v in metrics), *([status] if status else [])]
    )
    expected, ref_info = _read(ref, keys.values(), [*keys.values(), *(v["reference"] for v in metrics)])
    if not observed and not expected:
        raise ValueError("Both tables are empty")
    warnings = []
    same_contents = observed.keys() == expected.keys() and all(
        row == expected[key][1] for key, (_, row) in observed.items()
    )
    if src_info["sha256"] == ref_info["sha256"] or same_contents:
        warnings.append("Identical table contents. This cannot establish an independent check.")
    if not status and observed:
        columns = next(iter(observed.values()))[1].keys()
        if {"row_index", "column_index", "status"} <= columns and {"color_value", "printed_value"} & columns:
            status = "status"
        elif "status" in columns:
            warnings.append("A status column is present. Use status_column to check each cell.")
    order = list(observed) + [k for k in expected if k not in observed]
    summaries = {}
    rows = []
    # Decide boundary cases on decimal text before serializing the differences as JSON numbers.
    with localcontext() as ctx:
        ctx.prec = 80
        for metric in metrics:
            values = []
            for key in order:
                labels = {f"key.{name}": value for name, value in zip(keys, key)}
                values.append({**labels, **_measure(observed.get(key), expected.get(key), status, metric)})
            summaries[metric["read"]] = {"unit": metric["unit"], **_summary(values)}
            rows.extend(values)
    result = {
        "version": __version__,
        "success": all(v["success"] for v in summaries.values()),
        "review_required": True,
        "readings": src_info,
        "reference": ref_info,
        "same_contents": same_contents,
        "status_column": status,
        "matched_keys": len(observed.keys() & expected.keys()),
        "reading_only": len(observed.keys() - expected.keys()),
        "reference_only": len(expected.keys() - observed.keys()),
        "config": config,
        "metrics": summaries,
        "warnings": warnings,
        "records": rows,
        "record_count": len(rows),
        "output_csv": str(Path(output_csv).resolve()) if output_csv else None,
        "report_html": str(Path(report_html).resolve()) if report_html else None,
    }
    json.dumps(result, allow_nan=False)
    if output_csv:
        write_records_csv([_csv_safe(row) for row in rows], output_csv)
    if report_html:
        from .comparison_page import comparison_html

        dest = Path(report_html)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(comparison_html(result), encoding="utf-8", newline="\n")
    return result
