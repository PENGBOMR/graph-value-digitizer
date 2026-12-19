"""Checks against separate references are keyed, explicit about units and independent of chart fitting."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from graph_digitizer.cli import main
from graph_digitizer.compare import compare_readings
from graph_digitizer.mcp_server import compare_digitized_readings


def files(tmp_path, reading, reference):
    a, b = tmp_path / "读数.csv", tmp_path / "reference.csv"
    a.write_text(reading, encoding="utf-8-sig")
    b.write_text(reference, encoding="utf-8")
    return a, b


def config(**options):
    measure = {"read": "value", "reference": "expected", "unit": "mg/kg", "abs_tol": 0.05, **options}
    return {"keys": {"group": "id"}, "values": [measure]}


def test_one_to_one_preserves_codes_order_sign_and_exact_decimal_boundary(tmp_path):
    a, b = files(tmp_path, "group,value\n001,3.75\n1,−0.05\n003,0\n", "id,expected\n1,0\n003,0\n001,3.7\n")
    s = compare_readings(a, b, config())
    assert s["success"] and s["matched_keys"] == 3
    assert [r["key.group"] for r in s["records"]] == ["001", "1", "003"]
    assert [r["reference_line"] for r in s["records"]] == [4, 2, 3]
    assert [r["difference"] for r in s["records"]] == [0.05, -0.05, 0]
    m = s["metrics"]["value"]
    assert m["mean_difference"] == 0 and m["max_absolute_difference"] == 0.05
    assert m["mean_absolute_difference"] == pytest.approx(0.1 / 3)
    assert m["max_at"] == {"key.group": "001"}
    assert m["counts"] == {"within": 3}


def test_composite_keys_two_measures_and_independent_status(tmp_path):
    a, b = files(
        tmp_path,
        'site,arm,value,length\n"A, x",C,5,0.4\nB,T,6,0.35\n',
        'area,group,mean,se\nB,T,6.01,0.35\n"A, x",C,4.99,.50\n',
    )
    cfg = {
        "keys": {"site": "area", "arm": "group"},
        "values": [
            {"read": "value", "reference": "mean", "unit": "g", "abs_tol": 0.02},
            {"read": "length", "reference": "se", "unit": "g", "abs_tol": 0.03},
        ],
    }
    result = compare_digitized_readings(
        str(a), str(b), cfg, output_csv=str(tmp_path / "rows.csv"), report_html=str(tmp_path / "report.html")
    )
    assert not result["success"] and result["record_count"] == 4
    assert result["metrics"]["value"]["success"] and result["metrics"]["length"]["counts"] == {
        "outside": 1,
        "within": 1,
    }
    assert result["metrics"]["length"]["max_at"] == {"key.site": "A, x", "key.arm": "C"}
    assert result["metrics"]["length"]["mean_absolute_difference"] == 0.05
    assert Path(result["report_html"]).is_file()
    with (tmp_path / "rows.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[2]["reading_line"] == "2" and rows[2]["reference_line"] == "3"
    assert rows[2]["key.site"] == "A, x" and rows[2]["difference"] == "-0.1"


def test_matching_never_uses_nearest_value_or_zip_by_position(tmp_path):
    a, b = files(tmp_path, "group,value\nA,1\nB,2\nC,3\n", "id,expected\nA,2\nB,1\nD,3\n")
    s = compare_readings(a, b, config())
    assert not s["success"] and s["matched_keys"] == 2 and s["reading_only"] == s["reference_only"] == 1
    assert [x["status"] for x in s["records"]] == ["outside", "outside", "reading_only", "reference_only"]
    assert s["metrics"]["value"]["mean_absolute_difference"] == 1
    assert s["metrics"]["value"]["unresolved"] == 2


@pytest.mark.parametrize(
    ("left", "right", "state"),
    [
        ("", "0", "no_reading"),
        ("1", "", "no_reference"),
        ("", "", "both_blank"),
        ("0", "0", "within"),
        ("0.051", "0", "outside"),
        ("10%", "10", "invalid_number"),
        ("<1", "1", "invalid_number"),
        ("0", "NA", "invalid_number"),
        ("1e400", "1", "invalid_number"),
        ("1e-400", "0", "invalid_number"),
        ("inf", "Inf", "invalid_number"),
        ("NaN", "1", "invalid_number"),
        ("−3.25", "-3.25", "within"),
        ("1e-06", "0.000001", "within"),
        ("1_000", "1000", "invalid_number"),
        ("0x1", "1", "invalid_number"),
        ("1.2", "3.2 ± 0.1", "invalid_number"),
    ],
)
def test_missing_and_invalid_data_never_become_zeros(tmp_path, left, right, state):
    a, b = files(tmp_path, f"group,value\nA,{left}\n", f"id,expected\nA,{right}\n")
    s = compare_readings(a, b, config())
    assert s["records"][0]["status"] == state
    assert s["success"] == (state == "within")
    if state not in ("within", "outside"):
        assert s["metrics"]["value"]["mean_absolute_difference"] is None
        assert s["records"][0]["difference"] is None


def test_relative_and_absolute_tolerances_reference_sign_and_zero(tmp_path):
    a, b = files(tmp_path, "group,value\nA,-11.02\nB,0.025\nC,11.01\n", "id,expected\nA,-10\nB,0\nC,10\n")
    s = compare_readings(a, b, config(abs_tol=0.02, rel_tol=0.1))
    assert [r["allowed"] for r in s["records"]] == [1.02, 0.02, 1.02]
    assert [r["status"] for r in s["records"]] == ["within", "outside", "within"]


def test_declared_missing_distinct_from_unconfirmed_and_flagged_cells(tmp_path):
    a, b = files(
        tmp_path,
        "group,value,status\nA,0,read\nB,,missing\nC,,blank\nD,3,ambiguous\nE,,missing\n",
        "id,expected\nA,0\nB,\nC,\nD,3\nE,5\n",
    )
    s = compare_readings(a, b, {**config(), "status_column": "status"})
    assert [r["status"] for r in s["records"]] == [
        "within",
        "confirmed_missing",
        "unresolved",
        "unresolved",
        "unresolved",
    ]
    assert s["metrics"]["value"]["compared"] == 1 and s["metrics"]["value"]["unresolved"] == 3
    assert not s["success"]
    assert any("status" in w for w in compare_readings(a, b, config())["warnings"])


def test_grid_checks_default_to_per_cell_status(tmp_path):
    a, b = files(
        tmp_path,
        "group,printed_value,row_index,column_index,status\nA,4,1,1,conflict\nB,,1,2,missing\n",
        "id,expected\nA,4\nB,\n",
    )
    out = compare_readings(a, b, config(read="printed_value"))
    assert out["status_column"] == "status" and not out["success"]
    assert [r["status"] for r in out["records"]] == ["unresolved", "confirmed_missing"]


def test_no_numbers_cannot_pass_even_for_confirmed_blanks(tmp_path):
    a, b = files(tmp_path, "group,value,status\nA,,missing\n", "id,expected\nA,\n")
    s = compare_readings(a, b, {**config(), "status_column": "status"})
    assert not s["success"] and s["metrics"]["value"]["counts"] == {"confirmed_missing": 1}


@pytest.mark.parametrize(
    ("first", "second", "error"),
    [
        ("group,value\nA,1\nA,2\n", "id,expected\nA,1\n", "Duplicate"),
        ("group,value\nA,1\n", "id,expected\nA,2\nA,3\n", "Duplicate"),
        ("group,value\n,1\n", "id,expected\nA,1\n", "Empty identifier"),
        ("group,value\nA,1\n", "id,expected\n   ,1\n", "Empty identifier"),
        ("group,value,value\nA,1,2\n", "id,expected\nA,1\n", "unique"),
        ("group,value\nA,1\n", "id,value\nA,1\n", "expected"),
        ("group,value\nA,1,3\n", "id,expected\nA,1\n", "width"),
        ('group,value\nA,"1\n', "id,expected\nA,1\n", "Invalid CSV"),
        ("group,value\n", "id,expected\n", "empty"),
    ],
)
def test_do_not_export_on_ambiguous_or_invalid_table(tmp_path, first, second, error):
    a, b = files(tmp_path, first, second)
    target = tmp_path / "out.csv"
    with pytest.raises(ValueError, match=error):
        compare_readings(a, b, config(), output_csv=target)
    assert not target.exists()


@pytest.mark.parametrize(
    "options",
    [
        {"keys": {}},
        {"keys": {"group": "id", "other": "id"}},
        {"values": []},
        {"wrong": 1},
        {"values": [None]},
        {"values": [{}]},
        {"status_column": False},
        {"status_column": "absent"},
        {"values": [*config()["values"], *config()["values"]]},
        *[
            config(**opts)
            for opts in (
                {"unit": ""},
                {"abs_tol": float("nan")},
                {"rel_tol": -1},
                {"abs_tol": False},
                {"reference": "id"},
                {"read": "group"},
                {"percent": True},
            )
        ],
    ],
)
def test_invalid_settings_are_not_ignored(tmp_path, options):
    a, b = files(tmp_path, "group,value\nA,1\n", "id,expected\nA,1\n")
    with pytest.raises(ValueError):
        compare_readings(a, b, {**config(), **options})


def test_cli_preserves_inputs_on_discrepancy_and_exports_full_result(tmp_path, capsys):
    a, b = files(tmp_path, "group,value\nA,2\nB,3\n", "id,expected\nA,2\nB,4\n")
    before = a.read_bytes(), b.read_bytes()
    params = tmp_path / "job.json"
    params.write_text(json.dumps(config()), encoding="utf-8")
    out = tmp_path / "compare"
    base = ["compare", str(a), str(b), "--config", str(params)]
    assert (
        main(
            base
            + [
                "--out-csv",
                str(out / "rows.csv"),
                "--html",
                str(out / "report.html"),
                "--json-out",
                str(out / "report.json"),
            ]
        )
        == 1
    )
    report = json.loads(capsys.readouterr().out)
    assert report == json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["metrics"]["value"]["counts"] == {"within": 1, "outside": 1}
    for flag in ("--out-csv", "--html", "--json-out"):
        with pytest.raises(SystemExit) as error:
            main(base + [flag, str(b)])
        assert error.value.code == 2
    assert before == (a.read_bytes(), b.read_bytes())


def test_no_direct_collisions_or_reused_table(tmp_path):
    a, b = files(tmp_path, "group,value\nA,1\n", "id,expected\nA,1\n")
    path = tmp_path / "report"
    for csv_path, html_path in [(path, path), (a, path), (path, b)]:
        with pytest.raises(ValueError, match="distinct"):
            compare_readings(a, b, config(), output_csv=csv_path, report_html=html_path)
    with pytest.raises(ValueError, match="distinct"):
        compare_readings(a, a, config())


def test_html_and_csv_do_not_execute_input_text(tmp_path):
    key = '<script src="https://test.invalid">bad()</script>'
    a, b = files(
        tmp_path, "group,value\n" + key + ",=1+2\n@cmd,-2\n", "id,expected\n" + key + ",3\n@cmd,-2\n"
    )
    tmp = tmp_path / "result"
    s = compare_readings(
        a, b, config(unit="<tag>"), output_csv=tmp / "review.csv", report_html=tmp / "report.html"
    )
    assert s["records"][0]["reading"] == "=1+2" and s["records"][1]["key.group"] == "@cmd"
    doc = (tmp / "report.html").read_text(encoding="utf8")
    assert "<script" not in doc and "&lt;script" in doc and "&lt;tag&gt;" in doc
    assert "default-src 'none'" in doc and "差值" in doc and "Review needed" in doc
    with (tmp / "review.csv").open(encoding="utf8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    assert rows[0]["reading"] == "'=1+2"
    assert rows[1]["key.group"] == "'@cmd" and rows[1]["reading"] == "-2"


def test_reordered_identical_tables_warn_while_preserving_distinct_file_digests(tmp_path):
    a, b = files(tmp_path, "group,value\nA,1\nB,2\n", "value,group\n2,B\n1,A\n")
    cfg = dict(
        keys={"group": "group"}, values=[{"read": "value", "reference": "value", "unit": "1", "abs_tol": 0}]
    )
    out = compare_readings(a, b, cfg)
    assert out["same_contents"] and out["readings"]["sha256"] != out["reference"]["sha256"]
    assert any("independent" in w for w in out["warnings"])


def test_html_rounds_numeric_display_only(tmp_path):
    a, b = files(tmp_path, "group,value\nA,−1.23456789123\n", "id,expected\nA,-1.23456901234\n")
    result = compare_readings(a, b, config(), report_html=tmp_path / "compare.html")
    report = Path(result["report_html"]).read_text(encoding="utf-8")
    assert 'title="−1.23456789123">-1.234568<' in report
    assert 'title="-1.23456901234">-1.234569<' in report
    assert result["records"][0]["reading"] == "−1.23456789123"


def test_full_data_is_exported_even_when_html_preview_is_shorter(tmp_path):
    text = "group,value\n" + "".join(f"{i:04},2\n" for i in range(151))
    a, b = files(tmp_path, text, text)
    cfg = dict(
        keys={"group": "group"}, values=[{"read": "value", "reference": "value", "unit": "1", "abs_tol": 0}]
    )
    res = compare_readings(a, b, cfg, report_html=tmp_path / "report.html", output_csv=tmp_path / "all.csv")
    assert "Identical" in res["warnings"][0]
    assert len((tmp_path / "all.csv").read_text().splitlines()) == 152 and res["record_count"] == 151
    doc = (tmp_path / "report.html").read_text(encoding="utf8")
    assert "100" in doc and doc.count("<tr>") == 101
