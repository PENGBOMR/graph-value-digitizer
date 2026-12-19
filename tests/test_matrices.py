"""Printed labels and color scales encode different quantities, sometimes on the same figure."""

from __future__ import annotations

import csv
import json
import re

import numpy as np
from PIL import Image
import pymupdf
import pytest

from graph_digitizer.batch import run_batch
from graph_digitizer.cli import main
from graph_digitizer.jobs import run_chart
from graph_digitizer.mcp_server import extract_heatmap, pdf_extract_vector_plot
from graph_digitizer.pdf_extract import extract_pdf_vector_plot
from graph_digitizer.receipts import verify_run


def printed(tmp_path, texts=("0 **", "-1.2", "", "13.5%", "1e-2", "7"), tiles=True):
    """Each printed value sits over the same color. One cell has no text."""
    pdf = tmp_path / "格内数字.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=310, height=210)
        page.insert_text((70, 27), "99  Report", fontsize=11)
        for idx, text in enumerate(texts):
            i, j = divmod(idx, 3)
            x, y = 70 + 70 * j, 70 + 40 * i
            if tiles:
                page.draw_rect(
                    [x, y, x + 70, y + 40], color=(0.5, 0.5, 0.5), fill=(0.67, 0.79, 0.88), width=0.2
                )
            if j == 0:
                page.insert_text((26, y + 23), ("A", "B")[i], fontsize=10)
            if i == 0:
                page.insert_text((x + 30, y - 8), ("I", "J", "K")[j], fontsize=12)
            if text:
                page.insert_text(
                    (x + 35 - pymupdf.get_text_length(text, fontsize=10) / 2, y + 23), text, fontsize=10
                )
        doc.save(pdf)
    return pdf


@pytest.mark.parametrize("full_top", [False, True])
def test_full_headers_are_not_mixed_with_legend_ticks(tmp_path, full_top):
    source = tmp_path / "two-sides.pdf"
    with pymupdf.open() as doc:
        p = doc.new_page(width=350, height=255)
        for j in range(3):
            x = 50 + j * 90
            if full_top or j != 0:
                p.insert_text((x + 42, 79), str(10 * j), fontsize=10)
            p.insert_text((x + 18, 193), ["Low dose", "Mid dose", "High dose"][j], fontsize=10)
            for i in range(2):
                y = 85 + i * 40
                p.draw_rect([x, y, x + 90, y + 40], fill=(1, 0.6, 0.5))
                p.insert_text((x + 30, y + 25), str(3 * i + j))
        doc.save(source)
    out = extract_pdf_vector_plot(source, 1, chart_type="matrix", config={"shape": [2, 3]})
    expected = [None] * 3 if full_top else ["Low dose", "Mid dose", "High dose"]
    assert [r["column_label"] for r in out["records"]] == expected * 2
    if full_top:
        assert any("labels are unresolved" in w for w in out["warnings"])


def test_printed_cell_labels_keep_true_zero_stars_missing_and_percent(tmp_path):
    pdf = printed(tmp_path)
    dest = tmp_path / "读数.csv"
    config = {"shape": [2, 3], "missing_cells": [[1, 3]], "expected_count": 6}
    out = pdf_extract_vector_plot(
        str(pdf),
        1,
        chart_type="matrix",
        config=config,
        output_csv=str(dest),
        verify_image=str(tmp_path / "overlay.png"),
        dpi=144,
    )
    assert out["success"] and out["grid_source"] == "pdf_tiles"
    assert out["status_counts"] == {"read": 5, "missing": 1}
    a, b, c, d, e, f = out["records"]
    assert [(r["row_label"], r["column_label"]) for r in out["records"]] == [
        (x, y) for x in "AB" for y in "IJK"
    ]
    assert a["printed_value"] == 0 and a["annotation"] == "**" and a["printed_text"].endswith("**")
    assert b["printed_value"] == -1.2
    assert c["printed_value"] is None and c["status"] == "missing"
    assert d["printed_value"] == 13.5 and d["printed_unit"] == "%"
    assert e["printed_value"] == 0.01 and f["printed_value"] == 7
    assert a["x_pixel"] == pytest.approx(210) and f["y_pixel"] == pytest.approx(260)
    assert out["image_size"] == [620, 420] and not out["warnings"]
    with dest.open(encoding="utf8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    assert len(rows) == 6 and rows[2]["printed_value"] == "" and float(rows[0]["printed_value"]) == 0
    with Image.open(tmp_path / "overlay.png") as image:
        assert list(image.size) == out["image_size"]


def test_missing_flag_over_number_preserves_source_and_reports_conflict(tmp_path):
    path = printed(tmp_path)
    result = extract_pdf_vector_plot(path, 1, chart_type="matrix", config={"missing_cells": [[1, 1]]})
    assert not result["success"] and result["read_count"] == 4
    assert result["status_counts"] == {"read": 4, "blank": 1, "conflict": 1}
    zero = result["records"][0]
    assert zero["printed_value"] is None and "0" in zero["printed_text"]


@pytest.mark.parametrize(
    ("text", "decimal", "expected"),
    [
        ("1,23", ",", 1.23),
        ("1,000", ".", None),
        ("1.1", ",", None),
        ("12 %", ".", 12),
        ("0.00*", ".", 0),
        ("- 8.3", ".", -8.3),
        ("1.3 4.1", ".", None),
        ("<0.1", ".", None),
        ("-", ".", None),
        ("NA", ".", None),
        ("0 +/- 1", ".", None),
        ("1e999", ".", None),
        ("1e-999", ".", None),
        ("0e-7", ".", 0),
        ("**", ".", None),
        ("1,2,3", ",", None),
    ],
)
def test_one_printed_number_only(tmp_path, text, decimal, expected):
    path = printed(tmp_path, (text, "1", "2", "3", "4", "5"))
    res = extract_pdf_vector_plot(path, 1, chart_type="matrix", config={"decimal_separator": decimal})
    a = res["records"][0]
    assert a["printed_text"]
    assert a["printed_value"] == expected
    assert a["status"] == ("ambiguous" if expected is None else "read")


def test_text_without_filled_tiles_needs_explicit_grid(tmp_path):
    path = printed(tmp_path, tiles=False)
    with pytest.raises(ValueError, match="repeated PDF tiles"):
        extract_pdf_vector_plot(path, 1, chart_type="matrix")
    config = dict(
        image_size=[310, 210],
        grid_rect=[70, 70, 280, 150],
        shape=[2, 3],
        missing_cells=[[1, 3]],
        column_labels=["A", "A", "B"],
        row_labels=["甲", "乙"],
        column_groups=["G1", "G2", "G2"],
    )
    out = extract_pdf_vector_plot(path, 1, dpi=72, chart_type="matrix", config=config)
    assert out["success"] and out["grid_source"] == "manual" and not out["warnings"]
    assert out["records"][3]["row_label"] == "乙" and out["records"][1]["column_group"] == "G2"
    assert out["records"][0]["printed_value"] == 0
    with pytest.raises(ValueError, match="image_size"):
        extract_pdf_vector_plot(path, 1, dpi=150, chart_type="matrix", config=config)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"shape": [2, 4]}, "expected shape"),
        ({"decimal_separator": " "}, "decimal_separator"),
        ({"calibration": {}}, "Unsupported matrix"),
        ({"colorbar": {}}, "Unsupported matrix"),
        ({"column_groups": ["X"]}, "column_groups"),
        ({"row_labels": ["G", ""]}, "row_labels"),
        ({"missing_cells": [[2, 4]]}, "one-based"),
        ({"expected_count": False}, "positive integer"),
        (
            {
                "image_size": [310, 210],
                "grid_rect": [70, 70, 280, 150],
                "shape": [2, 3],
                "roi": [0, 0, 310, 210],
            },
            "roi",
        ),
    ],
)
def test_bad_grid_is_not_silently_used(tmp_path, args, message):
    path = printed(tmp_path)
    with pytest.raises(ValueError, match=message):
        extract_pdf_vector_plot(path, 1, dpi=72, chart_type="matrix", config=args)


def heat(tmp_path, *, vertical=False, reverse=False, log=False):
    # The middle of each cell contains a black label. The background encodes
    # 20%, 40%, 60% and 80% of the colorbar length respectively.
    arr = np.full((150, 210, 3), 255, dtype=np.uint8)
    ramp = np.asarray([(20 + 2 * k, 40, 230 - 2 * k) for k in range(101)], dtype=np.uint8)
    if vertical:
        arr[20:121, 184:191] = ramp[:, None]
        coords = [[187, 20], [187, 120], [187, 70]]
    else:
        arr[124:131, 18:119] = ramp
        coords = [[18, 127], [118, 127], [68, 127]]
    for idx, stop in enumerate([20, 40, 60, 80]):
        i, j = divmod(idx, 2)
        y, x = 10 + i * 50, 10 + j * 70
        arr[y : y + 50, x : x + 70] = ramp[stop]
        arr[y : y + 1, x : x + 70] = 0
        arr[y + 20 : y + 30, x + 29 : x + 41] = 0
    path = tmp_path / "色标.png"
    Image.fromarray(arr).save(path)
    values = [1, 100, 10] if log else [-1, 1, 0]
    if reverse:
        values[0], values[1] = values[1], values[0]
    ticks = [[*p, v] for p, v in zip(coords, values)]
    config = dict(
        image_size=[210, 150],
        grid_rect=[10, 10, 150, 110],
        shape=[2, 2],
        row_labels=["Group 1", "Group 2"],
        column_labels=["甲", "乙"],
        color_quantity="difference (K)",
        colorbar=dict(ticks=ticks[:2], check_ticks=[ticks[2]], scale="log" if log else "linear"),
    )
    return path, config, arr, ramp


@pytest.mark.parametrize("vertical", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("log", [True, False])
def test_colorbar_geometry(tmp_path, vertical, reverse, log):
    path, cfg, arr, ramp = heat(tmp_path, vertical=vertical, reverse=reverse, log=log)
    trace = tmp_path / "out.csv"
    data = extract_heatmap(str(path), cfg, output_csv=str(trace), verify_image=str(tmp_path / "v.png"))
    assert data["success"] and data["read_count"] == 4 and not data["warnings"]
    assert data["colorbar"]["orientation"] == ("vertical" if vertical else "horizontal")
    assert data["colorbar"]["calibration"]["check_count"] == 1
    for idx, r in enumerate(data["records"]):
        f = (idx + 1) * 0.2
        if reverse:
            f = 1 - f
        value = 100**f if log else 2 * f - 1
        assert r["color_value"] == pytest.approx(value)
        assert r["color_match_low"] <= r["color_value"] <= r["color_match_high"]
        assert r["color_distance"] == 0.0 and 0.75 < r["dominant_fraction"] < 1
        assert "printed_value" not in r and r["color_quantity"] == "difference (K)"
    assert "甲" in trace.read_text(encoding="utf-8")
    with Image.open(tmp_path / "v.png") as overlay:
        assert list(overlay.size) == cfg["image_size"] and not np.array_equal(np.asarray(overlay), arr)


def test_disconnected_matches_and_broad_ranges_are_not_guessed(tmp_path):
    path, cfg, arr, ramp = heat(tmp_path)
    arr[124:131, 18 + 50] = ramp[20]
    arr[124:131, 18 + 56 : 18 + 65] = ramp[60]
    arr[10:60, 80:150] = [255, 255, 0]
    arr[60:110, 80:115] = [0, 0, 0]  # half a tile
    Image.fromarray(arr).save(path)
    out = run_chart(path, "heatmap", cfg)
    assert not out["success"] and out["read_count"] == 0
    a, b, c, d = out["records"]
    assert [r["status"] for r in (a, b, c, d)] == ["ambiguous", "unmatched", "range_only", "mixed"]
    assert all(v["color_value"] is None for v in out["records"])
    assert a["color_match_low"] is None
    assert c["color_match_low"] == pytest.approx(0.12)
    assert c["color_match_high"] == pytest.approx(0.28)


def test_close_endpoint_color_is_not_clamped_to_last_tick(tmp_path):
    path, cfg, arr, ramp = heat(tmp_path)
    arr[10:60, 10:80] = [18, 40, 232]
    arr[10:60, 80:150] = ramp[-1]
    Image.fromarray(arr).save(path)
    out = run_chart(path, "heatmap", cfg)
    a, b, *_ = out["records"]
    assert not out["success"] and a["status"] == "edge" and a["at_limit"]
    assert a["color_value"] is None and a["color_match_high"] is None
    assert b["at_limit"] and b["color_value"] == 1
    assert any("saturated" in w for w in out["warnings"])


def test_white_zero_and_white_missing_need_visual_confirmation(tmp_path):
    path, cfg, arr, ramp = heat(tmp_path)
    arr[10:60, 10:150] = 255
    arr[124:131, 18 + 50] = 255
    Image.fromarray(arr).save(path)
    initial = run_chart(path, "heatmap", cfg)
    assert not initial["success"] and initial["status_counts"]["blank"] == 2
    assert initial["records"][0]["color_value"] is None
    second = run_chart(path, "heatmap", dict(cfg, missing_cells=[[1, 2]]))
    assert second["success"] and second["records"][0]["color_value"] == 0
    assert second["records"][1]["status"] == "missing" and second["records"][1]["color_value"] is None
    third = run_chart(path, "heatmap", dict(cfg, missing_cells=[]))
    assert third["read_count"] == 4


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"image_size": [230, 140]}, "image_size"),
        ({"grid_rect": [-1, 10, 150, 110]}, "grid_rect"),
        ({"grid_rect": [True, 10, 150, 110]}, "grid_rect"),
        ({"shape": [0, 2]}, "shape"),
        ({"shape": [100, 100]}, "at least two pixels"),
        ({"row_centers": [30, 70]}, "Either"),
        ({"missing_cells": [[0, 1]]}, "one-based"),
        ({"missing_cells": [[True, 1]]}, "one-based"),
        ({"missing_cells": None}, "must be a list"),
        ({"column_labels": ["A"]}, "column_labels"),
        ({"color_quantity": "  "}, "color_quantity"),
        ({"colorbar": {}}, "at least two"),
        ({"calibration": {}}, "Unsupported heatmap"),
        ({"metadata": "site"}, "metadata"),
        ({"expected_count": 0}, "positive integer"),
    ],
)
def test_heatmap_requires_consistent_geometry(tmp_path, override, message):
    path, cfg, _, _ = heat(tmp_path)
    with pytest.raises(ValueError, match=message):
        run_chart(path, "heatmap", {**cfg, **override})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"ticks": [[12, 30, 0], [41, 45, 1]]}, "horizontal or vertical"),
        ({"ticks": [[18, 127, 1], [21, 127, 2]]}, "horizontal or vertical"),
        ({"ticks": [[-5, 127, -1], [118, 127, 1]]}, "inside the crop"),
        ({"ticks": [[0, 0, 0], [100, 0, 1]], "check_ticks": []}, "sampling strip"),
        ({"ticks": [[10, 2, 0], [100, 2, 1]], "check_ticks": []}, "flat"),
        ({"ticks": [[18, 127, 0], [118, 127, 1]], "scale": "log"}, "positive"),
        ({"ticks": [[18, 127, 0], [118, 127, 1]], "check_ticks": [[18, 127, 0]]}, "independent"),
        ({"check_ticks": [[78, 127, 0]]}, "residual"),
        ({"max_distance": -1}, "max_distance"),
        ({"strip_radius": 0.1}, "strip_radius"),
        ({"color_scale": "categorical"}, "colorbar"),
    ],
)
def test_colorbar_rejects_bad_scale_and_checks(tmp_path, change, message):
    path, cfg, _, _ = heat(tmp_path)
    cfg["colorbar"].update(change)
    with pytest.raises(ValueError, match=message):
        run_chart(path, "heatmap", cfg)


def test_manual_positions_preserve_panel_gaps_and_output_paths(tmp_path):
    path, cfg, arr, _ = heat(tmp_path)
    cfg.pop("grid_rect")
    cfg.update(row_centers=[35, 85], column_centers=[45, 115])
    res = run_chart(path, "heatmap", cfg)
    assert res["success"] and res["cell_bounds"]["columns"] == [[10, 80], [80, 150]]
    with pytest.raises(ValueError, match="distinct"):
        run_chart(path, "heatmap", cfg, verify_image=path)
    with Image.open(path) as raw:
        np.testing.assert_array_equal(arr, np.asarray(raw))
    with pytest.raises(ValueError, match="increase"):
        run_chart(path, "heatmap", dict(cfg, row_centers=[85, 35]))
    with pytest.raises(ValueError, match="finite"):
        run_chart(path, "heatmap", dict(cfg, row_centers=["35", 85]))
    with pytest.raises(ValueError, match="inside"):
        run_chart(path, "heatmap", dict(cfg, column_centers=[200, 211]))


def test_cli_and_batch_review_both_grid_kinds(tmp_path, capsys):
    pdf = printed(tmp_path)
    pic, cfg, _, _ = heat(tmp_path)
    heat_cfg = tmp_path / "job.json"
    heat_cfg.write_text(json.dumps(cfg), encoding="utf-8")
    assert main(["extract", str(pic), "--type", "heatmap", "--config", str(heat_cfg), "--strict"]) == 0
    assert json.loads(capsys.readouterr().out)["read_count"] == 4
    assert main(["pdf-vector", str(pdf), "--page", "1", "--type", "matrix", "--strict"]) == 1
    assert json.loads(capsys.readouterr().out)["status_counts"]["blank"] == 1
    jobs = [
        dict(
            id="labels",
            type="pdf-vector",
            source=pdf.name,
            dpi=72,
            page=1,
            config={"chart_type": "matrix", "shape": [2, 3], "missing_cells": [[1, 3]]},
        ),
        dict(id="colors", type="heatmap", source=pic.name, config=cfg),
    ]
    spec = tmp_path / "input.json"
    spec.write_text(json.dumps(dict(version=1, jobs=jobs)), encoding="utf8")
    dest = tmp_path / "batch"
    out = run_batch(spec, dest)
    assert out["success"] and verify_run(dest, spec)["success"]
    page = (dest / "review.html").read_text(encoding="utf8")
    payload = json.loads(re.search(r'<script [^>]*id="payload"[^>]*>(.*?)</script>', page, re.DOTALL)[1])
    printed_panel, color_panel = payload["panels"]
    assert printed_panel["points"][0] == [105, 90] and printed_panel["grid"] == [2, 3]
    assert color_panel["points"][-1] == [115, 85]
    assert color_panel["colorbar"]["scale"] == "linear"
    assert color_panel["status_counts"] == {"read": 4}
    assert color_panel["cell_bounds"]["columns"] == [[10, 80], [80, 150]]
    assert run_batch(spec, tmp_path / "resumed", reuse_from=dest)["reused_count"] == 2
