"""The review page must pair images and data rows without trusting figure labels."""

from html.parser import HTMLParser
import json
import math
from pathlib import Path

from matplotlib.figure import Figure
import numpy as np
from PIL import Image
import pymupdf
import pytest

from graph_digitizer.batch import run_batch
from graph_digitizer.pdf_extract import extract_pdf_vector_plot


class InspectPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.payload = False
        self.external = []
        self.body = ""
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script":
            self.scripts.append(values)
            self.payload = values.get("id") == "payload"
        for k in ("src", "href"):
            if values.get(k, "").startswith(("https:", "http:", "//", "file:")):
                self.external.append(values[k])

    def handle_endtag(self, tag):
        if tag == "script":
            self.payload = False

    def handle_data(self, data):
        if self.payload:
            self.body += data


def _run(folder: Path, jobs):
    manifest = folder / "panels.json"
    manifest.write_text(json.dumps({"version": 1, "jobs": jobs}, ensure_ascii=False), encoding="utf-8")
    out = folder / "review"
    summary = run_batch(manifest, out)
    parser = InspectPage()
    parser.feed((out / "review.html").read_text(encoding="utf-8"))
    data = json.loads(parser.body)
    assert data["review_id"] == summary["review_id"]
    assert len(parser.scripts) == 2 and not parser.external
    return data["panels"]


def test_utf8_html_inert_paths_labels_and_image_pair(tmp_path):
    image = tmp_path / "森林.png"
    source = np.full((120, 160, 3), 255, dtype=np.uint8)
    source[40:45, 58:65] = [15, 50, 130]
    Image.fromarray(source).save(image)
    text = '</script><img src="https://invalid.invalid/plot"> <&> "中文"'
    cfg = {
        "calibration": {"x_ticks": [[10, 0], [150, 100]], "y_ticks": [[100, 0], [20, 8]]},
        "pixel_points": [{"x_pixel": 61, "y_pixel": 42, "label": "001", "group": text}],
    }
    success, bad = _run(
        tmp_path,
        [
            {"id": text, "type": "points", "source": image.name, "config": cfg, "metadata": {"a": text}},
            {"id": "0", "type": "points", "source": "missing.png", "config": cfg},
        ],
    )
    assert success["id"] == success["metadata"]["a"] == text
    assert success["rows"][0][success["columns"].index("label")] == "001"
    assert success["rows"][0][success["columns"].index("group")] == text
    assert success["points"] == [[61.0, 42.0]]
    d = tmp_path / "review" / success["folder"]
    assert set(success["assets"]) == {"data.csv", "result.json", "panel.png", "verify.png"}
    with Image.open(d / "panel.png") as raw, Image.open(d / "verify.png") as overlay:
        np.testing.assert_array_equal(np.asarray(raw), source)
        assert overlay.size == raw.size
    assert not bad["success"] and not bad["has_data"] and not bad["has_original"]


@pytest.mark.parametrize("mode", ["scatter", "curve", "box", "bar", "barh", "band"])
def test_pdf_rows_locate_true_positions_on_cropped_page(tmp_path, mode):
    fig = Figure(figsize=(6, 4))
    ax = fig.subplots()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    pdf = tmp_path / "graph.pdf"
    cfg = {}
    if mode == "scatter":
        ax.scatter([3, 7], [4, 9])
        cfg["chart_type"] = "scatter"
    elif mode == "curve":
        ax.plot([3, 5, 8], [4, 7, 2])
    elif mode == "box":
        ax.bxp(
            [dict(label="A", q1=2, med=4, q3=7, whislo=1, whishi=9, fliers=[])],
            positions=[3],
            widths=[1],
            manage_ticks=False,
        )
        cfg["chart_type"] = "box"
    elif mode == "bar":
        ax.bar([3, 6], [4, 5])
    elif mode == "barh":
        ax.barh([4, 7], [3, 6])
    else:
        ax.fill_between([3, 4, 5], [1, 2, 3], [4, 5, 7], color="red")
        cfg = {"chart_type": "ribbon", "series_list": [{"name": "A", "color": [255, 0, 0]}]}
    fig.savefig(pdf)
    # PDF page points and the cropped image have different origins.
    rect = [0.053, 0.04, 0.977, 0.988]
    dpi = 175
    (info,) = _run(
        tmp_path,
        [
            {
                "id": mode,
                "type": "pdf-vector",
                "source": pdf.name,
                "config": cfg,
                "page": 1,
                "rect": rect,
                "dpi": dpi,
            }
        ],
    )
    assert info["success"], info["warnings"]
    x, y = ax.transData.transform((3, 4))
    xf, yf = fig.get_size_inches()
    expected = [
        x * dpi / fig.dpi - math.floor(xf * dpi * rect[0]),
        (yf - y / fig.dpi) * dpi - math.floor(yf * dpi * rect[1]),
    ]
    assert min(math.dist(pt, expected) for pt in info["points"]) < 0.1
    assert len(info["rows"]) == len(info["points"]) == info["record_count"]


def test_small_zero_label_next_to_axis_is_not_lost(tmp_path):
    source = tmp_path / "tiny-ticks.pdf"
    with pymupdf.open() as doc:
        p = doc.new_page(width=180, height=125)
        p.draw_line((30, 15), (30, 95))
        p.draw_line((30, 95), (150, 95))
        for i in range(3):
            label = str(10 * i)
            # Typographic width is only 1.85 pt for zero.
            x = 29.7 - pymupdf.get_text_length(label, fontsize=3.34)
            p.insert_text((x, 96.3 - 40 * i), label, fontsize=3.34)
            p.insert_text((29 + 60 * i, 100.7), str(i), fontsize=4)
        p.draw_polyline([(37, 80), (86, 64), (138, 35)], color=(0.8, 0.2, 0.3))
        doc.save(source)
    result = extract_pdf_vector_plot(source, 1)
    assert result["success"], result
    assert result["y_ticks_used"] == 3
    assert [t["label_value"] for t in result["axis_diagnostics"]["y"]["ticks"]] == [20, 10, 0]
