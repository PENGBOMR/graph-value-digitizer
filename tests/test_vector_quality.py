"""Numerical and refusal checks for vector calibration using generated PDFs."""

import csv
import json
from pathlib import Path

from matplotlib.figure import Figure
import numpy as np
import pytest

from graph_digitizer.pdf_extract import _fit_axis_auto, extract_pdf_vector_plot


def test_parenthesized_axis_units_are_flagged_without_rescaling(tmp_path):
    fig, ax, x, y = _curve()
    ax.plot(x, y)
    ax.set_xlabel("Iterations (1e4)")
    pdf = tmp_path / "units.pdf"
    fig.savefig(pdf)
    result = extract_pdf_vector_plot(pdf, 1)
    assert result["success"]
    assert any("1e4" in w for w in result["axis_diagnostics"]["warnings"])
    assert max(p["x"] for p in result["curves"]) == pytest.approx(100, abs=0.01)


def _curve():
    fig = Figure(figsize=(6, 4))
    ax = fig.subplots()
    x = np.linspace(0, 100, 21)
    return fig, ax, x, 20 + 0.5 * x


@pytest.mark.parametrize("mathtext", [False, True])
@pytest.mark.parametrize("mode", ["scale", "offset", "opposite_sides"])
def test_restore_axis_annotation_before_export(tmp_path: Path, mathtext: bool, mode: str):
    fig, ax, x, y = _curve()
    if mode != "offset":
        x *= 1e-8
        y *= 1e7
        if mode == "opposite_sides":
            ax.xaxis.tick_top()
            ax.yaxis.tick_right()
    else:
        x -= 1e7
        y += 1.25e7
    ax.plot(x, y)
    ax.ticklabel_format(useMathText=mathtext)
    pdf = tmp_path / "values.pdf"
    fig.savefig(pdf)
    out = tmp_path / "values.csv"
    result = extract_pdf_vector_plot(pdf, 1, output_csv=out)
    assert result["success"], result
    json.dumps(result, allow_nan=False)
    diagnostics = result["axis_diagnostics"]
    if mode != "offset":
        assert diagnostics["x"]["multiplier"] == pytest.approx(1e-6)
        assert diagnostics["y"]["multiplier"] == pytest.approx(1e8)
    else:
        assert diagnostics["x"]["offset"] == -1e7
        assert diagnostics["y"]["offset"] == 1.25e7
    with out.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for axis, source in (("x", x), ("y", y)):
        info = diagnostics[axis]
        assert info["position_source"] == "tick_marks"
        assert info["max_residual_pt"] < 0.001
        assert sum(t["used"] for t in info["ticks"]) == result[f"{axis}_ticks_used"]
        # Bound the absolute error by the plotted span, even when the
        # additive offset is orders of magnitude larger than that span.
        tolerance = np.ptp(source) * 1e-5
        np.testing.assert_allclose([p[axis] for p in result["curves"]], source, rtol=0, atol=tolerance)
        np.testing.assert_allclose([float(r[axis]) for r in rows], source, rtol=0, atol=tolerance)


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("problem", ["missing", "conflict"])
def test_no_curve_export_with_missing_or_conflicting_ticks(tmp_path: Path, axis: str, problem: str):
    fig, ax, x, y = _curve()
    ax.plot(x, y)
    if problem == "missing":
        (ax.set_xticks if axis == "x" else ax.set_yticks)([])
    elif axis == "x":
        ax.twiny().plot(50 * x, y, color="red")
    else:
        ax.twinx().plot(x, 50 * y, color="red")
    pdf = tmp_path / "unresolved.pdf"
    fig.savefig(pdf)
    out = tmp_path / "wrong.csv"
    result = extract_pdf_vector_plot(pdf, 1, output_csv=out)
    assert not result["success"] and not out.exists()
    assert not result.get("curves")
    info = result["axis_diagnostics"][axis]
    if problem == "missing":
        assert info["ticks_used"] == 0
    else:
        assert info["conflicting_axis"]["ticks_used"] >= 3


@pytest.mark.parametrize("mathtext", [False, True])
def test_never_apply_half_a_compound_offset(tmp_path: Path, mathtext: bool):
    fig, ax, x, y = _curve()
    ax.plot(x, 1e-2 + 1e-9 * y)
    ax.ticklabel_format(useMathText=mathtext)
    pdf = tmp_path / "compound.pdf"
    fig.savefig(pdf)
    result = extract_pdf_vector_plot(pdf, 1)
    assert not result["success"] and "annotation" in result["reason"]


def test_narrow_log_range_beats_acceptable_linear_fit(tmp_path: Path):
    fig, ax, x, y = _curve()
    values = 1.1 ** (y / 25)
    ax.semilogy(x, values)
    ax.set_yticks([1, 1.1, 1.21, 1.331], ["1", "1.1", "1.21", "1.331"])
    ax.set_ylim(1.331, 1)
    pdf = tmp_path / "narrow_log.pdf"
    fig.savefig(pdf)
    result = extract_pdf_vector_plot(pdf, 1)
    assert result["success"] and result["y_scale"] == "log", result
    np.testing.assert_allclose([p["y"] for p in result["curves"]], values, rtol=1e-5)


def test_identical_sides_and_two_tick_warning_preserve_source(tmp_path: Path):
    fig, ax, x, y = _curve()
    ax.plot(x, y)
    ax.set_xticks([0, 100])
    ax.tick_params(axis="y", right=True, labelright=True)
    pdf = tmp_path / "mirrored.pdf"
    fig.savefig(pdf)
    source = tmp_path / "verify_raw.png"
    source.write_bytes(b"original file")
    overlay = tmp_path / "verify.png"
    result = extract_pdf_vector_plot(pdf, 1, verify_image=overlay)
    assert result["success"] and result["x_ticks_used"] == 2
    assert result["axis_diagnostics"]["warnings"]
    assert overlay.read_bytes().startswith(b"\x89PNG")
    assert source.read_bytes() == b"original file"


def test_axis_comparison_keeps_contradictory_ticks_and_small_units():
    for labels in [[0, 1, 10, 100, 1000], [0, 1, 2, 30]]:
        fit = _fit_axis_auto([(i * 50, v) for i, v in enumerate(labels)])
        assert fit is None or fit[2] < 0.995
    tiny = _fit_axis_auto([(0, 1e-18), (50, 2e-18), (100, 3e-18)])
    assert tiny is not None and tiny[-1] == "linear"
    assert tiny[0] == pytest.approx(2e-20, rel=1e-8, abs=0)


@pytest.mark.parametrize("horizontal", [True, False])
@pytest.mark.parametrize("inverted", [True, False])
def test_vector_error_endpoints_in_data_units(tmp_path: Path, horizontal: bool, inverted: bool):
    fig = Figure(figsize=(6, 4))
    ax = fig.subplots()
    groups = ["Both", "Upper", "Lower"]
    values = [40, 50, 60]
    errors = [[3, 0, 8], [6, 9, 0]]
    if horizontal:
        ax.barh(groups, values, xerr=errors, capsize=4)
    else:
        ax.bar(groups, values, yerr=errors, capsize=4)
    limits = (100, 0) if inverted else (0, 100)
    (ax.set_xlim if horizontal else ax.set_ylim)(*limits)
    pdf = tmp_path / "errors.pdf"
    fig.savefig(pdf)
    out = tmp_path / "errors.csv"
    result = extract_pdf_vector_plot(pdf, 1, output_csv=out, verify_image=tmp_path / "verify.png")
    assert result["success"], result
    bars = {b["category"]: b for b in result["bars"]}
    assert bars["Both"]["err_plus"] == pytest.approx(6, abs=1e-4)
    assert bars["Both"]["err_minus"] == pytest.approx(3, abs=1e-4)
    assert bars["Upper"]["err_high"] == pytest.approx(59, abs=1e-4)
    assert bars["Lower"]["err_low"] == pytest.approx(52, abs=1e-4)
    assert {"err_low", "err_minus"}.isdisjoint(bars["Upper"])
    assert {"err_high", "err_plus"}.isdisjoint(bars["Lower"])
    with out.open(encoding="utf-8-sig", newline="") as stream:
        rows = {row["category"]: row for row in csv.DictReader(stream)}
    assert rows["Upper"]["err_low"] == rows["Upper"]["err_minus"] == ""
    assert rows["Lower"]["err_high"] == rows["Lower"]["err_plus"] == ""
