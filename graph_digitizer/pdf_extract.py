"""PDF paper figure discovery, high-DPI panel cropping, table extraction, and vector plot fast-path.

Enables an agent to start directly from a scientific article PDF:
1. Discover figures, figure captions, vector graphics, and embedded tables.
2. Render high-DPI panel crops + pixel-ruler calibration views for native agent vision.
3. Estimate data from PDF paths and tick labels with per-axis calibration diagnostics.
"""

from __future__ import annotations

import csv
import math
import re
import unicodedata
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pymupdf

from .core import AxisCalibration, write_records_csv
from .extractors import _record_error_endpoints, prepare_calibration_view, render_verification_overlay
from .vector_features import OPTIONS, read_features
from .matrix import read_matrix
from .vector_markers import has_marker_series
from .vector_geometry import Panel, rgb255 as _rgb_tuple_255

try:
    import pdfplumber
except ModuleNotFoundError:  # pragma: no cover - optional runtime fallback
    pdfplumber = None


_WS_CLASS = r"[\s\u3000\xa0]"
_EN_PREFIX = r"(?:(?:Extended\s+Data|Supplementary|Supplemental|Appendix)\s+)"
_EN_NUM = r"[SA]?[0-9０-９]+(?:[.\-][0-9０-９]+)?[A-Za-z]?(?:\s*\([A-Za-z0-9]+\))?"
_ZH_NUM = r"[SA]?[0-9０-９]+(?:[.\-－][A-Za-z0-9０-９]+)?[A-Za-z]?(?:[\s\u3000\xa0]*[（(][^）)]{1,8}[)）])?"
# Reject English & Chinese prose sentences when no caption punctuation follows the label number.
_EN_PROSE_BLOCK = (
    r"(?!(?:shows?|showed|shown|demonstrates?|demonstrated|illustrates?|illustrated|"
    r"presents?|presented|summarizes?|summarized|compares?|compared|indicates?|indicated|"
    r"displays?|displayed|depicts?|depicted|reveals?|revealed|lists?|listed|gives?|gave|"
    r"provides?|provided|reports?|reported|is|was|are|were|has|have|had|can|could|may|might|"
    r"and|to|in|of|with|from|for|that|which)\b)"
)
_ZH_PROSE_BLOCK = (
    r"(?!可以|可看|可得|能够|看出|可见|可知|得出|发现|显示|表明|说明|反映|揭示|列出|给出|统计|汇总|所示|"
    r"结果|中|内|的|和|与|及|为|是|如|见|在|由|从|呈|将|把|采用|利用|对比|比较|分别)"
)

TABLE_CAPTION_RE = re.compile(
    rf"^(?:{_EN_PREFIX}?(?:T\s*a\s*b\s*l\s*e|Tab\.?)\s*{_EN_NUM}"
    rf"(?:[\.\:\|\—\–\-]|$|[\s\u3000\xa0]+{_EN_PROSE_BLOCK})"
    rf"|(?:(?:附|续){_WS_CLASS}*)?表{_WS_CLASS}*{_ZH_NUM}(?![A-Za-z0-9０-９]|[.\-－][A-Za-z0-9０-９])"
    rf"(?:[.:：．、—–\|]|$|[\s\u3000\xa0]*{_ZH_PROSE_BLOCK}))",
    re.IGNORECASE,
)

FIGURE_CAPTION_RE = re.compile(
    rf"^(?:{_EN_PREFIX}?(?:F\s*i\s*g\s*u\s*r\s*e|Fig\.?)\s*{_EN_NUM}"
    rf"(?:[\.\:\|\—\–\-]|$|[\s\u3000\xa0]+{_EN_PROSE_BLOCK})"
    rf"|(?:(?:附|插){_WS_CLASS}*)?图{_WS_CLASS}*{_ZH_NUM}(?![A-Za-z0-9０-９]|[.\-－][A-Za-z0-9０-９])"
    rf"(?:[.:：．、—–\|]|$|[\s\u3000\xa0]*{_ZH_PROSE_BLOCK}))",
    re.IGNORECASE,
)

CAPTION_RE = re.compile(
    rf"(?:{FIGURE_CAPTION_RE.pattern})|(?:{TABLE_CAPTION_RE.pattern})",
    re.IGNORECASE,
)

NUMERIC_TICK_RE = re.compile(
    r"^[+\-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+\-]?\d+)?$"
    r"|^[+\-]?\.\d+(?:[eE][+\-]?\d+)?$"
)

_SUPERSCRIPT_MAP = str.maketrans(
    {
        "⁰": "0",
        "¹": "1",
        "²": "2",
        "³": "3",
        "⁴": "4",
        "⁵": "5",
        "⁶": "6",
        "⁷": "7",
        "⁸": "8",
        "⁹": "9",
        "⁺": "+",
        "⁻": "-",
    }
)
_SIGN_MAP = str.maketrans({"−": "-", "–": "-", "—": "-", "－": "-", "＋": "+", "％": "%"})

_POW10_CARET_RE = re.compile(
    r"^(?:(?P<mant>[+\-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[×xX\*·•]\s*)?"
    r"(?P<sign>[+\-]?)10\s*\^\s*(?:\{(?P<eb>[+\-]?\d+)\}|\((?P<ep>[+\-]?\d+)\)|(?P<e>[+\-]?\d+))$"
)
_POW10_SUP_RE = re.compile(
    r"^(?:(?P<mant>[+\-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[×xX\*·•]\s*)?"
    r"(?P<sign>[+\-]?)10(?P<sup>[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)$"
)
_BASE10_SPAN_RE = re.compile(
    r"^(?:(?:[+\-]?(?:\d+(?:\.\d+)?|\.\d+))?\s*[×xX\*·•]\s*)?[+\-]?10$"
)


def _clean_utf8(text: str) -> str:
    """Return clean UTF-8 text without null bytes or lone surrogates."""
    cleaned = text.replace("\x00", "").replace("\ufeff", "")
    return cleaned.encode("utf-8", errors="replace").decode("utf-8")


def _parse_number(token: str) -> float | None:
    """Parse standard numbers, comma thousands, `%` suffixes, `10^n`, and Unicode superscripts."""
    s = _clean_utf8(token).strip().translate(_SIGN_MAP)
    if not s:
        return None
    if s.endswith("%"):
        s = s[:-1].strip()
        if not s or s.endswith("%"):
            return None

    m_sup = _POW10_SUP_RE.match(s)
    if m_sup:
        exp_str = m_sup.group("sup").translate(_SUPERSCRIPT_MAP)
        if not re.fullmatch(r"[+\-]?\d+", exp_str):
            return None
        if len(exp_str) > 4:
            return None
        exp = int(exp_str)
        if abs(exp) > 100:
            return None
        mant = m_sup.group("mant")
        sign = m_sup.group("sign")
        mant_val = float(mant) if mant else (-1.0 if sign == "-" else 1.0)
        val = mant_val * (10.0 ** exp)
        return val if math.isfinite(val) else None

    m_caret = _POW10_CARET_RE.match(s)
    if m_caret:
        exp_str = m_caret.group("eb") or m_caret.group("ep") or m_caret.group("e")
        if exp_str is None:
            return None
        if len(exp_str) > 4:
            return None
        exp = int(exp_str)
        if abs(exp) > 100:
            return None
        mant = m_caret.group("mant")
        sign = m_caret.group("sign")
        mant_val = float(mant) if mant else (-1.0 if sign == "-" else 1.0)
        val = mant_val * (10.0 ** exp)
        return val if math.isfinite(val) else None

    if not NUMERIC_TICK_RE.match(s):
        return None
    try:
        val = float(s.replace(",", ""))
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _merge_rects(rects: list[tuple[float, float, float, float]], gap: float = 24.0) -> list[tuple[float, float, float, float]]:
    """Iteratively merge overlapping or nearby rectangles within ``gap`` points."""
    merged = list(rects)
    changed = True
    while changed:
        changed = False
        out: list[tuple[float, float, float, float]] = []
        used = [False] * len(merged)
        for i, r1 in enumerate(merged):
            if used[i]:
                continue
            x0, y0, x1, y1 = r1
            used[i] = True
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                ax0, ay0, ax1, ay1 = merged[j]
                if not (ax1 + gap < x0 or ax0 - gap > x1 or ay1 + gap < y0 or ay0 - gap > y1):
                    x0 = min(x0, ax0)
                    y0 = min(y0, ay0)
                    x1 = max(x1, ax1)
                    y1 = max(y1, ay1)
                    used[j] = True
                    changed = True
            out.append((x0, y0, x1, y1))
        merged = out
    return merged


def _extract_captions(page: pymupdf.Page) -> list[dict[str, Any]]:
    captions: list[dict[str, Any]] = []
    for block in page.get_text("blocks"):
        if len(block) < 5:
            continue
        x0, y0, x1, y1 = float(block[0]), float(block[1]), float(block[2]), float(block[3])
        raw_text = _clean_utf8(str(block[4])).strip()
        if not raw_text:
            continue
        one_line = re.sub(r"[\s\u3000\xa0]+", " ", raw_text).strip()
        one_line_nfkc = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", one_line)).strip()
        matched_text: str | None = None
        matched_norm: str | None = None
        if CAPTION_RE.match(one_line_nfkc):
            matched_text = one_line
            matched_norm = one_line_nfkc
        else:
            # Handle blocks where a short axis/panel label precedes the caption line
            raw_lines = [re.sub(r"[\s\u3000\xa0]+", " ", ln).strip() for ln in raw_text.splitlines()]
            raw_lines = [ln for ln in raw_lines if ln]
            if 2 <= len(raw_lines) <= 8:
                for idx in range(1, min(4, len(raw_lines))):
                    prev_lines = raw_lines[:idx]
                    if all(len(p) <= 40 and not p.endswith((",", "，", ";", "；")) for p in prev_lines):
                        candidate = " ".join(raw_lines[idx:])
                        cand_nfkc = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", candidate)).strip()
                        if CAPTION_RE.match(cand_nfkc):
                            matched_text = candidate
                            matched_norm = cand_nfkc
                            break
        if matched_text is not None and matched_norm is not None:
            kind = "table" if TABLE_CAPTION_RE.match(matched_norm) else "figure"
            captions.append(
                {
                    "kind": kind,
                    "text": matched_text,
                    "rect_pts": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                }
            )
    return captions


def _clean_raw_tables(raw_tables: Sequence[Any]) -> list[list[list[str]]]:
    valid: list[list[list[str]]] = []
    for raw_tbl in raw_tables or []:
        cleaned = [
            [re.sub(r"[\s\u3000\xa0]+", " ", _clean_utf8(cell or "")).strip() for cell in row]
            for row in raw_tbl
            if any(_clean_utf8(cell or "").strip() for cell in row)
        ]
        if len(cleaned) >= 2 and max(len(r) for r in cleaned) >= 2:
            valid.append(cleaned)
    return valid


def _extract_page_tables(
    p_page: Any,
    page_drawings: Sequence[dict[str, Any]],
    tbl_captions: Sequence[dict[str, Any]],
    pw: float,
    ph: float,
) -> list[tuple[list[list[str]], str]]:
    """Extract native tables including borderless scientific three-line tables (`三线表`)."""
    # 1. Default line-guided strategy (works for boxed grid tables)
    valid = _clean_raw_tables(p_page.extract_tables() or [])
    if valid:
        out: list[tuple[list[list[str]], str]] = []
        for idx, tbl in enumerate(valid):
            cap = tbl_captions[idx]["text"] if idx < len(tbl_captions) else (tbl_captions[0]["text"] if tbl_captions else "")
            out.append((tbl, cap))
        return out

    # 2. Horizontal-lines + vertical-text strategy (handles standard academic three-line tables)
    valid = _clean_raw_tables(
        p_page.extract_tables(table_settings={"vertical_strategy": "text", "horizontal_strategy": "lines"}) or []
    )
    if valid:
        out = []
        for idx, tbl in enumerate(valid):
            cap = tbl_captions[idx]["text"] if idx < len(tbl_captions) else (tbl_captions[0]["text"] if tbl_captions else "")
            out.append((tbl, cap))
        return out

    # 3. Rule-band cropped text/text fallback when table caption(s) exist on this page
    if not tbl_captions:
        return []

    h_rules: list[tuple[float, float, float]] = []  # (y, x0, x1)
    for d in page_drawings:
        r = d.get("rect")
        if r is None:
            continue
        if r.height <= 3.0 and r.width >= pw * 0.25:
            h_rules.append(((float(r.y0) + float(r.y1)) / 2.0, float(r.x0), float(r.x1)))
        for it in d.get("items", []):
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.y - p2.y) <= 1.2 and abs(p2.x - p1.x) >= pw * 0.25:
                    h_rules.append(((float(p1.y) + float(p2.y)) / 2.0, min(float(p1.x), float(p2.x)), max(float(p1.x), float(p2.x))))

    out = []
    sorted_caps = sorted(tbl_captions, key=lambda c: c["rect_pts"][1])
    for c_idx, cap in enumerate(sorted_caps):
        cap_y1 = float(cap["rect_pts"][3])
        next_y0 = float(sorted_caps[c_idx + 1]["rect_pts"][1]) if c_idx + 1 < len(sorted_caps) else ph
        band_rules = [hr for hr in h_rules if cap_y1 - 6.0 <= hr[0] <= min(next_y0, cap_y1 + 520.0)]
        if len(band_rules) >= 2:
            top_y = max(0.0, min(hr[0] for hr in band_rules) - 2.0)
            bot_y = min(ph, max(hr[0] for hr in band_rules) + 2.0)
            min_x = max(0.0, min(hr[1] for hr in band_rules) - 4.0)
            max_x = min(pw, max(hr[2] for hr in band_rules) + 4.0)
            if max_x > min_x + 40.0 and bot_y > top_y + 18.0:
                cropped = p_page.crop((min_x, top_y, max_x, bot_y))
                c_tbls = _clean_raw_tables(
                    cropped.extract_tables(table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"})
                    or []
                )
                for tbl in c_tbls:
                    out.append((tbl, cap["text"]))
    return out


def inspect_pdf_figures(
    pdf_path: str | Path,
    output_dir: str | Path,
    pages: Sequence[int] | None = None,
    dpi: int = 300,
    extract_tables: bool = True,
) -> dict[str, Any]:
    """Scan a PDF paper for figures, captions, vector plots, and tables; export high-DPI crops & CSVs.

    ``pages`` uses 1-based page numbers (None scans all pages).
    """
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(src)
    page_count = len(doc)
    selected_pages = (
        sorted({int(p) for p in pages if 1 <= int(p) <= page_count})
        if pages is not None
        else list(range(1, page_count + 1))
    )

    figures: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    page_previews: list[dict[str, Any]] = []

    plumber_doc = pdfplumber.open(src) if (extract_tables and pdfplumber is not None) else None
    try:
        for pno in selected_pages:
            page = doc[pno - 1]
            pw, ph = float(page.rect.width), float(page.rect.height)
            captions = _extract_captions(page)
            fig_captions = [c for c in captions if c["kind"] == "figure"]
            tbl_captions = [c for c in captions if c["kind"] == "table"]

            # 1. Collect candidate graphic rectangles (embedded images + non-trivial vector drawings)
            raw_rects: list[tuple[float, float, float, float]] = []
            vector_rects: list[tuple[float, float, float, float]] = []

            for img_info in page.get_image_info(xrefs=False):
                bbox = img_info.get("bbox")
                if not bbox:
                    continue
                x0, y0, x1, y1 = [float(v) for v in bbox]
                if (x1 - x0) >= 40 and (y1 - y0) >= 40:
                    raw_rects.append((x0, y0, x1, y1))

            for d in page.get_drawings():
                r = d.get("rect")
                if r is None:
                    continue
                x0, y0, x1, y1 = float(r.x0), float(r.y0), float(r.x1), float(r.y1)
                w, h = x1 - x0, y1 - y0
                # Ignore full-page background fills or tiny hairline page rules
                if w > pw * 0.96 and h > ph * 0.96:
                    continue
                if w < 1.5 and h < 1.5:
                    continue
                # Ignore isolated header/footer rules near top/bottom margins
                if h <= 2.5 and (y0 < ph * 0.06 or y1 > ph * 0.94):
                    continue
                raw_rects.append((x0, y0, x1, y1))
                vector_rects.append((x0, y0, x1, y1))

            merged_regions = _merge_rects(raw_rects, gap=28.0)
            # Keep meaningful chart/figure-sized regions
            fig_regions = [
                r for r in merged_regions if (r[2] - r[0]) >= 90.0 and (r[3] - r[1]) >= 75.0
            ]
            fig_regions.sort(key=lambda r: (r[1], r[0]))

            # Render compact full-page preview when page has figures or captions
            full_preview_path: str | None = None
            if fig_regions or fig_captions:
                preview_file = out_dir / f"page_{pno:02d}_full.png"
                page.get_pixmap(dpi=150, alpha=False).save(preview_file)
                full_preview_path = str(preview_file.resolve())
                page_previews.append(
                    {
                        "page": pno,
                        "preview_png": full_preview_path,
                        "captions": captions,
                    }
                )

            for f_idx, (x0, y0, x1, y1) in enumerate(fig_regions, 1):
                # Expand slightly to include outer axis tick labels and axis titles
                clip = pymupdf.Rect(
                    max(0.0, x0 - 42.0),
                    max(0.0, y0 - 24.0),
                    min(pw, x1 + 24.0),
                    min(ph, y1 + 36.0),
                )
                fig_file = out_dir / f"page_{pno:02d}_fig_{f_idx:02d}.png"
                pix = page.get_pixmap(clip=clip, dpi=int(dpi), alpha=False)
                pix.save(fig_file)

                # Count vector primitives overlapping this region
                vec_count = sum(
                    1
                    for vx0, vy0, vx1, vy1 in vector_rects
                    if not (vx1 < x0 or vx0 > x1 or vy1 < y0 or vy0 > y1)
                )

                # Match nearest figure caption vertically, preferring same column in multi-column layouts
                matched_caption = ""
                if fig_captions:
                    def _cap_dist(c: dict[str, Any]) -> float:
                        cx0, cy0, cx1, cy1 = c["rect_pts"]
                        v_gap = min(abs(cy0 - y1), abs(y0 - cy1))
                        h_gap = max(0.0, max(x0, cx0) - min(x1, cx1))
                        return v_gap + 2.0 * h_gap

                    best_cap = min(fig_captions, key=_cap_dist)
                    matched_caption = best_cap["text"]

                figures.append(
                    {
                        "figure_id": f"p{pno}_fig{f_idx}",
                        "page": pno,
                        "image_path": str(fig_file.resolve()),
                        "page_preview_path": full_preview_path,
                        "width_px": pix.width,
                        "height_px": pix.height,
                        "rect_pts": [round(clip.x0, 2), round(clip.y0, 2), round(clip.x1, 2), round(clip.y1, 2)],
                        "rect_norm": [
                            round(clip.x0 / pw, 4),
                            round(clip.y0 / ph, 4),
                            round(clip.x1 / pw, 4),
                            round(clip.y1 / ph, 4),
                        ],
                        "vector_primitive_count": vec_count,
                        "has_vector_paths": vec_count >= 12,
                        "caption": matched_caption,
                    }
                )

            # 2. Extract native text tables via pdfplumber (with three-line table fallback)
            if plumber_doc is not None:
                p_page = plumber_doc.pages[pno - 1]
                page_drws = page.get_drawings()
                extracted_pairs = _extract_page_tables(p_page, page_drws, tbl_captions, pw, ph)
                for t_idx, (cleaned, t_cap) in enumerate(extracted_pairs, 1):
                    tbl_csv = out_dir / f"page_{pno:02d}_table_{t_idx:02d}.csv"
                    with tbl_csv.open("w", newline="", encoding="utf-8") as f:
                        csv.writer(f).writerows(cleaned)
                    tables.append(
                        {
                            "table_id": f"p{pno}_tbl{t_idx}",
                            "page": pno,
                            "csv_path": str(tbl_csv.resolve()),
                            "rows": len(cleaned),
                            "cols": max(len(r) for r in cleaned),
                            "caption": t_cap,
                            "preview_rows": cleaned[:4],
                        }
                    )
    finally:
        doc.close()
        if plumber_doc is not None:
            plumber_doc.close()

    return {
        "pdf_path": str(src.resolve()),
        "page_count": page_count,
        "pages_scanned": selected_pages,
        "output_dir": str(out_dir.resolve()),
        "figure_count": len(figures),
        "table_count": len(tables),
        "figures": figures,
        "tables": tables,
        "page_previews": page_previews,
    }


def crop_pdf_region(
    pdf_path: str | Path,
    page_number: int,
    rect: Sequence[float],
    output_path: str | Path,
    normalized: bool = True,
    dpi: int = 350,
    make_calibration_view: bool = True,
) -> dict[str, Any]:
    """Render a high-DPI crop of a single figure/panel directly from PDF vector graphics."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")
    if len(rect) != 4:
        raise ValueError("rect must be [x0, y0, x1, y1]")

    doc = pymupdf.open(src)
    try:
        if not (1 <= int(page_number) <= len(doc)):
            raise ValueError(f"page_number {page_number} out of range 1..{len(doc)}")
        page = doc[int(page_number) - 1]
        pw, ph = float(page.rect.width), float(page.rect.height)
        x0, y0, x1, y1 = [float(v) for v in rect]
        if normalized:
            x0, x1 = x0 * pw, x1 * pw
            y0, y1 = y0 * ph, y1 * ph
        x0, x1 = sorted((max(0.0, x0), min(pw, x1)))
        y0, y1 = sorted((max(0.0, y0), min(ph, y1)))
        if x1 <= x0 + 5 or y1 <= y0 + 5:
            raise ValueError("crop rect is empty or too small")

        clip = pymupdf.Rect(x0, y0, x1, y1)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        pix = page.get_pixmap(clip=clip, dpi=int(dpi), alpha=False)
        pix.save(out)
    finally:
        doc.close()

    res: dict[str, Any] = {
        "pdf_path": str(src.resolve()),
        "page": int(page_number),
        "image_path": str(out.resolve()),
        "width_px": pix.width,
        "height_px": pix.height,
        "rect_pts": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
    }
    if make_calibration_view:
        calib_path = out.with_name(f"{out.stem}_calib.png")
        calib = prepare_calibration_view(out, calib_path)
        res["calibration_view_path"] = calib["calibration_view_path"]
        res["suggested_plot_box"] = calib["suggested_plot_box"]
        res["palette"] = calib["palette"]
    return res


def _fit_linear_axis(pairs: list[tuple[float, float]]) -> tuple[float, float, float, int] | None:
    """Fit ``data = slope * coord + intercept``; return ``(slope, intercept, r2, n_used)``."""
    # Deduplicate points that share nearly identical coordinate
    uniq: list[tuple[float, float]] = []
    for coord, val in sorted(pairs, key=lambda p: p[0]):
        if not uniq or abs(coord - uniq[-1][0]) > 2.0:
            uniq.append((coord, val))
    if len(uniq) < 2:
        return None

    def _lsq(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
        xs = np.asarray([p[0] for p in pts], dtype=np.float64)
        ys = np.asarray([p[1] for p in pts], dtype=np.float64)
        # A fixed absolute range cutoff rejects valid concentrations such as 1e-18.
        if np.ptp(xs) < 1e-6 or np.max(ys) == np.min(ys):
            return 0.0, float(ys[0]), 0.0
        magnitude = float(np.max(np.abs(ys)))
        ys /= magnitude
        slope, intercept = np.polyfit(xs, ys, 1)
        pred = slope * xs + intercept
        ss_res = float(np.sum((ys - pred) ** 2))
        ss_tot = float(np.sum((ys - np.mean(ys)) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
        slope, intercept = float(slope) * magnitude, float(intercept) * magnitude
        if not slope or not math.isfinite(slope) or not math.isfinite(intercept):
            return 0.0, 0.0, 0.0
        return slope, intercept, r2

    slope, intercept, r2 = _lsq(uniq)
    # Never drop down to 2 points (any 2 points trivially have R^2 = 1.0, which would mask log axes)
    if r2 >= 0.995 or len(uniq) <= 3:
        return (slope, intercept, r2, len(uniq))

    # A monotone sequence with a jump can indicate a broken axis. Do not
    # silently discard the end of such a series to obtain an excellent fit.
    gaps = np.diff([v for _, v in uniq])
    if np.all(gaps > 0) or np.all(gaps < 0):
        return slope, intercept, r2, len(uniq)

    # Try dropping a single stray numeric label (e.g., panel number or annotation), keeping >= 3 points
    best: tuple[float, float, float, int] = (slope, intercept, r2, len(uniq))
    for drop_i in range(len(uniq)):
        sub = [p for idx, p in enumerate(uniq) if idx != drop_i]
        s, b, r = _lsq(sub)
        if r > best[2]:
            best = (s, b, r, len(sub))
    return best


def _dedup_axis_ticks(pairs: list[tuple[float, float, float]]) -> list[tuple[float, float]]:
    """Deduplicate ``(coord, value, dist_to_axis)`` ticks, keeping the label nearest the axis."""
    if not pairs:
        return []
    ordered = sorted(pairs, key=lambda p: (p[0], p[2]))
    clusters: list[list[tuple[float, float, float]]] = [[ordered[0]]]
    for item in ordered[1:]:
        if abs(item[0] - clusters[-1][-1][0]) <= 2.0:
            clusters[-1].append(item)
        else:
            clusters.append([item])
    out: list[tuple[float, float]] = []
    for cl in clusters:
        best = min(cl, key=lambda p: p[2])
        out.append((best[0], best[1]))
    return out


def _fit_axis_auto(
    pairs: list[tuple[float, float, float]] | list[tuple[float, float]],
) -> tuple[float, float, float, int, str] | None:
    """Compare linear and log10 fits on the same labels, including narrow ranges.

    Returns ``(slope, intercept, r2, n_used, scale)`` where ``scale`` is ``"linear"`` or ``"log"``.
    """
    if not pairs:
        return None
    if len(pairs[0]) == 3:
        uniq = _dedup_axis_ticks(pairs)  # type: ignore[arg-type]
    else:
        uniq = _dedup_axis_ticks([(p[0], p[1], 0.0) for p in pairs])  # type: ignore[misc]
    if len(uniq) < 2:
        return None

    lin = _fit_linear_axis(uniq)
    # A zero or negative tick contradicts a log scale, even when all the
    # remaining labels fit a geometric progression.
    if len(uniq) >= 3 and all(v > 0.0 for _, v in uniq):
        log_fit = _fit_linear_axis([(c, math.log10(v)) for c, v in uniq])
        if log_fit is not None and log_fit[2] >= 0.995 and (
            lin is None or lin[2] < 0.995 or log_fit[3] > lin[3]
            or (log_fit[3] == lin[3] and log_fit[2] > lin[2] + 1e-10)
        ):
            return (*log_fit, "log")

    if lin is not None:
        return (lin[0], lin[1], lin[2], lin[3], "linear")
    return None


_Tick = tuple[float, float, float]
_Fit = tuple[float, float, float, int, str]


def _tick_marks(
    drawings: Sequence[dict[str, Any]], left: float, top: float, right: float, bottom: float,
) -> dict[str, list[tuple[float, float]]]:
    """Collect short outward strokes at each spine, in (position, length) PDF points."""
    marks: dict[str, list[tuple[float, float]]] = {s: [] for s in ("left", "right", "bottom", "top")}
    for drawing in drawings:
        if drawing.get("color") is None:
            continue
        for item in drawing["items"]:
            if item[0] != "l":
                continue
            p, q = item[1:3]
            x0, x1 = sorted((p.x, q.x))
            y0, y1 = sorted((p.y, q.y))
            if y1 - y0 < 0.2 and 1.0 <= x1 - x0 <= 12:
                if abs(x1 - left) < 0.5:
                    marks["left"].append((y0, x1 - x0))
                if abs(x0 - right) < 0.5:
                    marks["right"].append((y0, x1 - x0))
            if x1 - x0 < 0.2 and 1.0 <= y1 - y0 <= 12:
                if abs(y0 - bottom) < 0.5:
                    marks["bottom"].append((x0, y1 - y0))
                if abs(y1 - top) < 0.5:
                    marks["top"].append((x0, y1 - y0))
    return marks


def _match_marks(labels: list[_Tick], marks: list[tuple[float, float]]) -> list[_Tick]:
    """Use the stroke instead of the glyph center when the match is unambiguous."""
    if not marks:
        return labels
    longest = max(length for _, length in marks)
    major = {c for c, length in marks if length >= longest - 0.25}
    aligned = []
    for c in sorted(major):
        close = [(abs(pos - c), d, v) for pos, v, d in labels if abs(pos - c) <= 2.0]
        if close:
            _, dist, val = min(close)
            aligned.append((c, val, dist))
    # For mixed major/minor ticks prefer a fully labelled major row. Minor
    # mathematical labels are often split into mantissa/exponent fragments.
    if len(aligned) >= 3 and len(aligned) == len(major) and len(major) < len(marks):
        return aligned
    return aligned if len(aligned) == len(labels) else labels


def _two_tick_scale(pairs: list[tuple[float,float]], marks: list[tuple[float,float]]) -> tuple[str|None,int]:
    """Use interior tick spacing as independent evidence when only two labels are printed."""
    (start,a),(stop,b) = sorted(pairs)
    if min(a,b)<=0:
        return "linear",0
    span = stop-start
    inner = np.array(sorted(set(p for p,_ in marks if start+.5 < p < stop-.5)))
    if len(inner)<2:
        return None,len(inner)
    tolerance = min(.45, .1*span/(len(inner)+1))
    regular = np.linspace(start,stop,len(inner)+2)[1:-1]
    if np.max(abs(inner-regular))<=tolerance:
        return "linear",len(inner)
    # Tick locations at 2, 3, ... 9 times a power of ten. Require at least
    # three distinct matches, including marks away from both frame edges.
    log_a,log_b = math.log10(a),math.log10(b)
    if log_b==log_a or len(inner)<3:
        return None,len(inner)
    first,last = sorted((log_a,log_b))
    grid = np.array([p+math.log10(k) for p in range(math.floor(first),math.floor(last)+1)
                     for k in range(1,10)])
    grid = grid[(grid>first+1.e-9)&(grid<last-1.e-9)]
    positions = np.sort(start+(grid-log_a)*span/(log_b-log_a))
    if len(positions)>=len(inner):
        nearest = np.searchsorted(positions,inner)
        left = np.maximum(nearest-1,0)
        right = np.minimum(nearest,len(positions)-1)
        indexes = np.where(abs(positions[left]-inner)<abs(positions[right]-inner),left,right)
        if len(set(indexes))==len(inner) and np.max(abs(positions[indexes]-inner))<=tolerance:
            return "log",len(inner)
    return None,len(inner)


def _resolve_axis(
    sides: dict[str, list[_Tick]],
    marks: dict[str, list[tuple[float, float]]],
    transforms: dict[str, tuple[float, float]],
    extent: tuple[float, float],
    warnings: list[str],
) -> tuple[_Fit | None, dict[str, Any], str | None]:
    """Choose a side, record the labels and residuals, and reject conflicting axes."""
    fits: list[tuple[str, _Fit]] = []
    evidence: dict[str, tuple[str|None,int]] = {}
    matched = {side: _match_marks(ticks, marks[side]) for side, ticks in sides.items()}
    for side, ticks in matched.items():
        multiplier, offset = transforms.get(side, (1.0, 0.0))
        actual = [(c, v * multiplier + offset, dist) for c, v, dist in ticks]
        if any(not math.isfinite(v) for _, v, _ in actual):
            return None, {"side": side}, f"Non-finite tick value on the {side} axis."
        fit = _fit_axis_auto(actual)
        if fit is not None and fit[2] >= 0.995:
            if fit[3]==2:
                pairs=_dedup_axis_ticks(actual)
                evidence[side]=_two_tick_scale(pairs,marks[side])
                if evidence[side][0]=="log":
                    log_fit=_fit_linear_axis([(c,math.log10(v)) for c,v in pairs])
                    if log_fit is not None:
                        fit=(*log_fit,"log")
            fits.append((side, fit))
    if not fits:
        return None, {
            "side": None,
            "ticks_used": 0,
            "candidate_counts": {side: len(ticks) for side, ticks in sides.items()},
        }, None

    # Prefer a fit supported by more labels. A two-tick R² of 1 carries
    # less information than a many-tick fit with slight PDF rounding.
    fits.sort(key=lambda pair: pair[1][3], reverse=True)
    side, fit = fits[0]
    multiplier, offset = transforms.get(side, (1.0, 0.0))
    slope, intercept, r2, n, scale = fit
    ticks = []
    for coord, label in _dedup_axis_ticks(matched[side]):
        value = label * multiplier + offset
        transformed = math.log10(value) if scale == "log" else value
        residual = (transformed - intercept) / slope - coord
        ticks.append({
            "position_pt": coord, "label_value": label, "value": value,
            "residual_pt": residual, "used": True,
        })
    if n < len(ticks):
        max(ticks, key=lambda row: abs(row["residual_pt"]))["used"] = False
        warnings.append(f"An inconsistent {side} tick was omitted. Check the labels and any axis break.")
    if n == 2:
        inferred,count=evidence[side]
        if inferred is None:
            message=f"Two positive {side} labels cannot distinguish linear and log scales. Supply manual calibration."
            return None,{"side":side,"ticks_used":0,"ticks":ticks,"scale":None,
                         "ambiguous_scale":True,"interior_marks":count},message
        if count:
            warnings.append(f"Only two {side} labels. {count} interior marks support the {scale} scale. Verify visually.")
        else:
            warnings.append(f"Only two {side} labels. The linear scale cannot be independently checked.")
    info = {
        "side": side, "scale": scale, "multiplier": multiplier, "offset": offset,
        "position_source": "tick_marks" if matched[side] is not sides[side] else "text_centers",
        "ticks_used": n, "r2": r2, "ticks": ticks,
        "max_residual_pt": max(abs(t["residual_pt"]) for t in ticks if t["used"]),
    }
    if n==2:
        info["interior_marks"]=evidence[side][1]
    if len(fits) > 1:
        other, (m, b, other_r2, other_n, other_scale) = fits[1]
        # Assess disagreement in PDF points, independent of data units.
        if scale != other_scale or any(
            abs((m * c + b - intercept) / slope - c) > 2.0 for c in extent
        ):
            info["conflicting_axis"] = {
                "side": other, "scale": other_scale, "r2": other_r2, "ticks_used": other_n,
                "multiplier": transforms.get(other, (1.0, 0.0))[0],
                "offset": transforms.get(other, (1.0, 0.0))[1],
                "labels": _dedup_axis_ticks(sides[other]),
            }
            return None, info, (
                f"Conflicting numeric axes on the {side} and {other}. "
                "Calibrate each series separately against its own axis."
            )
    # Guard exponentiation and downstream coordinate conversion outside the
    # tick range, particularly when a tight crop leaves only a few labels.
    try:
        limits = [slope * c + intercept for c in extent]
        if scale == "log":
            limits = [10.0 ** v for v in limits]
        if not all(math.isfinite(v) for v in limits) or limits[0] == limits[1] or (
            scale == "log" and min(limits) <= 0
        ):
            raise OverflowError
    except OverflowError:
        return None, info, f"Invalid data limits on the {side} axis. Check the crop and tick labels."
    return fit, info, None


def _is_neutral_or_white(rgb: tuple[int, int, int] | None) -> bool:
    if rgb is None:
        return True
    r, g, b = rgb
    if min(r, g, b) > 235:
        return True  # white background
    if max(r, g, b) < 35:
        return True  # black axis/frame
    if max(r, g, b) - min(r, g, b) < 14 and min(r, g, b) > 195:
        return True  # light gray gridline
    return False


def _cluster_coords(values: Sequence[float], tol: float = 1.2) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    groups: list[list[float]] = [[ordered[0]]]
    for v in ordered[1:]:
        if v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [float(sum(g) / len(g)) for g in groups]


def _extract_rects_from_drawing(d: dict[str, Any]) -> list[pymupdf.Rect]:
    """Return rectangle(s) represented by a drawing (`op == 're'` or closed 3–5 line box)."""
    items = d.get("items", [])
    rect_items = [it[1] for it in items if it[0] == "re"]
    if rect_items:
        return rect_items
    if len(items) in (3, 4, 5) and all(it[0] == "l" for it in items):
        r = d.get("rect")
        if r is None or r.width < 2.0 or r.height < 2.0:
            return []
        n_h = 0
        n_v = 0
        xs: list[float] = []
        ys: list[float] = []
        for _, p1, p2 in items:
            if abs(p1.y - p2.y) <= 1.0:
                if abs(p2.x - p1.x) >= 1.0:
                    n_h += 1
            elif abs(p1.x - p2.x) <= 1.0:
                if abs(p2.y - p1.y) >= 1.0:
                    n_v += 1
            else:
                return []
            xs.extend([float(p1.x), float(p2.x)])
            ys.extend([float(p1.y), float(p2.y)])
        first_pt = items[0][1]
        last_pt = items[-1][2]
        is_closed = bool(d.get("closePath")) or math.hypot(first_pt.x - last_pt.x, first_pt.y - last_pt.y) <= 1.2
        if is_closed and n_h >= 1 and n_v >= 1:
            ux = _cluster_coords(xs, tol=1.2)
            uy = _cluster_coords(ys, tol=1.2)
            if len(ux) == 2 and len(uy) == 2:
                return [pymupdf.Rect(ux[0], uy[0], ux[1], uy[1])]
    return []


def _sample_cubic_bezier(
    p1: pymupdf.Point,
    p2: pymupdf.Point,
    p3: pymupdf.Point,
    p4: pymupdf.Point,
) -> list[tuple[float, float]]:
    """Sample a cubic Bezier curve into an ordered polyline."""
    ctrl_len = (
        math.hypot(p2.x - p1.x, p2.y - p1.y)
        + math.hypot(p3.x - p2.x, p3.y - p2.y)
        + math.hypot(p4.x - p3.x, p4.y - p3.y)
    )
    n_steps = max(4, min(24, int(math.ceil(ctrl_len / 4.0))))
    pts: list[tuple[float, float]] = []
    for k in range(n_steps + 1):
        t = k / n_steps
        mt = 1.0 - t
        x = (mt**3) * p1.x + 3.0 * (mt**2) * t * p2.x + 3.0 * mt * (t**2) * p3.x + (t**3) * p4.x
        y = (mt**3) * p1.y + 3.0 * (mt**2) * t * p2.y + 3.0 * mt * (t**2) * p3.y + (t**3) * p4.y
        pts.append((float(x), float(y)))
    return pts


def _extract_subpaths(items: Sequence[Any]) -> list[list[tuple[float, float]]]:
    """Split drawing ``l`` and ``c`` items into connected ordered polylines."""
    subpaths: list[list[tuple[float, float]]] = []
    for it in items:
        op = it[0]
        if op == "l":
            p1, p2 = it[1], it[2]
            seg = [(float(p1.x), float(p1.y)), (float(p2.x), float(p2.y))]
        elif op == "c":
            seg = _sample_cubic_bezier(it[1], it[2], it[3], it[4])
        else:
            continue
        if subpaths and math.hypot(subpaths[-1][-1][0] - seg[0][0], subpaths[-1][-1][1] - seg[0][1]) <= 1.5:
            subpaths[-1].extend(seg[1:])
        else:
            subpaths.append(seg)
    return subpaths


def _merge_collinear_segments(
    segs: list[tuple[float, float, float]],
    coord_tol: float = 0.8,
    gap_tol: float = 2.0,
) -> list[tuple[float, float, float]]:
    """Merge collinear touching/overlapping segments ``(fixed_coord, start, end)``."""
    if not segs:
        return []
    ordered = sorted(segs, key=lambda s: (round(s[0], 1), s[1], s[2]))
    merged: list[list[float]] = []
    for coord, s0, s1 in ordered:
        placed = False
        for m in merged:
            if abs(m[0] - coord) <= coord_tol and not (s1 + gap_tol < m[1] or s0 - gap_tol > m[2]):
                m[0] = (m[0] + coord) / 2.0
                m[1] = min(m[1], s0)
                m[2] = max(m[2], s1)
                placed = True
                break
        if not placed:
            merged.append([coord, s0, s1])
    return [(m[0], m[1], m[2]) for m in merged]


def _extract_axis_tokens(
    page: pymupdf.Page,
    region: pymupdf.Rect,
    drawings: Sequence[dict[str, Any]],
    ax_left: float,
    ax_top: float,
    ax_right: float,
    ax_bottom: float,
) -> list[dict[str, Any]]:
    """Extract horizontal text tokens with superscript power-of-10 merging and vector minus recovery."""
    # 1. Collect tiny horizontal dark vector minus-sign glyphs outside the plot frame (excluding axis ticks)
    minus_dashes: list[tuple[float, float, float, float]] = []
    for d in drawings:
        r = d.get("rect")
        if r is None:
            continue
        if not (2.0 <= r.width <= 10.5 and r.height <= 2.4):
            continue
        if r.width / max(r.height, 0.1) < 2.2:
            continue
        fill_rgb = _rgb_tuple_255(d.get("fill"))
        stroke_rgb = _rgb_tuple_255(d.get("color"))
        is_dark = (fill_rgb is not None and max(fill_rgb) < 120) or (
            stroke_rgb is not None and max(stroke_rgb) < 120
        )
        if not is_dark:
            continue
        # Skip axis tick marks that touch any plot spine
        if (
            abs(r.x1 - ax_left) <= 1.5
            or abs(r.x0 - ax_left) <= 1.5
            or abs(r.x0 - ax_right) <= 1.5
            or abs(r.x1 - ax_right) <= 1.5
            or abs(r.y0 - ax_bottom) <= 1.5
            or abs(r.y1 - ax_top) <= 1.5
        ):
            continue
        # Must lie outside the plot interior
        cx = (r.x0 + r.x1) / 2.0
        cy = (r.y0 + r.y1) / 2.0
        if ax_left + 1.0 < cx < ax_right - 1.0 and ax_top + 1.0 < cy < ax_bottom - 1.0:
            continue
        minus_dashes.append((float(r.x0), float(r.y0), float(r.x1), float(r.y1)))

    # 2. Extract horizontal text spans via dict; split multi-word spans via overlapping words
    raw_words = page.get_text("words", clip=region)
    tokens: list[dict[str, Any]] = []
    text_dict = page.get_text("dict", clip=region)
    for blk in text_dict.get("blocks", []):
        if blk.get("type", 0) != 0:
            continue
        for line in blk.get("lines", []):
            ldir = line.get("dir", (1.0, 0.0))
            # Skip rotated vertical text (e.g., rotated Y-axis titles)
            if abs(float(ldir[0])) < 0.7:
                continue
            for span in line.get("spans", []):
                stext = _clean_utf8(str(span.get("text", ""))).strip()
                if not stext:
                    continue
                sx0, sy0, sx1, sy1 = [float(v) for v in span["bbox"]]
                ssize = float(span.get("size", 10.0))
                parts = stext.split()
                # Keep a mantissa, multiplication sign and base together so
                # the superscript below is attached to the correct number.
                if len(parts) <= 1 or _BASE10_SPAN_RE.fullmatch(stext.translate(_SIGN_MAP)):
                    tokens.append(
                        {
                            "x0": sx0,
                            "y0": sy0,
                            "x1": sx1,
                            "y1": sy1,
                            "cy_ref": (sy0 + sy1) / 2.0,
                            "text": stext,
                            "size": ssize,
                        }
                    )
                else:
                    matched_words = [
                        w
                        for w in raw_words
                        if (w[0] + w[2]) / 2.0 >= sx0 - 1.5
                        and (w[0] + w[2]) / 2.0 <= sx1 + 1.5
                        and (w[1] + w[3]) / 2.0 >= sy0 - 2.0
                        and (w[1] + w[3]) / 2.0 <= sy1 + 2.0
                    ]
                    if matched_words:
                        for wx0, wy0, wx1, wy1, wtext, *_ in matched_words:
                            wt = _clean_utf8(str(wtext)).strip()
                            if wt:
                                tokens.append(
                                    {
                                        "x0": float(wx0),
                                        "y0": float(wy0),
                                        "x1": float(wx1),
                                        "y1": float(wy1),
                                        "cy_ref": (float(wy0) + float(wy1)) / 2.0,
                                        "text": wt,
                                        "size": ssize,
                                    }
                                )
                    else:
                        tokens.append(
                            {
                                "x0": sx0,
                                "y0": sy0,
                                "x1": sx1,
                                "y1": sy1,
                                "cy_ref": (sy0 + sy1) / 2.0,
                                "text": stext,
                                "size": ssize,
                            }
                        )

    # 3. Merge base-10 spans with raised smaller-font superscript exponent spans (e.g., matplotlib 10^-2, 10^3)
    used_tok = [False] * len(tokens)
    used_dash = [False] * len(minus_dashes)
    merged_tokens: list[dict[str, Any]] = []

    for i, tok in enumerate(tokens):
        if used_tok[i]:
            continue
        t_norm = tok["text"].translate(_SIGN_MAP).strip()
        if _BASE10_SPAN_RE.match(t_norm):
            best_j: int | None = None
            best_gap = 1e9
            for j, cand in enumerate(tokens):
                if j == i or used_tok[j]:
                    continue
                if cand["size"] >= tok["size"] * 0.88:
                    continue
                if cand["y1"] >= tok["y1"] - max(1.0, tok["size"] * 0.12):
                    continue
                if cand["y0"] > tok["y0"] + tok["size"] * 0.40:
                    continue
                gap = cand["x0"] - tok["x1"]
                if not (-1.0 <= gap <= max(9.5, tok["size"] * 1.15)):
                    continue
                c_norm = cand["text"].translate(_SIGN_MAP).strip()
                if not re.fullmatch(r"[+\-]?\d+", c_norm):
                    continue
                if gap < best_gap:
                    best_gap = gap
                    best_j = j
            if best_j is not None:
                exp_tok = tokens[best_j]
                exp_str = exp_tok["text"].translate(_SIGN_MAP).strip()
                if not exp_str.startswith(("+", "-")):
                    # Look for a vector-drawn minus sign in the gap between "10" and the exponent
                    for d_i, (dx0, dy0, dx1, dy1) in enumerate(minus_dashes):
                        if used_dash[d_i]:
                            continue
                        dcy = (dy0 + dy1) / 2.0
                        if (
                            dx0 >= tok["x1"] - 1.0
                            and dx1 <= exp_tok["x0"] + 1.2
                            and exp_tok["y0"] - 1.5 <= dcy <= exp_tok["y1"] + 1.5
                        ):
                            exp_str = "-" + exp_str
                            used_dash[d_i] = True
                            break
                used_tok[i] = True
                used_tok[best_j] = True
                merged_tokens.append(
                    {
                        "x0": tok["x0"],
                        "y0": min(tok["y0"], exp_tok["y0"]),
                        "x1": exp_tok["x1"],
                        "y1": max(tok["y1"], exp_tok["y1"]),
                        "cy_ref": tok["cy_ref"],
                        "text": f"{t_norm}^{exp_str}",
                        "size": tok["size"],
                    }
                )
                continue

    for i, tok in enumerate(tokens):
        if not used_tok[i]:
            merged_tokens.append(dict(tok))

    # 4. Recover vector-drawn minus signs immediately left of positive numeric tokens (e.g., matplotlib -20)
    for tok in merged_tokens:
        t_norm = tok["text"].translate(_SIGN_MAP).strip()
        if t_norm.startswith(("+", "-")):
            continue
        num = _parse_number(t_norm)
        if num is None or num <= 0.0:
            continue
        h = max(1.0, tok["y1"] - tok["y0"])
        max_gap = max(6.5, tok["size"] * 0.85)
        for d_i, (dx0, dy0, dx1, dy1) in enumerate(minus_dashes):
            if used_dash[d_i]:
                continue
            dcy = (dy0 + dy1) / 2.0
            if (
                tok["x0"] - max_gap <= dx1 <= tok["x0"] + 1.2
                and tok["y0"] + 0.12 * h <= dcy <= tok["y1"] - 0.12 * h
            ):
                tok["text"] = "-" + tok["text"]
                tok["x0"] = min(tok["x0"], dx0)
                used_dash[d_i] = True
                break

    # A PDF font switch for the minus sign often splits 1e−9 into two
    # adjacent text spans. Never treat the trailing exponent as a tick.
    consumed: set[int] = set()
    for tok in merged_tokens:
        if not re.fullmatch(r"[+\-]?(?:\d+(?:\.\d+)?|\.\d+)[eE]", tok["text"].translate(_SIGN_MAP)):
            continue
        for i, cand in enumerate(merged_tokens):
            if i in consumed or not (-1.0 <= cand["x0"] - tok["x1"] <= 3.0):
                continue
            if abs(cand["cy_ref"] - tok["cy_ref"]) > 1.0:
                continue
            exp = cand["text"].translate(_SIGN_MAP)
            if re.fullmatch(r"[+\-]?\d+", exp):
                tok.update(text=tok["text"] + exp, x1=cand["x1"])
                consumed.add(i)
                break
    return [tok for i, tok in enumerate(merged_tokens) if i not in consumed]


def _axis_annotations(
    tokens: list[dict[str, Any]], left: float, top: float, right: float, bottom: float,
) -> tuple[list[dict[str, Any]], dict[str, tuple[float, float]], str | None]:
    """Recognize separate scientific multipliers and offsets in the plot margins.

    Matplotlib puts a Y annotation just above its spine and an X annotation
    beyond the row of labels, flush with the right edge. Treat opposite sides
    separately because identical printed ticks can have different units.
    """
    transforms: dict[str, tuple[float, float]] = {}
    labels = []
    for tok in tokens:
        text = tok["text"].translate(_SIGN_MAP).replace(" ", "")
        at_right = abs(tok["x1"] - right) <= 2
        if abs(tok["x0"] - left) <= 2 and top - 8 <= tok["y1"] <= top + 3:
            side = "left"
        elif at_right and top - 8 <= tok["y1"] <= top + 3:
            side = "right"
        elif at_right and 1.4 * tok["size"] <= tok["cy_ref"] - bottom <= 45:
            side = "bottom"
        elif at_right and 1.4 * tok["size"] <= top - tok["cy_ref"] <= 45:
            side = "top"
        else:
            labels.append(tok)
            continue
        if not re.match(
            r"^(?:1[eE]|[+\-]\d+(?:\.\d+)?(?:[eE]|[×xX·]10|\^|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺])|[×xX·]10)", text
        ):
            labels.append(tok)
            continue
        number = _parse_number(text.lstrip("×xX·"))
        # In mathtext a combined multiplier and offset may be separate spans.
        # Do not apply just half the expression.
        adjacent = any(
            other is not tok and abs(other["cy_ref"] - tok["cy_ref"]) <= 2
            and min(abs(tok["x1"] - other["x0"]), abs(other["x1"] - tok["x0"])) <= 3
            for other in tokens
        )
        if adjacent or number is None or number == 0 or side in transforms or text in {"×10", "x10", "X10", "·10"}:
            return [], {}, f"Ambiguous {side} axis annotation {text!r}. Check the multiplier or offset."
        transforms[side] = (1.0, number) if text.startswith(("+", "-")) else (number, 0.0)
    return labels, transforms, None


def _group_category_labels(
    raw_items: list[tuple[float, float, float, float, str]],
    axis: str,
) -> list[tuple[float, str]]:
    """Group adjacent word tokens into clean category labels for categorical X or Y axes."""
    if not raw_items:
        return []
    if axis == "y":
        # Group tokens on the same horizontal row (same Y center within 4 pt) into one label
        ordered = sorted(raw_items, key=lambda it: ((it[1] + it[3]) / 2.0, it[0]))
        rows: list[list[tuple[float, float, float, float, str]]] = []
        for it in ordered:
            cy = (it[1] + it[3]) / 2.0
            if rows and abs(cy - float(np.mean([(r[1] + r[3]) / 2.0 for r in rows[-1]]))) <= 4.5:
                rows[-1].append(it)
            else:
                rows.append([it])
        out: list[tuple[float, str]] = []
        for row in rows:
            row.sort(key=lambda r: r[0])
            text = " ".join(r[4] for r in row).strip()
            cy = float(np.mean([(r[1] + r[3]) / 2.0 for r in row]))
            if text and len(text) <= 48:
                out.append((cy, text))
        return out

    # axis == "x": keep only the row closest to the X axis when an axis title sits below tick labels
    ordered = sorted(raw_items, key=lambda it: (it[1], it[0]))
    min_y0 = ordered[0][1]
    near_row = [it for it in ordered if it[1] <= min_y0 + 9.0]
    near_row.sort(key=lambda it: it[0])
    groups: list[list[tuple[float, float, float, float, str]]] = []
    for it in near_row:
        if groups and it[0] - groups[-1][-1][2] <= 0.8:
            groups[-1].append(it)
        else:
            groups.append([it])
    out_x: list[tuple[float, str]] = []
    for grp in groups:
        text = " ".join(g[4] for g in grp).strip()
        cx = (grp[0][0] + grp[-1][2]) / 2.0
        if text and len(text) <= 36:
            out_x.append((cx, text))
    return out_x


def extract_pdf_vector_plot(
    pdf_path: str | Path,
    page_number: int,
    rect_norm: Sequence[float] | None = None,
    output_csv: str | Path | None = None,
    verify_image: str | Path | None = None,
    dpi: int = 250,
    *,
    chart_type: str = "auto",
    config: dict[str, Any] | None = None,
    original_image: str | Path | None = None,
) -> dict[str, Any]:
    """Read curves and bars or explicitly request an individual kind of vector geometry.

    In matrix mode, read selectable text inside a supplied grid or repeated PDF tiles.
    Other modes use PDF vector geometry + embedded tick-label text to calibrate linear or log10 axes
    automatically (requires tick regression R^2 >= 0.995) and reads vector vertices
    (including cubic Beziers and monochrome curves) and vertical/horizontal bar heights
    (colored, grayscale, black, white, or outlined) with single/compound/colored error bars.
    Returns success=False for unresolved axes, incompatible scales or raster/scanned PDFs.
    Inspect axis_diagnostics and the source figure before reporting the numbers.
    """
    cfg = {} if config is None else config
    if not isinstance(cfg, dict) or not isinstance(cfg.get("metadata",{}),dict):
        raise ValueError("PDF config and metadata must be objects")
    if chart_type not in ("auto", "matrix", *OPTIONS):
        raise ValueError(f"Unknown PDF geometry {chart_type!r}")
    if chart_type == "auto" and cfg.keys() - {"expected_count","metadata"}:
        raise ValueError("Choose an explicit PDF type to use feature options")
    expected = cfg.get("expected_count")
    if expected is not None and (type(expected) is not int or expected<1):
        raise ValueError("expected_count must be a positive integer")
    paths = [Path(p).resolve() for p in (pdf_path,output_csv,verify_image,original_image) if p]
    if len(set(paths)) != len(paths):
        raise ValueError("PDF input and output paths must be distinct")
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")

    doc = pymupdf.open(src)
    try:
        if not (1 <= int(page_number) <= len(doc)):
            raise ValueError(f"page_number {page_number} out of range 1..{len(doc)}")
        page = doc[int(page_number) - 1]
        if page.rotation:
            return {"success":False, "is_vector":False,
                    "reason":"Rotated PDF page. Crop and calibrate the displayed image to avoid rotated coordinates."}
        panel = Panel.from_page(page,rect_norm,dpi)
        region = panel.clip

        def _rect_overlaps(r: pymupdf.Rect, box: pymupdf.Rect) -> bool:
            return not (r.x1 < box.x0 or r.x0 > box.x1 or r.y1 < box.y0 or r.y0 > box.y1)

        drawings = [
            d
            for d in page.get_drawings()
            if d.get("rect") is not None and _rect_overlaps(d["rect"], region)
        ]
        if chart_type == "matrix":
            return read_matrix(page, panel, drawings, cfg, _parse_number, output_csv, verify_image, original_image)
        if chart_type != "auto" and "calibration" in cfg:
            return read_features(page,panel,drawings,chart_type,cfg,output_csv,verify_image,original_image)
        if len(drawings) < 2:
            return {
                "success": False,
                "is_vector": False,
                "reason": "Too few vector paths detected; use raster image calibration workflow.",
            }

        def _is_opaque(opacity: Any, min_alpha: float) -> bool:
            if opacity is None:
                return True
            try:
                return float(opacity) >= min_alpha
            except (TypeError, ValueError):
                return True

        # 1. Detect axis box from stroked lines, filled thin rectangles/polygons (Origin/Illustrator/CorelDraw),
        #    or non-full-page plot box rectangles (midpoints must lie inside `region` to avoid neighboring panels)
        h_segs: list[tuple[float, float, float]] = []  # (y, x0, x1)
        v_segs: list[tuple[float, float, float]] = []  # (x, y0, y1)
        fallback_h: list[tuple[float, float, float]] = []
        fallback_v: list[tuple[float, float, float]] = []

        def _h_in_region(y: float, x0: float, x1: float) -> bool:
            return region.contains(pymupdf.Point((x0 + x1) / 2.0, y))

        def _v_in_region(x: float, y0: float, y1: float) -> bool:
            return region.contains(pymupdf.Point(x, (y0 + y1) / 2.0))

        for d in drawings:
            stroke = _rgb_tuple_255(d.get("color")) if _is_opaque(d.get("stroke_opacity"), 0.25) else None
            fill = _rgb_tuple_255(d.get("fill")) if _is_opaque(d.get("fill_opacity"), 0.25) else None
            is_dark_stroke = stroke is not None and max(stroke) < 120
            is_gray_stroke = (
                stroke is not None
                and not is_dark_stroke
                and max(stroke) < 205
                and (max(stroke) - min(stroke)) < 20
            )
            is_dark_fill = fill is not None and max(fill) < 120
            is_gray_fill = (
                fill is not None
                and not is_dark_fill
                and max(fill) < 205
                and (max(fill) - min(fill)) < 20
            )

            r_draw = d.get("rect")
            has_re = False
            for item in d.get("items", []):
                op = item[0]
                if op == "l" and (is_dark_stroke or is_gray_stroke):
                    p1, p2 = item[1], item[2]
                    if abs(p1.y - p2.y) <= 1.2 and abs(p2.x - p1.x) >= region.width * 0.20:
                        seg_h = ((p1.y + p2.y) / 2.0, min(p1.x, p2.x), max(p1.x, p2.x))
                        if _h_in_region(*seg_h):
                            (h_segs if is_dark_stroke else fallback_h).append(seg_h)
                    elif abs(p1.x - p2.x) <= 1.2 and abs(p2.y - p1.y) >= region.height * 0.18:
                        seg_v = ((p1.x + p2.x) / 2.0, min(p1.y, p2.y), max(p1.y, p2.y))
                        if _v_in_region(*seg_v):
                            (v_segs if is_dark_stroke else fallback_v).append(seg_v)
                elif op == "re":
                    has_re = True
                    rr = item[1]
                    # Skip full-page / full-region canvas background rectangles
                    if rr.width >= region.width * 0.94 and rr.height >= region.height * 0.94:
                        continue
                    # Thin filled rectangle axes (Origin / CorelDraw / Illustrator)
                    if is_dark_fill or is_gray_fill:
                        if rr.height <= 3.0 and rr.width >= region.width * 0.20:
                            seg_h = ((rr.y0 + rr.y1) / 2.0, rr.x0, rr.x1)
                            if _h_in_region(*seg_h):
                                (h_segs if is_dark_fill else fallback_h).append(seg_h)
                            continue
                        if rr.width <= 3.0 and rr.height >= region.height * 0.18:
                            seg_v = ((rr.x0 + rr.x1) / 2.0, rr.y0, rr.y1)
                            if _v_in_region(*seg_v):
                                (v_segs if is_dark_fill else fallback_v).append(seg_v)
                            continue
                    if rr.width >= region.width * 0.25 and rr.height >= region.height * 0.20:
                        if not region.contains(pymupdf.Point((rr.x0 + rr.x1) / 2.0, (rr.y0 + rr.y1) / 2.0)):
                            continue
                        if is_dark_stroke:
                            h_segs.append((rr.y0, rr.x0, rr.x1))
                            h_segs.append((rr.y1, rr.x0, rr.x1))
                            v_segs.append((rr.x0, rr.y0, rr.y1))
                            v_segs.append((rr.x1, rr.y0, rr.y1))
                        elif is_gray_stroke or fill is not None:
                            fallback_h.append((rr.y0, rr.x0, rr.x1))
                            fallback_h.append((rr.y1, rr.x0, rr.x1))
                            fallback_v.append((rr.x0, rr.y0, rr.y1))
                            fallback_v.append((rr.x1, rr.y0, rr.y1))

            # Thin filled closed polygon axes (e.g., 4-line filled rects in Illustrator/CNKI PDFs)
            if not has_re and r_draw is not None and (is_dark_fill or is_gray_fill):
                if r_draw.height <= 3.0 and r_draw.width >= region.width * 0.20:
                    seg_h = ((r_draw.y0 + r_draw.y1) / 2.0, r_draw.x0, r_draw.x1)
                    if _h_in_region(*seg_h):
                        (h_segs if is_dark_fill else fallback_h).append(seg_h)
                elif r_draw.width <= 3.0 and r_draw.height >= region.height * 0.18:
                    seg_v = ((r_draw.x0 + r_draw.x1) / 2.0, r_draw.y0, r_draw.y1)
                    if _v_in_region(*seg_v):
                        (v_segs if is_dark_fill else fallback_v).append(seg_v)

        if not h_segs:
            h_segs = fallback_h
        if not v_segs:
            v_segs = fallback_v

        if not h_segs or not v_segs:
            return {
                "success": False,
                "is_vector": True,
                "reason": "Could not detect vector axis lines; fall back to prepare_calibration_view.",
            }

        # Merge collinear broken/segmented axis spines (e.g., broken X axes with a small gap)
        h_segs = _merge_collinear_segments(h_segs, coord_tol=1.5, gap_tol=12.0)
        v_segs = _merge_collinear_segments(v_segs, coord_tol=1.5, gap_tol=12.0)

        # Prefer intersecting (H, V) spine pairs to ignore stray header rules or neighboring panels
        paired: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
        for hs in h_segs:
            hy, hx0, hx1 = hs
            for vs in v_segs:
                vx, vy0, vy1 = vs
                if hx0 - 6.0 <= vx <= hx0 + 6.0 and vy0 - 6.0 <= hy <= vy1 + 6.0:
                    paired.append((hs, vs))
        if paired:
            h_pick, left_seg = max(
                paired,
                key=lambda pair: (
                    (pair[0][2] - pair[0][1]) + (pair[1][2] - pair[1][1]),
                    pair[0][0],
                    -pair[1][0],
                ),
            )
            ax_left = left_seg[0]
            ax_right = h_pick[2]
            if abs(h_pick[0] - left_seg[1]) <= 6.0:
                # Top-left L-axis (e.g., soil depth profiles with X axis at top)
                ax_top = h_pick[0]
                ax_bottom = left_seg[2]
            elif abs(h_pick[0] - left_seg[2]) <= 6.0:
                # Standard bottom-left L-axis
                ax_top = left_seg[1]
                ax_bottom = h_pick[0]
            else:
                # Midline y=0 horizontal axis intersecting vertical spine
                ax_top = left_seg[1]
                ax_bottom = left_seg[2]
        else:
            bottom_seg = max(h_segs, key=lambda s: ((s[2] - s[1]), s[0]))
            left_seg = max(v_segs, key=lambda s: ((s[2] - s[1]), -s[0]))
            ax_bottom, ax_left, ax_right = bottom_seg[0], min(bottom_seg[1], left_seg[0]), bottom_seg[2]
            ax_top = left_seg[1]

        if ax_right <= ax_left + 30 or ax_bottom <= ax_top + 30:
            return {
                "success": False,
                "is_vector": True,
                "reason": "Detected vector axis frame is degenerate; fall back to visual calibration.",
            }

        # 2. Extract numeric & category tick labels (supports 10^n, superscripts, %, commas, vector minus signs)
        tokens = _extract_axis_tokens(page, region, drawings, ax_left, ax_top, ax_right, ax_bottom)
        tokens, transforms, annotation_error = _axis_annotations(tokens, ax_left, ax_top, ax_right, ax_bottom)
        if annotation_error:
            return {"success": False, "is_vector": True, "reason": annotation_error}
        x_tick_bottom: list[tuple[float, float, float]] = []
        x_tick_top: list[tuple[float, float, float]] = []
        y_tick_left: list[tuple[float, float, float]] = []
        y_tick_right: list[tuple[float, float, float]] = []
        x_cat_raw: list[tuple[float, float, float, float, str]] = []
        y_cat_raw: list[tuple[float, float, float, float, str]] = []

        for tok in tokens:
            tx0, ty0, tx1, ty1 = tok["x0"], tok["y0"], tok["x1"], tok["y1"]
            text = tok["text"]
            cx = (tx0 + tx1) / 2.0
            cy = tok["cy_ref"]
            num = _parse_number(text)

            # Bottom X-axis labels (strictly below ax_bottom so Y=0 ticks at the corner never bleed into X)
            if (
                cy > ax_bottom + 1.0
                and ax_bottom - 2.0 <= ty0 <= ax_bottom + 26.0
                and ax_left - 18.0 <= cx <= ax_right + 18.0
            ):
                if num is not None:
                    x_tick_bottom.append((cx, num, abs(ty0 - ax_bottom)))
                elif len(text) <= 28:
                    x_cat_raw.append((tx0, ty0, tx1, ty1, text))
            # Top X-axis labels (e.g., soil depth profiles)
            if (
                cy < ax_top - 1.0
                and ax_top - 26.0 <= ty1 <= ax_top + 2.0
                and ax_left - 18.0 <= cx <= ax_right + 18.0
            ):
                if num is not None:
                    x_tick_top.append((cx, num, abs(ax_top - ty1)))
            # Left Y-axis labels (strictly left of ax_left & not below ax_bottom so X=0 ticks never bleed into Y)
            if (
                # Small single-digit labels can be closer to a spine than
                # the centre-distance cutoff even when the entire glyph is outside.
                (cx < ax_left - 1.5 or tx1 <= ax_left - .1)
                and ax_left - 130.0 <= tx1 <= ax_left + 1.5
                and ax_top - 8.0 <= cy <= ax_bottom + 8.0
                and ty0 < ax_bottom + 1.0
            ):
                if num is not None and tx1 >= ax_left - 60.0:
                    y_tick_left.append((cy, num, abs(ax_left - tx1)))
                elif num is None and len(text) <= 32:
                    y_cat_raw.append((tx0, ty0, tx1, ty1, text))
            # Right Y-axis labels (fallback)
            if (
                (cx > ax_right + 1.5 or tx0 >= ax_right + .1)
                and ax_right - 1.5 <= tx0 <= ax_right + 60.0
                and ax_top - 8.0 <= cy <= ax_bottom + 8.0
                and ty0 < ax_bottom + 1.0
            ):
                if num is not None:
                    y_tick_right.append((cy, num, abs(tx0 - ax_right)))

        x_cat_labels = _group_category_labels(x_cat_raw, axis="x")
        # Keep only left-Y category rows whose rightmost token sits reasonably close to ax_left
        y_cat_filtered = [it for it in y_cat_raw if it[2] <= ax_left + 3.0]
        y_cat_labels = _group_category_labels(y_cat_filtered, axis="y")

        warnings: list[str] = []
        # A parenthesized multiplier within an axis title is a unit convention.
        # Keep printed coordinates and flag it separately from formatter offsets.
        for tok in tokens:
            note = tok["text"].translate(_SIGN_MAP).replace(" ", "")
            if not re.search(r"[(（\[]((?:1[eE][+-]?\d+)|(?:[×xX·]?10(?:\^[+-]?\d+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)))[)）\]]", note):
                continue
            cx, cy = (tok["x0"] + tok["x1"]) / 2, tok["cy_ref"]
            if ax_left <= cx <= ax_right and (0 < cy - ax_bottom < 50 or 0 < ax_top - cy < 50):
                label_axis = "X"
            elif ax_top <= cy <= ax_bottom and (0 < ax_left - cx < 60 or 0 < cx - ax_right < 60):
                label_axis = "Y"
            else:
                continue
            warnings.append(f"{label_axis} title contains {note}. Its unit factor was not applied. "
                            "Verify the units before converting values.")
        marks = _tick_marks(drawings, ax_left, ax_top, ax_right, ax_bottom)
        y_fit, y_info, y_error = _resolve_axis(
            {"left": y_tick_left, "right": y_tick_right}, marks,
            transforms, (ax_top, ax_bottom), warnings,
        )
        x_fit, x_info, x_error = _resolve_axis(
            {"bottom": x_tick_bottom, "top": x_tick_top}, marks,
            transforms, (ax_left, ax_right), warnings,
        )
        # A categorical dimension is used only to order boxes or bars. Never
        # interpret an ambiguous positive pair as numeric coordinates.
        if chart_type=="box":
            if cfg.get("orientation","vertical")=="vertical":
                x_error=None
            else:
                y_error=None
        elif chart_type=="auto":
            if x_error and x_info.get("ambiguous_scale") and y_fit:
                warnings.append(x_error)
                x_error=None
            if y_error and y_info.get("ambiguous_scale") and x_fit:
                warnings.append(y_error)
                y_error=None
        diagnostics = {"x": x_info, "y": y_info, "warnings": warnings}
        if x_error or y_error:
            return {
                "success": False, "is_vector": True, "axis_diagnostics": diagnostics,
                "reason": " ".join(e for e in (x_error, y_error) if e),
            }
        y_is_numeric = y_fit is not None
        x_is_numeric = x_fit is not None

        if not y_is_numeric and not x_is_numeric:
            return {
                "success": False,
                "is_vector": True,
                "axis_diagnostics": diagnostics,
                "reason": (
                    f"Vector tick fit insufficient on both axes "
                    f"(y_ticks={len(y_tick_left)}, y_fit={y_fit}; x_ticks={len(x_tick_bottom)}, x_fit={x_fit}); "
                    "fall back to visual calibration."
                ),
            }

        if y_is_numeric:
            assert y_fit is not None
            y_slope, y_intercept, y_r2, y_n, y_scale = y_fit
            if y_scale == "log":
                y_data_max = 10.0 ** (y_slope * ax_top + y_intercept)
                y_data_min = 10.0 ** (y_slope * ax_bottom + y_intercept)
            else:
                y_data_max = y_slope * ax_top + y_intercept
                y_data_min = y_slope * ax_bottom + y_intercept
        else:
            y_r2, y_n, y_scale = None, 0, "linear"
            y_data_min, y_data_max = 0.0, 1.0

        if x_is_numeric:
            assert x_fit is not None
            x_slope, x_intercept, x_r2, x_n, x_scale = x_fit
            if x_scale == "log":
                x_data_min = 10.0 ** (x_slope * ax_left + x_intercept)
                x_data_max = 10.0 ** (x_slope * ax_right + x_intercept)
            else:
                x_data_min = x_slope * ax_left + x_intercept
                x_data_max = x_slope * ax_right + x_intercept
        else:
            x_r2, x_n, x_scale = None, 0, "linear"
            x_data_min, x_data_max = 0.0, 1.0

        pts_calib = AxisCalibration(
            x_pixel_min=ax_left,
            x_pixel_max=ax_right,
            y_pixel_top=ax_top,
            y_pixel_bottom=ax_bottom,
            x_data_min=x_data_min,
            x_data_max=x_data_max,
            y_data_min=y_data_min,
            y_data_max=y_data_max,
            x_scale=x_scale,
            y_scale=y_scale,
        )

        if chart_type != "auto":
            return read_features(page,panel,drawings,chart_type,cfg,output_csv,verify_image,
                                 original_image,pts_calib,diagnostics,{"x":x_cat_labels,"y":y_cat_labels})

        if x_is_numeric and y_is_numeric and has_marker_series(drawings, tuple(pts_calib.plot_box())):
            warnings.append("Repeated marker shapes detected. Run pdf-vector --type scatter to read "
                            "their centers separately. Curve vertices may belong to a fit.")

        # 3. Collect vector bars (colored/grayscale/black/white/outlined, vertical or horizontal),
        #    error bars (single, compound T-cap, batched, colored), and curves (straight/Bezier, colored/monochrome)
        plot_w = ax_right - ax_left
        plot_h = ax_bottom - ax_top
        plot_rect = pymupdf.Rect(ax_left - 2.5, ax_top - 2.5, ax_right + 2.5, ax_bottom + 2.5)

        if y_is_numeric and y_scale == "linear":
            _, zy = pts_calib.data_to_pixel(x_data_min, 0.0)
            zero_y_pt = float(np.clip(float(zy), ax_top, ax_bottom))
        else:
            zero_y_pt = ax_bottom

        if x_is_numeric and x_scale == "linear":
            zx, _ = pts_calib.data_to_pixel(0.0, y_data_min)
            zero_x_pt = float(np.clip(float(zx), ax_left, ax_right))
        else:
            zero_x_pt = ax_left

        # Pre-collect opaque dark/colored 1-line segments to recognize white bars framed by separate border strokes
        wall_h_strokes: list[tuple[float, float, float, int]] = []  # (y, x0, x1, d_idx)
        wall_v_strokes: list[tuple[float, float, float, int]] = []  # (x, y0, y1, d_idx)
        for d_idx, d in enumerate(drawings):
            s_rgb = _rgb_tuple_255(d.get("color")) if _is_opaque(d.get("stroke_opacity"), 0.25) else None
            if s_rgb is None or min(s_rgb) >= 240:
                continue
            its = d.get("items", [])
            if len(its) == 1 and its[0][0] == "l":
                p1, p2 = its[0][1], its[0][2]
                if abs(p1.y - p2.y) <= 1.0 and abs(p2.x - p1.x) >= 2.5:
                    wall_h_strokes.append(((p1.y + p2.y) / 2.0, min(p1.x, p2.x), max(p1.x, p2.x), d_idx))
                elif abs(p1.x - p2.x) <= 1.0 and abs(p2.y - p1.y) >= 2.5:
                    wall_v_strokes.append(((p1.x + p2.x) / 2.0, min(p1.y, p2.y), max(p1.y, p2.y), d_idx))

        def _matching_wall_strokes(rr: pymupdf.Rect, orientation: str) -> set[int]:
            """Check if separate dark/colored 1-line strokes frame >= 2 non-baseline walls of ``rr``."""
            hit_indices: set[int] = set()
            edges_hit = 0
            # Top edge
            for wy, wx0, wx1, idx in wall_h_strokes:
                if abs(wy - rr.y0) <= 1.5 and min(wx1, rr.x1) - max(wx0, rr.x0) >= max(2.0, rr.width * 0.75):
                    hit_indices.add(idx)
                    edges_hit += 1
                    break
            # Bottom edge (matters for horizontal bars)
            if orientation == "horizontal":
                for wy, wx0, wx1, idx in wall_h_strokes:
                    if abs(wy - rr.y1) <= 1.5 and min(wx1, rr.x1) - max(wx0, rr.x0) >= max(2.0, rr.width * 0.75):
                        hit_indices.add(idx)
                        edges_hit += 1
                        break
            # Left edge
            for wx, wy0, wy1, idx in wall_v_strokes:
                if abs(wx - rr.x0) <= 1.5 and min(wy1, rr.y1) - max(wy0, rr.y0) >= max(2.0, rr.height * 0.75):
                    hit_indices.add(idx)
                    edges_hit += 1
                    break
            # Right edge
            for wx, wy0, wy1, idx in wall_v_strokes:
                if abs(wx - rr.x1) <= 1.5 and min(wy1, rr.y1) - max(wy0, rr.y0) >= max(2.0, rr.height * 0.75):
                    hit_indices.add(idx)
                    edges_hit += 1
                    break
            return hit_indices if edges_hit >= 2 else set()

        # Pass 1: Collect candidate bar rectangles (merge separate fill & stroke drawings at the same box)
        raw_v_bars: list[dict[str, Any]] = []
        raw_h_bars: list[dict[str, Any]] = []

        def _merge_bar_candidate(
            pool: list[dict[str, Any]],
            rr: pymupdf.Rect,
            fill_rgb: tuple[int, int, int] | None,
            stroke_rgb: tuple[int, int, int] | None,
            d_idx: int,
        ) -> None:
            for existing in pool:
                er: pymupdf.Rect = existing["rect"]
                if (
                    abs(er.x0 - rr.x0) <= 1.5
                    and abs(er.y0 - rr.y0) <= 1.5
                    and abs(er.x1 - rr.x1) <= 1.5
                    and abs(er.y1 - rr.y1) <= 1.5
                ):
                    if existing["fill_rgb"] is None and fill_rgb is not None:
                        existing["fill_rgb"] = fill_rgb
                    if existing["stroke_rgb"] is None and stroke_rgb is not None:
                        existing["stroke_rgb"] = stroke_rgb
                    existing["drawing_indices"].add(d_idx)
                    return
            pool.append(
                {
                    "rect": rr,
                    "fill_rgb": fill_rgb,
                    "stroke_rgb": stroke_rgb,
                    "drawing_indices": {d_idx},
                }
            )

        base_tol = 2.5 if (x_is_numeric and y_is_numeric) else 4.0
        for d_idx, d in enumerate(drawings):
            r = d.get("rect")
            if r is None or not plot_rect.contains(pymupdf.Point((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0)):
                continue
            fill_rgb = _rgb_tuple_255(d.get("fill")) if _is_opaque(d.get("fill_opacity"), 0.20) else None
            stroke_rgb = _rgb_tuple_255(d.get("color")) if _is_opaque(d.get("stroke_opacity"), 0.25) else None
            if fill_rgb is None and stroke_rgb is None:
                continue
            rect_items = _extract_rects_from_drawing(d)
            if not rect_items:
                continue
            for rr in rect_items:
                # Never confuse the plot frame or full-plot background rectangle with a bar
                if rr.width >= plot_w * 0.85 and rr.height >= plot_h * 0.85:
                    continue
                if not plot_rect.contains(pymupdf.Point((rr.x0 + rr.x1) / 2.0, (rr.y0 + rr.y1) / 2.0)):
                    continue
                # Ignore tiny square scatter markers sitting close to an axis on 2D numeric plots
                is_tiny_marker = (
                    x_is_numeric
                    and y_is_numeric
                    and rr.width <= 8.0
                    and rr.height <= 8.0
                    and 0.65 <= (rr.width / max(rr.height, 0.1)) <= 1.5
                )
                if y_is_numeric:
                    if 3.0 <= rr.width < plot_w * 0.45 and 2.0 <= rr.height <= plot_h * 1.02:
                        v_dist = min(abs(rr.y1 - ax_bottom), abs(rr.y1 - zero_y_pt), abs(rr.y0 - zero_y_pt))
                        if v_dist <= (1.0 if is_tiny_marker else base_tol):
                            _merge_bar_candidate(raw_v_bars, rr, fill_rgb, stroke_rgb, d_idx)
                if x_is_numeric:
                    if 3.0 <= rr.height < plot_h * 0.45 and 2.0 <= rr.width <= plot_w * 1.02:
                        h_dist = min(abs(rr.x0 - ax_left), abs(rr.x0 - zero_x_pt), abs(rr.x1 - zero_x_pt))
                        if h_dist <= (1.0 if is_tiny_marker else base_tol):
                            _merge_bar_candidate(raw_h_bars, rr, fill_rgb, stroke_rgb, d_idx)

        def _finalize_bars(pool: list[dict[str, Any]], orientation: str) -> tuple[list[dict[str, Any]], set[int]]:
            out: list[dict[str, Any]] = []
            used_d: set[int] = set()
            for cand in pool:
                rr: pymupdf.Rect = cand["rect"]
                fill_rgb = cand["fill_rgb"]
                stroke_rgb = cand["stroke_rgb"]
                has_visible_stroke = stroke_rgb is not None and min(stroke_rgb) < 240
                is_white_fill = fill_rgb is not None and min(fill_rgb) >= 245
                wall_hits: set[int] = set()
                if is_white_fill and not has_visible_stroke:
                    # Recognize white bars outlined by separate 1-line border strokes (Origin/SigmaPlot)
                    wall_hits = _matching_wall_strokes(rr, orientation)
                    if not wall_hits:
                        continue
                if fill_rgb is None and not has_visible_stroke:
                    continue
                if fill_rgb is not None:
                    rep_rgb = fill_rgb
                elif stroke_rgb is not None and (max(stroke_rgb) - min(stroke_rgb)) >= 25:
                    rep_rgb = stroke_rgb
                else:
                    # Hollow black/gray-outlined bar -> represent as white so it stays distinct from solid black/gray
                    rep_rgb = (255, 255, 255)

                used_d.update(cand["drawing_indices"])
                used_d.update(wall_hits)
                if orientation == "vertical":
                    cx = (rr.x0 + rr.x1) / 2.0
                    tip_y = rr.y0 if abs(rr.y0 - zero_y_pt) >= abs(rr.y1 - zero_y_pt) else rr.y1
                    xv, yv = pts_calib.pixel_to_data(cx, tip_y)
                    out.append(
                        {
                            "orientation": "vertical",
                            "color_rgb": list(rep_rgb),
                            "color_hex": f"#{rep_rgb[0]:02x}{rep_rgb[1]:02x}{rep_rgb[2]:02x}",
                            "x_pt": cx,
                            "tip_y_pt": tip_y,
                            "rect_pts": [rr.x0, rr.y0, rr.x1, rr.y1],
                            "x": float(xv),
                            "value": float(yv),
                        }
                    )
                else:
                    cy = (rr.y0 + rr.y1) / 2.0
                    tip_x = rr.x1 if abs(rr.x1 - zero_x_pt) >= abs(rr.x0 - zero_x_pt) else rr.x0
                    xv, yv = pts_calib.pixel_to_data(tip_x, cy)
                    out.append(
                        {
                            "orientation": "horizontal",
                            "color_rgb": list(rep_rgb),
                            "color_hex": f"#{rep_rgb[0]:02x}{rep_rgb[1]:02x}{rep_rgb[2]:02x}",
                            "y_pt": cy,
                            "tip_x_pt": tip_x,
                            "rect_pts": [rr.x0, rr.y0, rr.x1, rr.y1],
                            "y": float(yv),
                            "value": float(xv),
                        }
                    )
            return out, used_d

        v_bars_cand, v_bar_d = _finalize_bars(raw_v_bars, "vertical")
        h_bars_cand, h_bar_d = _finalize_bars(raw_h_bars, "horizontal")

        bar_orientation: str | None = None
        vec_bars: list[dict[str, Any]] = []
        bar_drawing_indices: set[int] = set()
        if y_is_numeric and not x_is_numeric:
            vec_bars, bar_drawing_indices = v_bars_cand, v_bar_d
            bar_orientation = "vertical" if vec_bars else None
        elif x_is_numeric and not y_is_numeric:
            vec_bars, bar_drawing_indices = h_bars_cand, h_bar_d
            bar_orientation = "horizontal" if vec_bars else None
        else:
            if v_bars_cand and (len(v_bars_cand) >= len(h_bars_cand)):
                vec_bars, bar_drawing_indices = v_bars_cand, v_bar_d
                bar_orientation = "vertical"
            elif h_bars_cand:
                vec_bars, bar_drawing_indices = h_bars_cand, h_bar_d
                bar_orientation = "horizontal"

        bar_rects = [pymupdf.Rect(*b["rect_pts"]) for b in vec_bars]

        # Pass 2: Collect error-bar stems (single-segment, compound T-cap, batched, colored, and filled thin capsules;
        #         vertical & horizontal; supports short sub-3pt stems >= 0.8 pt)
        vec_v_err_raw: list[tuple[float, float, float]] = []  # (x, y_top, y_bot)
        vec_h_err_raw: list[tuple[float, float, float]] = []  # (y, x_left, x_right)
        err_drawing_indices: set[int] = set()

        def _on_bar_v_wall(ex: float, ey0: float, ey1: float) -> bool:
            for br in bar_rects:
                if (abs(ex - br.x0) <= 1.0 or abs(ex - br.x1) <= 1.0) and ey0 >= br.y0 - 1.5 and ey1 <= br.y1 + 1.5:
                    return True
            return False

        def _on_bar_h_wall(ey: float, ex0: float, ex1: float) -> bool:
            for br in bar_rects:
                if (abs(ey - br.y0) <= 1.0 or abs(ey - br.y1) <= 1.0) and ex0 >= br.x0 - 1.5 and ex1 <= br.x1 + 1.5:
                    return True
            return False

        for d_idx, d in enumerate(drawings):
            if not vec_bars or d_idx in bar_drawing_indices:
                continue
            r = d.get("rect")
            if r is None or not plot_rect.contains(pymupdf.Point((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0)):
                continue
            stroke_rgb = _rgb_tuple_255(d.get("color")) if _is_opaque(d.get("stroke_opacity"), 0.25) else None
            fill_rgb = _rgb_tuple_255(d.get("fill")) if _is_opaque(d.get("fill_opacity"), 0.25) else None
            want_v = bar_orientation != "horizontal"
            want_h = bar_orientation == "horizontal"

            # 2A. Filled thin capsule/polygon error-bar stems (Origin / Illustrator / CorelDraw)
            if stroke_rgb is None and fill_rgb is not None and min(fill_rgb) <= 240:
                if want_v and r.width <= 2.5 and 0.8 <= r.height <= plot_h * 0.70:
                    ex = (r.x0 + r.x1) / 2.0
                    if ax_left + 1.5 < ex < ax_right - 1.5 and not _on_bar_v_wall(ex, r.y0, r.y1):
                        vec_v_err_raw.append((ex, float(r.y0), float(r.y1)))
                        err_drawing_indices.add(d_idx)
                        continue
                if want_h and r.height <= 2.5 and 0.8 <= r.width <= plot_w * 0.70:
                    ey = (r.y0 + r.y1) / 2.0
                    if ax_top + 1.5 < ey < ax_bottom - 1.5 and not _on_bar_h_wall(ey, r.x0, r.x1):
                        vec_h_err_raw.append((ey, float(r.x0), float(r.x1)))
                        err_drawing_indices.add(d_idx)
                        continue
                continue

            if stroke_rgb is None or min(stroke_rgb) > 240:
                continue
            items = d.get("items", [])
            if not items or not all(it[0] == "l" for it in items):
                continue
            # Ignore rectangles (e.g., legend boxes)
            if _extract_rects_from_drawing(d):
                continue
            # Error-bar drawings contain exclusively horizontal/vertical segments
            if not all(abs(it[1].x - it[2].x) <= 1.0 or abs(it[1].y - it[2].y) <= 1.0 for it in items):
                continue
            # Skip filled 2D patches (but allow matplotlib single-line caps/stems emitted as type='fs')
            if fill_rgb is not None and len(items) > 1 and r.width >= 3.0 and r.height >= 3.0:
                continue

            added_any = False
            for _, p1, p2 in items:
                if want_v and abs(p1.x - p2.x) <= 1.0:
                    seg_len = abs(p2.y - p1.y)
                    ex = (p1.x + p2.x) / 2.0
                    ey0, ey1 = min(p1.y, p2.y), max(p1.y, p2.y)
                    if (
                        0.8 <= seg_len <= plot_h * 0.70
                        and ax_left + 1.5 < ex < ax_right - 1.5
                        and not _on_bar_v_wall(ex, ey0, ey1)
                    ):
                        vec_v_err_raw.append((ex, ey0, ey1))
                        added_any = True
                elif want_h and abs(p1.y - p2.y) <= 1.0:
                    seg_len = abs(p2.x - p1.x)
                    ey = (p1.y + p2.y) / 2.0
                    ex0, ex1 = min(p1.x, p2.x), max(p1.x, p2.x)
                    if (
                        0.8 <= seg_len <= plot_w * 0.70
                        and ax_top + 1.5 < ey < ax_bottom - 1.5
                        and not _on_bar_h_wall(ey, ex0, ex1)
                    ):
                        vec_h_err_raw.append((ey, ex0, ex1))
                        added_any = True
            if added_any:
                err_drawing_indices.add(d_idx)

        vec_v_err_lines = _merge_collinear_segments(vec_v_err_raw)
        vec_h_err_lines = _merge_collinear_segments(vec_h_err_raw)

        # Pass 3: Collect curves (straight 'l' & cubic Bezier 'c'; colored & monochrome/black;
        #         stitch consecutive single-segment drawings; reject transparent/pastel watermarks)
        raw_curve_chains: list[dict[str, Any]] = []
        stitch_pool: list[dict[str, Any]] = []

        def _is_faint_pastel(rgb: tuple[int, int, int]) -> bool:
            return min(rgb) > 205 or (sum(rgb) / 3.0 > 225.0 and (max(rgb) - min(rgb)) < 45)

        def _is_inside_any_bar(pts_list: Sequence[tuple[float, float]]) -> bool:
            if not bar_rects or not pts_list:
                return False
            for br in bar_rects:
                pad_r = pymupdf.Rect(br.x0 - 1.5, br.y0 - 1.5, br.x1 + 1.5, br.y1 + 1.5)
                if all(pad_r.contains(pymupdf.Point(px, py)) for px, py in pts_list):
                    return True
            return False

        def _is_valid_curve_chain(pts_list: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
            in_pts = [
                (px, py)
                for px, py in pts_list
                if ax_left - 2.0 <= px <= ax_right + 2.0 and ax_top - 2.0 <= py <= ax_bottom + 2.0
            ]
            if len(in_pts) < 2:
                return None
            xs_p = [p[0] for p in in_pts]
            ys_p = [p[1] for p in in_pts]
            dx = max(xs_p) - min(xs_p)
            dy = max(ys_p) - min(ys_p)
            if not (dx >= plot_w * 0.12 or (dy >= plot_h * 0.20 and dx >= plot_w * 0.02)):
                return None
            # Reject single straight horizontal/vertical lines (gridlines, axes, error stems, legend samples)
            if len(in_pts) == 2:
                if dx < plot_w * 0.15 or dy < plot_h * 0.05:
                    return None
                if _is_inside_any_bar(in_pts):
                    return None
                mid_x = (in_pts[0][0] + in_pts[1][0]) / 2.0
                mid_y = (in_pts[0][1] + in_pts[1][1]) / 2.0
                if not (ax_left + 2.5 < mid_x < ax_right - 2.5 and ax_top + 2.5 < mid_y < ax_bottom - 2.5):
                    return None
                return in_pts
            # Reject closed tiny scatter markers
            if math.hypot(in_pts[0][0] - in_pts[-1][0], in_pts[0][1] - in_pts[-1][1]) <= 1.2 and dx <= 14.0 and dy <= 14.0:
                return None
            # Reject axis-aligned rectangular frames / L-shapes / legend boxes
            all_axis_aligned = all(
                abs(in_pts[k][0] - in_pts[k + 1][0]) <= 1.0 or abs(in_pts[k][1] - in_pts[k + 1][1]) <= 1.0
                for k in range(len(in_pts) - 1)
            )
            if all_axis_aligned:
                ux = _cluster_coords(xs_p, tol=1.5)
                uy = _cluster_coords(ys_p, tol=1.5)
                if len(ux) <= 2 and len(uy) <= 2:
                    return None
            # Distinguish monochrome/black data curves from frame borders via strictly interior points
            interior = [
                p
                for p in in_pts
                if ax_left + 2.5 < p[0] < ax_right - 2.5 and ax_top + 2.5 < p[1] < ax_bottom - 2.5
            ]
            if len(interior) < 2 or (len(interior) / len(in_pts)) < 0.30:
                return None
            if _is_inside_any_bar(in_pts):
                return None
            return in_pts

        for d_idx, d in enumerate(drawings):
            if d_idx in bar_drawing_indices or d_idx in err_drawing_indices:
                continue
            if not _is_opaque(d.get("stroke_opacity"), 0.25):
                continue
            r = d.get("rect")
            if r is None or not plot_rect.contains(pymupdf.Point((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0)):
                continue
            stroke_rgb = _rgb_tuple_255(d.get("color"))
            fill_rgb = _rgb_tuple_255(d.get("fill"))
            # Require visible, non-pastel stroke and no 2D fill (avoids filled bars, hatch patterns, watermarks)
            if stroke_rgb is None or _is_faint_pastel(stroke_rgb) or fill_rgb is not None:
                continue
            if _extract_rects_from_drawing(d):
                continue
            items = d.get("items", [])
            subpaths = _extract_subpaths(items)
            if not subpaths:
                continue

            dashes_str = str(d.get("dashes") or "").strip()
            is_dashed = bool(dashes_str and dashes_str not in ("[] 0", "[]0"))
            s_hex = f"#{stroke_rgb[0]:02x}{stroke_rgb[1]:02x}{stroke_rgb[2]:02x}"

            accepted_any = False
            # Always stitch single 2-point segments across drawings BEFORE validation so multi-segment
            # curves emitted as separate 1-line drawings (Origin/SigmaPlot) stay whole instead of fragmenting.
            if len(subpaths) == 1 and len(subpaths[0]) == 2:
                sp = subpaths[0]
                p_start, p_end = sp[0], sp[-1]
                seg_len = math.hypot(p_end[0] - p_start[0], p_end[1] - p_start[1])
                # Skip purely vertical error-bar stems and short horizontal error caps (< 8 pt)
                is_vert_stem = abs(p_end[0] - p_start[0]) <= 0.8
                is_tiny_h_cap = abs(p_end[1] - p_start[1]) <= 0.8 and abs(p_end[0] - p_start[0]) <= 8.0
                if not is_vert_stem and not is_tiny_h_cap and seg_len >= 1.5 and not _is_inside_any_bar(sp):
                    stitch_pool.append(
                        {
                            "hex": s_hex,
                            "rgb": list(stroke_rgb),
                            "is_dashed": is_dashed,
                            "points": list(sp),
                        }
                    )
                continue

            for sp in subpaths:
                valid_pts = _is_valid_curve_chain(sp)
                if valid_pts is not None:
                    raw_curve_chains.append(
                        {
                            "hex": s_hex,
                            "rgb": list(stroke_rgb),
                            "is_dashed": is_dashed,
                            "points": valid_pts,
                        }
                    )
                    accepted_any = True

            # Queue short multi-vertex open subpaths for cross-drawing stitching
            if not accepted_any and len(subpaths) == 1:
                sp = subpaths[0]
                if len(sp) >= 3:
                    p_start, p_end = sp[0], sp[-1]
                    seg_len = math.hypot(p_end[0] - p_start[0], p_end[1] - p_start[1])
                    is_tiny_loop = (
                        seg_len <= 1.2
                        and (max(p[0] for p in sp) - min(p[0] for p in sp)) <= 14.0
                        and (max(p[1] for p in sp) - min(p[1] for p in sp)) <= 14.0
                    )
                    if not is_tiny_loop and not _is_inside_any_bar(sp):
                        stitch_pool.append(
                            {
                                "hex": s_hex,
                                "rgb": list(stroke_rgb),
                                "is_dashed": is_dashed,
                                "points": list(sp),
                            }
                        )

            # Handle stroked dashed curves emitted as separate short open segments in one drawing
            if not accepted_any and len(subpaths) >= 4:
                open_dashes = [
                    sp
                    for sp in subpaths
                    if not (
                        len(sp) >= 3
                        and math.hypot(sp[0][0] - sp[-1][0], sp[0][1] - sp[-1][1]) <= 1.2
                        and (max(p[0] for p in sp) - min(p[0] for p in sp)) <= 14.0
                        and (max(p[1] for p in sp) - min(p[1] for p in sp)) <= 14.0
                    )
                ]
                if len(open_dashes) >= 4:
                    gaps = [
                        math.hypot(open_dashes[k + 1][0][0] - open_dashes[k][-1][0], open_dashes[k + 1][0][1] - open_dashes[k][-1][1])
                        for k in range(len(open_dashes) - 1)
                    ]
                    if gaps and float(np.median(gaps)) <= max(14.0, plot_w * 0.06):
                        combined = [pt for sp in open_dashes for pt in sp]
                        valid_pts = _is_valid_curve_chain(combined)
                        if valid_pts is not None:
                            raw_curve_chains.append(
                                {
                                    "hex": s_hex,
                                    "rgb": list(stroke_rgb),
                                    "is_dashed": True,
                                    "points": valid_pts,
                                }
                            )

        # Iteratively stitch open curve chains sharing an endpoint (order-independent)
        merged_chains = list(stitch_pool)
        changed = True
        while changed:
            changed = False
            for i in range(len(merged_chains)):
                if merged_chains[i] is None:
                    continue
                ci = merged_chains[i]
                pi = ci["points"]
                for j in range(i + 1, len(merged_chains)):
                    cj = merged_chains[j]
                    if cj is None or cj["hex"] != ci["hex"] or cj["is_dashed"] != ci["is_dashed"]:
                        continue
                    pj = cj["points"]
                    if math.hypot(pi[-1][0] - pj[0][0], pi[-1][1] - pj[0][1]) <= 1.5:
                        pi.extend(pj[1:])
                    elif math.hypot(pi[-1][0] - pj[-1][0], pi[-1][1] - pj[-1][1]) <= 1.5:
                        pi.extend(list(reversed(pj))[1:])
                    elif math.hypot(pi[0][0] - pj[-1][0], pi[0][1] - pj[-1][1]) <= 1.5:
                        ci["points"] = list(pj[:-1]) + pi
                        pi = ci["points"]
                    elif math.hypot(pi[0][0] - pj[0][0], pi[0][1] - pj[0][1]) <= 1.5:
                        ci["points"] = list(reversed(pj))[:-1] + pi
                        pi = ci["points"]
                    else:
                        continue
                    merged_chains[j] = None  # type: ignore[call-overload]
                    changed = True
                    break
            merged_chains = [c for c in merged_chains if c is not None]

        # Validate stitched cross-drawing curve chains (also handles standalone diagonal regression lines)
        for chain in merged_chains:
            valid_pts = _is_valid_curve_chain(chain["points"])
            if valid_pts is not None:
                # Order monotonic curves cleanly from left to right
                if len(valid_pts) >= 2 and valid_pts[0][0] > valid_pts[-1][0]:
                    xs_seq = [p[0] for p in valid_pts]
                    if all(xs_seq[k] >= xs_seq[k + 1] - 0.5 for k in range(len(xs_seq) - 1)):
                        valid_pts = list(reversed(valid_pts))
                raw_curve_chains.append(
                    {
                        "hex": chain["hex"],
                        "rgb": chain["rgb"],
                        "is_dashed": chain["is_dashed"],
                        "points": valid_pts,
                    }
                )

        # The [0, 1] span on a categorical bar axis is only for drawing the
        # overlay. Never export a curve with those placeholder coordinates.
        if raw_curve_chains and not (x_is_numeric and y_is_numeric):
            message = "Curves require both numeric axes. Calibrate the missing axis before extracting."
            if not vec_bars:
                return {
                    "success": False, "is_vector": True, "axis_diagnostics": diagnostics,
                    "reason": message,
                }
            warnings.append("Curve candidates omitted. " + message)
            raw_curve_chains = []

        # Assign series names to curves: keep bare `#rrggbb` when only one chain has that style,
        # distinguish solid vs dashed, and number distinct chains (`#000000_1`, `#000000_2`, ...)
        # when multiple monochrome/same-color curves coexist in one panel.
        color_dash_modes: dict[str, set[bool]] = {}
        style_counts: dict[tuple[str, bool], int] = {}
        for ch in raw_curve_chains:
            color_dash_modes.setdefault(ch["hex"], set()).add(bool(ch["is_dashed"]))
            key = (ch["hex"], bool(ch["is_dashed"]))
            style_counts[key] = style_counts.get(key, 0) + 1

        style_seen: dict[tuple[str, bool], int] = {}
        vec_curves: list[dict[str, Any]] = []
        for ch in raw_curve_chains:
            key = (ch["hex"], bool(ch["is_dashed"]))
            base_name = ch["hex"]
            if len(color_dash_modes[ch["hex"]]) > 1 and ch["is_dashed"]:
                base_name = f"{ch['hex']}_dashed"
            if style_counts[key] > 1:
                style_seen[key] = style_seen.get(key, 0) + 1
                s_name = f"{base_name}_{style_seen[key]}"
            else:
                s_name = base_name
            for px, py in ch["points"]:
                xv, yv = pts_calib.pixel_to_data(px, py)
                vec_curves.append(
                    {
                        "series": s_name,
                        "color_rgb": ch["rgb"],
                        "x": float(xv),
                        "y": float(yv),
                    }
                )

        # Match error bars & category labels to vector bars
        if vec_bars:
            if bar_orientation == "horizontal":
                vec_bars.sort(key=lambda b: b["y_pt"])
            else:
                vec_bars.sort(key=lambda b: b["x_pt"])
            color_order: list[str] = []
            for idx, b in enumerate(vec_bars):
                if b["color_hex"] not in color_order:
                    color_order.append(b["color_hex"])
                b["series"] = f"series_{color_order.index(b['color_hex']) + 1}_{b['color_hex']}"
                rr_x0, rr_y0, rr_x1, rr_y1 = b["rect_pts"]

                horizontal = bar_orientation == "horizontal"
                center = b["y_pt"] if horizontal else b["x_pt"]
                tip = b["tip_x_pt"] if horizontal else b["tip_y_pt"]
                thickness = rr_y1 - rr_y0 if horizontal else rr_x1 - rr_x0
                tolerance = min(5.0, max(2.0, thickness * 0.30))
                lines = vec_h_err_lines if horizontal else vec_v_err_lines
                # A stem can extend into the bar, away from it or both.
                # Never turn its anchor at the tip into a zero-length error.
                matched = [
                    (start, end) for position, start, end in lines
                    if abs(position - center) <= tolerance and start <= tip + 0.3 and end >= tip - 0.3
                ]
                if matched:
                    first = min(start for start, _ in matched)
                    last = max(end for _, end in matched)
                    endpoints = (first if first < tip - 0.3 else None, last if last > tip + 0.3 else None)
                    # Here the calibration's pixel coordinates are PDF points.
                    _record_error_endpoints(b, pts_calib, center, endpoints, horizontal=horizontal)
                labels = y_cat_labels if horizontal else x_cat_labels
                b["category"] = min(labels, key=lambda c: abs(c[0] - center))[1] if labels else f"bar_{idx + 1}"

        if not vec_bars and not vec_curves:
            return {
                "success": False,
                "is_vector": True,
                "reason": "Calibrated axes but found no vector bars or curves. Try pdf-vector --type scatter "
                          "for point markers, or calibrate the image.",
                "warnings":warnings,
                "calibration":panel.convert_axis(pts_calib,to_pixels=True).to_dict(),
                "image_size":panel.size,
                "axis_diagnostics": diagnostics,
                "y_fit_r2": round(y_r2, 6) if y_r2 is not None else None,
                "x_fit_r2": round(x_r2, 6) if x_r2 is not None else None,
                "x_scale": x_scale,
                "y_scale": y_scale,
            }

        # Optional visual verification overlay rendered on the exact cropped PDF region
        verify_path_str: str | None = None
        px_calib = panel.convert_axis(pts_calib, to_pixels=True)
        if verify_image or original_image:
            img_rgb = panel.image(page, original_image)
        if verify_image:
            scale = panel.scale
            region = pymupdf.Rect(*panel.to_page(0,0),panel.clip.x1,panel.clip.y1)
            bars_for_overlay: list[dict[str, Any]] = []
            for b in vec_bars:
                box_px = [
                    (b["rect_pts"][0] - region.x0) * scale,
                    (b["rect_pts"][1] - region.y0) * scale,
                    (b["rect_pts"][2] - region.x0) * scale,
                    (b["rect_pts"][3] - region.y0) * scale,
                ]
                if b.get("orientation") == "horizontal":
                    entry: dict[str, Any] = {
                        "bar_box": box_px,
                        "tip_pixel": (b["tip_x_pt"] - region.x0) * scale,
                        "y": b["y"],
                        "value": b["value"],
                    }
                else:
                    entry = {
                        "bar_box": box_px,
                        "tip_pixel": (b["tip_y_pt"] - region.y0) * scale,
                        "x": b["x"],
                        "value": b["value"],
                    }
                for side in ("left", "right", "top", "bottom"):
                    key = f"err_{side}_pixel"
                    if key in b:
                        origin = region.x0 if side in ("left", "right") else region.y0
                        entry[key] = (b[key] - origin) * scale
                bars_for_overlay.append(entry)

            vpath = render_verification_overlay(
                img_rgb,
                px_calib,
                verify_image,
                curves=vec_curves or None,
                bars=bars_for_overlay or None,
                numeric_axes={"x":x_is_numeric,"y":y_is_numeric},
            )
            verify_path_str = str(vpath.resolve())

        # Export CSV when requested (keep single-type bar/curve schemas 100% backward compatible;
        # export BOTH cleanly with `element_type` when bars and curves coexist)
        out_csv_str: str | None = None
        if output_csv is not None:
            if vec_bars and not vec_curves:
                export_rows = [
                    {
                        k: b[k]
                        for k in ("category", "series", "value", "err_low", "err_high", "err_minus", "err_plus")
                        if k in b
                    }
                    for b in vec_bars
                ]
                out_csv_str = str(write_records_csv(export_rows, output_csv).resolve())
            elif vec_curves and not vec_bars:
                export_rows = [{"series": r["series"], "x": r["x"], "y": r["y"]} for r in vec_curves]
                out_csv_str = str(write_records_csv(export_rows, output_csv).resolve())
            else:
                has_err = any("err_low" in b or "err_high" in b for b in vec_bars)
                fieldnames = ["element_type", "series", "category", "x", "y", "value"]
                if has_err:
                    fieldnames.extend(["err_low", "err_high", "err_minus", "err_plus"])
                export_rows = []
                for b in vec_bars:
                    is_h = b.get("orientation") == "horizontal"
                    row: dict[str, Any] = {
                        "element_type": "bar",
                        "series": b["series"],
                        "category": b.get("category", ""),
                        "x": b["value"] if is_h else b.get("x", ""),
                        "y": b.get("y", "") if is_h else b["value"],
                        "value": b["value"],
                    }
                    if has_err:
                        for ek in ("err_low", "err_high", "err_minus", "err_plus"):
                            row[ek] = b.get(ek, "")
                    export_rows.append(row)
                for r in vec_curves:
                    row = {
                        "element_type": "curve",
                        "series": r["series"],
                        "category": "",
                        "x": r["x"],
                        "y": r["y"],
                        "value": r["y"],
                    }
                    if has_err:
                        for ek in ("err_low", "err_high", "err_minus", "err_plus"):
                            row[ek] = ""
                    export_rows.append(row)
                out_csv_str = str(write_records_csv(export_rows, output_csv, fieldnames=fieldnames).resolve())

        n_records = len(vec_bars) + len(vec_curves)
        if expected is not None and expected != n_records:
            warnings.append(f"Expected {expected} rows, recovered {n_records}.")
        return {
            "success": expected in (None, n_records),
            "is_vector": True,
            "record_count": n_records,
            "chart_type": chart_type,
            "metadata": cfg.get("metadata", {}),
            "calibration": px_calib.to_dict(),
            "calibration_source": "embedded",
            "image_size": panel.size,
            "rect_pts": list(panel.clip),
            "dpi": dpi,
            "numeric_axes": {"x":x_is_numeric, "y":y_is_numeric},
            "warnings": warnings,
            "review_required": True,
            "pdf_path": str(src.resolve()),
            "page": int(page_number),
            "axis_diagnostics": diagnostics,
            "y_fit_r2": round(y_r2, 6) if y_r2 is not None else None,
            "y_ticks_used": y_n,
            "x_fit_r2": round(x_r2, 6) if x_r2 is not None else None,
            "x_ticks_used": x_n,
            "x_scale": x_scale,
            "y_scale": y_scale,
            "bar_orientation": bar_orientation,
            "calibration_pts": pts_calib.to_dict(),
            "bar_count": len(vec_bars),
            "curve_point_count": len(vec_curves),
            "bars": [
                {
                    **{
                        "center_pixel": b["y_pt"]*panel.scale-panel.pixels.y0 if b["orientation"]=="horizontal"
                                    else b["x_pt"]*panel.scale-panel.pixels.x0,
                        "tip_pixel": b["tip_x_pt"]*panel.scale-panel.pixels.x0 if b["orientation"]=="horizontal"
                                    else b["tip_y_pt"]*panel.scale-panel.pixels.y0,
                        "orientation":b["orientation"],
                    },
                    **{k: b[k]
                    for k in ("category", "series", "color_rgb", "value", "err_low", "err_high", "err_minus", "err_plus")
                    if k in b}
                }
                for b in vec_bars
            ],
            "curves": vec_curves,
            "output_csv": out_csv_str,
            "verify_image": verify_path_str,
        }
    finally:
        doc.close()
