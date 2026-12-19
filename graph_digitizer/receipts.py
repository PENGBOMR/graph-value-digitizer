"""Local input and result checks for reproducible, resumable digitization.

Receipts detect changes, not deliberate forgery. Reuse reads fixed asset names
only and always builds a new report from this installation's viewer assets.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import shutil
from typing import Any

import cv2
import numpy
import PIL
import pymupdf

from . import __version__

ASSETS = ("panel.png", "verify.png", "data.csv", "result.json")
ROOT_FILES = ("manifest.json", "environment.json", "summary.json", "review.html")


def digest(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(data: Any) -> str:
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def load_json(path: str | Path):
    """Reject duplicate keys, invalid numbers and nonstandard JSON before a run."""

    def object_pairs(items):
        obj = {}
        for k, v in items:
            if k in obj:
                raise ValueError(f"Duplicate JSON property {k!r}")
            obj[k] = v
        return obj

    value = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=object_pairs)
    json.dumps(value, allow_nan=False)
    return value


def runtime() -> dict:
    folder = Path(__file__).parent
    files = sorted(folder.glob("*.py")) + sorted(folder.joinpath("review").glob("*"))
    source = {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for p in files
        if p.is_file() and p.suffix in {".py", ".html", ".js", ".css"}
    }
    return {
        "digitizer": __version__,
        "python": platform.python_version(),
        "architecture": platform.machine(),
        "os": platform.system(),
        "opencv": cv2.__version__,
        "numpy": numpy.__version__,
        "pillow": PIL.__version__,
        "pymupdf": getattr(pymupdf, "VersionBind", None) or pymupdf.__version__,
        "code_sha256": identity(source),
    }


class InputFiles:
    """Read one copy of a repeated paper per run, checking its file metadata on every use."""

    def __init__(self):
        self._cache = {}

    @staticmethod
    def stamp(path):
        info = path.stat()
        if not path.is_file():
            raise ValueError(f"Source is not a file: {path.name}")
        return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino

    def fingerprint(self, path: Path):
        stamp = self.stamp(path)
        if path not in self._cache:
            self._cache[path] = stamp, digest(path)
        if self._cache[path][0] != stamp or self.stamp(path) != stamp:
            raise ValueError("Input file changed during this run. Use a stable source.")
        return self._cache[path][1]


def _child(root: Path, name: str) -> Path:
    path = root / name
    # Do not follow redirected panel folders, symlinks or junctions.
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"Unexpected redirected path: {name}")
    return path


def previous_panels(directory: str | Path) -> dict[str, Path]:
    root = Path(directory).resolve()
    spec = load_json(_child(root, "manifest.json"))
    if not isinstance(spec, dict) or spec.get("version") != 1 or not isinstance(spec.get("jobs"), list):
        raise ValueError("Reuse requires a previous batch folder containing manifest.json")
    seen = {}
    for i, job in enumerate(spec["jobs"], 1):
        if not isinstance(job, dict) or not isinstance(job.get("id"), str) or job["id"] in seen:
            raise ValueError("Invalid panel ID in previous manifest")
        seen[job["id"]] = _child(root, f"panel-{i:04d}")
    return seen


def _read_receipt(folder: Path):
    info = load_json(_child(folder, "receipt.json"))
    if (
        not isinstance(info, dict)
        or info.get("format") != 1
        or not isinstance(info.get("assets"), dict)
        or "result.json" not in info["assets"]
        or info["assets"].keys() - set(ASSETS)
    ):
        raise ValueError("Invalid panel receipt")
    return info


def _check_files(root: Path, expected: dict, allowed: tuple[str, ...]):
    errors = []
    for name in allowed:
        try:
            path = _child(root, name)
            if name in expected:
                if not path.is_file():
                    errors.append(f"Missing {name}")
                elif digest(path) != expected[name]:
                    errors.append(f"Changed {name}")
            elif path.exists():
                errors.append(f"Unexpected {name}")
        except (OSError, ValueError) as e:
            errors.append(str(e))
    return errors


def reuse_panel(prior: Path, folder: Path, job: dict, fingerprint: str, environment: str, source: Path):
    """Copies verified output artifacts into a new directory. Never modifies prior results."""
    try:
        info = _read_receipt(prior)
        if info.get("success") is not True:
            return None, "prior_incomplete"
        if info.get("input_sha256") != fingerprint:
            return None, "source_changed"
        if info.get("environment_sha256") != environment:
            return None, "environment_changed"
        if info.get("job_sha256") != identity(job):
            return None, "settings_changed"
        if set(info["assets"]) != set(ASSETS) or _check_files(prior, info["assets"], ASSETS):
            return None, "artifact_changed"
        result = load_json(_child(prior, "result.json"))
        if (
            not isinstance(result, dict)
            or result.get("success") is not True
            or result.get("job") != job
            or result.get("source_sha256") != fingerprint
            or result.get("record_count", 0) < 1
            or result.get("version") != __version__
        ):
            return None, "result_mismatch"
    except (FileNotFoundError, OSError, ValueError, TypeError):
        return None, "unavailable_receipt"
    for name in ASSETS:
        if name == "result.json":
            continue
        dst = folder / name
        shutil.copyfile(_child(prior, name), dst)
        if digest(dst) != info["assets"][name]:
            raise ValueError(f"The previous {name} changed during copying")
    result["output_csv"] = str(folder / "data.csv")
    result["verify_image"] = str(folder / "verify.png")
    if "pdf_path" in result:
        result["pdf_path"] = str(source)
    if "image_path" in result:
        result["image_path"] = str(folder / "panel.png" if "crop" in result else source)
    if "crop" in result:
        result["crop"].update(pdf_path=str(source), image_path=str(folder / "panel.png"))
    return result, "reused"


def panel_receipt(job: dict, result: dict, environment: str, hashes: dict) -> dict:
    return {
        "format": 1,
        "id": job["id"],
        "success": result["success"],
        "job_sha256": identity(job),
        "input_sha256": result.get("source_sha256"),
        "environment_sha256": environment,
        "assets": hashes,
    }


def inventory(root: Path, folders: list[str]) -> dict:
    return {
        "format": 1,
        "files": {key: digest(root / key) for key in ROOT_FILES},
        "panels": [digest(root / folder / "receipt.json") for folder in folders],
    }


def verify_run(directory: str | Path, manifest: str | Path | None = None) -> dict:
    """Check stored result files. Source checks require an explicit original manifest."""
    root = Path(directory).resolve()
    index = load_json(_child(root, "inventory.json"))
    if (
        not isinstance(index, dict)
        or index.get("format") != 1
        or not isinstance(index.get("files"), dict)
        or set(index["files"]) != set(ROOT_FILES)
        or not isinstance(index.get("panels"), list)
        or not index["panels"]
    ):
        raise ValueError("Invalid run inventory")
    errors = _check_files(root, index["files"], ROOT_FILES)
    source_files = InputFiles()
    source_jobs = {}
    if manifest is not None:
        path = Path(manifest).resolve()
        spec = load_json(path)
        if not isinstance(spec, dict) or not isinstance(spec.get("jobs"), list):
            raise ValueError("Supply the original input manifest")
        if digest(path) != index["files"]["manifest.json"]:
            saved = _child(root, "manifest.json")
            if (
                not saved.is_file()
                or digest(saved) != index["files"]["manifest.json"]
                or spec != load_json(saved)
            ):
                errors.append("Supplied manifest differs from the saved jobs")
        source_jobs = {
            j["id"]: j for j in spec["jobs"] if isinstance(j, dict) and isinstance(j.get("id"), str)
        }
    items = []
    for i, ref in enumerate(index["panels"], 1):
        panel = f"panel-{i:04d}"
        failures = []
        key = None
        complete = False
        try:
            folder = _child(root, panel)
            if digest(_child(folder, "receipt.json")) != ref:
                raise ValueError("Changed receipt.json")
            info = _read_receipt(folder)
            key = info["id"]
            complete = info["success"] is True
            failures.extend(_check_files(folder, info["assets"], ASSETS))
            if manifest is not None:
                job = source_jobs.get(key)
                if job is None or info["job_sha256"] != identity(job):
                    failures.append("Job missing or settings changed")
                elif (
                    source_files.fingerprint((path.parent / job["source"]).resolve()) != info["input_sha256"]
                ):
                    failures.append("Input file differs from this run")
        except (ValueError, OSError, KeyError, TypeError) as exc:
            failures.append(str(exc))
        items.append({"folder": panel, "id": key, "complete": complete, "errors": failures})
    valid = not errors and not any(item["errors"] for item in items)
    complete = all(item["complete"] for item in items)
    return {
        "success": valid and complete,
        "integrity_ok": valid,
        "all_panels_complete": complete,
        "sources_checked": manifest is not None,
        "errors": errors,
        "panels": items,
    }
