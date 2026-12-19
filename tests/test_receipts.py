"""No reliance on optional GUI libraries or network access for batch checks."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from graph_digitizer import batch
from graph_digitizer.cli import main
from graph_digitizer.mcp_server import digitize_batch, verify_digitization_run
from graph_digitizer.receipts import digest, load_json, verify_run


def _save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture
def manifest(tmp_path):
    jobs = []
    for name in ["alpha", "beta", "中文"]:
        image = tmp_path / f"{name}.png"
        Image.new("RGB", (130, 110), "white").save(image)
        jobs.append(
            {
                "id": name,
                "source": image.name,
                "type": "points",
                "config": {
                    "calibration": {"x_ticks": [[10, 0], [110, 10]], "y_ticks": [[10, 1], [90, 3]]},
                    "pixel_points": [{"x_pixel": 30, "y_pixel": 50}],
                },
            }
        )
    spec = tmp_path / "panels.json"
    _save(spec, dict(version=1, jobs=jobs))
    return spec


def test_no_reprocessing_and_no_aliases(tmp_path, manifest, monkeypatch):
    old = tmp_path / "first"
    new = tmp_path / "next"
    batch.run_batch(manifest, old)
    before = {p.relative_to(old): digest(p) for p in old.rglob("*") if p.is_file()}

    def do_not_extract(*args, **kwargs):
        pytest.fail("Unchanged complete job was reprocessed")

    monkeypatch.setattr(batch, "_panel", do_not_extract)
    r = digitize_batch(str(manifest), str(new), reuse_from=str(old))
    assert r["success"] and r["reused_count"] == 3
    assert verify_digitization_run(str(new), str(manifest))["success"]
    assert before == {p.relative_to(old): digest(p) for p in old.rglob("*") if p.is_file()}
    for item in r["panels"]:
        panel = new / item["folder"]
        out = load_json(panel / "result.json")
        assert Path(out["output_csv"]) == (panel / "data.csv").resolve()
        assert Path(out["verify_image"]) == (panel / "verify.png").resolve()
        assert out["review_required"]
    assert digest(new / "panel-0001" / "data.csv") == digest(old / "panel-0001" / "data.csv")
    assert not (new / "panel-0001" / "data.csv").samefile(old / "panel-0001" / "data.csv")


def test_resume_after_interruption_and_reorder(tmp_path, manifest, monkeypatch):
    previous = tmp_path / "interrupted"
    actual = batch._panel
    calls = []

    def interrupted(job, *args, **kwargs):
        calls.append(job["id"])
        if job["id"] == "beta":
            raise KeyboardInterrupt
        return actual(job, *args, **kwargs)

    monkeypatch.setattr(batch, "_panel", interrupted)
    with pytest.raises(KeyboardInterrupt):
        batch.run_batch(manifest, previous)
    assert (previous / "panel-0001" / "receipt.json").exists()
    assert not (previous / "summary.json").exists()

    def completed(job, *args, **kwargs):
        calls.append(job["id"])
        return actual(job, *args, **kwargs)

    monkeypatch.setattr(batch, "_panel", completed)
    content = load_json(manifest)
    content["jobs"].reverse()
    second = tmp_path / "reversed.json"
    _save(second, content)
    out = tmp_path / "complete"
    summary = batch.run_batch(second, out, reuse_from=previous)
    assert calls == ["alpha", "beta", "中文", "beta"]
    assert summary["reused_count"] == 1 and summary["success"]
    assert summary["panels"][2]["processing"] == "reused"
    assert verify_run(out, second)["success"]


@pytest.mark.parametrize(
    "change,expected",
    [
        ("source", "source_changed"),
        ("parameters", "settings_changed"),
        ("prior", "artifact_changed"),
        ("receipt", "unavailable_receipt"),
        ("environment", "environment_changed"),
    ],
)
def test_invalidation_after_changes(tmp_path, manifest, change, expected, monkeypatch):
    old = tmp_path / "old"
    batch.run_batch(manifest, old)
    new = tmp_path / "new"
    new_spec = manifest
    if change == "source":
        Image.new("RGB", (130, 110), "black").save(tmp_path / "alpha.png")
    elif change == "parameters":
        spec = load_json(manifest)
        spec["jobs"][0]["config"]["pixel_points"][0]["x_pixel"] = 55
        new_spec = tmp_path / "updated.json"
        _save(new_spec, spec)
    elif change == "prior":
        (old / "panel-0001" / "data.csv").write_text("altered")
    elif change == "receipt":
        (old / "panel-0001" / "receipt.json").write_text("{")
    else:
        monkeypatch.setattr(batch, "runtime", lambda: {"version": "new"})
    result = batch.run_batch(new_spec, new, reuse_from=old)
    assert result["success"] and result["reused_count"] == (0 if change == "environment" else 2)
    assert result["panels"][0]["processing"] == expected
    assert verify_run(new, new_spec)["success"]
    if change != "environment":
        assert not verify_run(old, new_spec)["success"]


@pytest.mark.parametrize(
    "target",
    [
        "manifest.json",
        "summary.json",
        "review.html",
        "environment.json",
        "panel-0002/receipt.json",
        "panel-0001/data.csv",
        "panel-0003/panel.png",
        "panel-0001/verify.png",
        "panel-0001/result.json",
    ],
)
def test_verify_detects_each_changed_file(tmp_path, manifest, target):
    old = tmp_path / "old"
    batch.run_batch(manifest, old)
    with (old / target).open("ab") as stream:
        stream.write(b"\n")
    result = verify_run(old)
    assert not result["success"] and not result["integrity_ok"]


def test_partial_panels_are_retried_not_approved(tmp_path, manifest):
    first = tmp_path / "a"
    second = tmp_path / "b"
    job = load_json(manifest)
    job["jobs"][1]["config"]["expected_count"] = 2
    partial = tmp_path / "partial.json"
    _save(partial, job)
    result = batch.run_batch(partial, first)
    assert not result["success"]
    verify = verify_run(first, partial)
    assert verify["integrity_ok"] and not verify["all_panels_complete"]
    again = batch.run_batch(manifest, second, reuse_from=first)
    assert again["success"] and again["reused_count"] == 2
    assert again["panels"][1]["processing"] == "prior_incomplete"


def test_resume_pdf_crop_repoints_files(tmp_path, manifest):
    doc = tmp_path / "example.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=130, height=110)
        page.insert_image(page.rect, filename=str(tmp_path / "alpha.png"))
        pdf.save(doc)
    spec = load_json(manifest)
    job = spec["jobs"][0]
    job.update(source=doc.name, page=1, dpi=72)
    path = tmp_path / "pdf.json"
    _save(path, dict(version=1, jobs=[job]))
    old, new = tmp_path / "inputs", tmp_path / "outputs"
    batch.run_batch(path, old)
    assert main(["batch", str(path), "--out-dir", str(new), "--reuse-from", str(old)]) == 0
    result = load_json(new / "panel-0001" / "result.json")
    assert (
        Path(result["crop"]["image_path"])
        == Path(result["image_path"])
        == (new / "panel-0001" / "panel.png").resolve()
    )
    assert main(["verify-run", str(new), "--manifest", str(path)]) == 0
    (new / "panel-0001" / "verify.png").rename(new / "lost.png")
    assert main(["verify-run", str(new)]) == 1


def test_no_batch_can_replace_an_input_or_write_into_previous_run(tmp_path, manifest):
    source = tmp_path / "alpha.png"
    original = digest(source)
    old = tmp_path / "a"
    with pytest.raises(SystemExit):
        main(["batch", str(manifest), "--out-dir", str(old), "--json-out", str(source)])
    assert digest(source) == original
    assert not old.exists()
    batch.run_batch(manifest, old)
    with pytest.raises(ValueError):
        batch.run_batch(manifest, old / "new", reuse_from=old)
    assert not (old / "new").exists()


def test_json_invalid_inputs_and_strict_exit(tmp_path, manifest):
    f = tmp_path / "a.json"
    for raw in ('{"version":1,"version":2}', '{"x":NaN}', '{"x":1e999}'):
        f.write_text(raw)
        with pytest.raises(ValueError):
            load_json(f)
    _save(f, dict(load_json(manifest)["jobs"][0]["config"], expected_count=2))
    args = ["extract", str(tmp_path / "alpha.png"), "--type", "points", "--config", str(f)]
    assert main(args) == 0 and main(args + ["--strict"]) == 1


def test_single_source_fingerprinted_once(tmp_path, manifest, monkeypatch):
    from graph_digitizer import receipts

    first = tmp_path / "state"
    rows = load_json(manifest)
    for job in rows["jobs"]:
        job["source"] = "alpha.png"
    spec = tmp_path / "repeat.json"
    _save(spec, rows)
    original = receipts.digest
    reads = []

    def count(path):
        if path.name == "alpha.png":
            reads.append(path)
        return original(path)

    monkeypatch.setattr(receipts, "digest", count)
    assert batch.run_batch(spec, first)["success"]
    assert len(reads) == 1
