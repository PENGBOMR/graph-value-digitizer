"""Write a portable point and calibration picker, bound to the decoded source pixels."""

from __future__ import annotations

from base64 import b64encode
from hashlib import sha256
from importlib import resources
from io import BytesIO
import json
from pathlib import Path

from PIL import Image

from . import __version__


def pixel_identity(rgb):
    height, width = rgb.shape[:2]
    return {"image_size": [width, height], "rgb_sha256": sha256(rgb.tobytes()).hexdigest()}


def check_source(rgb, kind, spec):
    if not isinstance(spec, dict) or spec.keys() != {"image_size", "rgb_sha256", "chart_type"}:
        raise ValueError("source_check requires image_size, rgb_sha256 and chart_type")
    if spec["chart_type"] != kind:
        raise ValueError("Wrong chart type for this picker job. Check --type.")
    if spec["image_size"] != [rgb.shape[1], rgb.shape[0]]:
        raise ValueError("Picker image dimensions changed. Check the crop and resolution.")
    if spec["rgb_sha256"] != pixel_identity(rgb)["rgb_sha256"]:
        raise ValueError("Picker source pixels changed. Use the original crop or mark the new image.")


def write_picker(image_path, rgb, output_path):
    """Embed the decoded RGB crop, without the original image's other metadata."""
    out = Path(output_path)
    buf = BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    meta = {"name": Path(image_path).name, "version": __version__, **pixel_identity(rgb)}
    serialized = json.dumps(meta, ensure_ascii=False, allow_nan=False)
    serialized = serialized.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    package = resources.files("graph_digitizer").joinpath("review")

    def asset(name):
        return package.joinpath(name).read_text(encoding="utf-8")

    html = (
        asset("picker.html")
        .replace("/*STYLE*/", asset("picker.css"))
        .replace("/*MATH*/", asset("picker-math.js"))
        .replace("/*MAIN*/", asset("picker.js"))
        .replace("__IMAGE_BYTES__", b64encode(buf.getvalue()).decode("ascii"), 1)
        .replace("__CROP_METADATA__", serialized, 1)
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8", newline="\n")
    return {"picker_html": str(out.resolve()), "rgb_sha256": meta["rgb_sha256"]}
