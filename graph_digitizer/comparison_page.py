"""Standalone, bilingual comparison report. No scripts, remote assets or external data links."""

from html import escape
from pathlib import Path

_STATES = {
    "within": ("容差内", "In tolerance"),
    "outside": ("超出容差", "Outside tolerance"),
    "unresolved": ("读数待核", "Unresolved"),
    "confirmed_missing": ("确认缺失", "Confirmed missing"),
    "no_reading": ("缺读数", "Reading missing"),
    "no_reference": ("缺参考值", "Reference missing"),
    "both_blank": ("两边均空", "Both blank"),
    "invalid_number": ("无法解析数字", "Invalid number"),
    "reading_only": ("仅在读数表", "Reading only"),
    "reference_only": ("仅在参考表", "Reference only"),
}

_STYLE = """
:root{font:15px/1.55 "Segoe UI","Microsoft YaHei",sans-serif;color:#172e2a;background:#f4f7f6}
*{box-sizing:border-box}body{margin:0;padding:28px 4vw 34px}main{max-width:1160px;margin:auto}
h1,h2,h3,p{margin:0}h1{font-size:26px;line-height:1.35;margin:6px 0}h2{font-size:18px;overflow-wrap:anywhere}
.name{letter-spacing:.11em;font-size:12px;font-weight:700;color:#116449}
.intro,small,.sub{color:#526965;font-size:13px;overflow-wrap:anywhere}
section{margin:18px 0;background:white;border:1px solid #dbe4e1;border-radius:14px;overflow:hidden}
header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;padding:18px 22px}
header>div{min-width:0}.tag,summary,.sub,td,th{font-size:13px}strong{font-variant-numeric:tabular-nums}
.tag{padding:4px 9px;background:#e6f5ec;color:#126744;font-weight:600;border-radius:6px}
.warn{background:#fff2df;color:#914116}p.warn{padding:10px;margin:10px 0;border-radius:8px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));background:#f6f9f8;gap:10px;padding:14px 22px}
.stats strong{display:block;color:#183c34;font-size:20px;line-height:1.4}.stats .hot{color:#ab4819}
.sub{padding:12px 22px}summary{padding:12px 22px;cursor:pointer;font-weight:600}
details{border-top:1px solid #e3eae7}.scroll{overflow:auto;max-height:440px}
table{border-collapse:separate;border-spacing:0;width:100%;text-align:right;font-variant-numeric:tabular-nums}
td,th{padding:9px 17px;white-space:nowrap;border-top:1px solid #ecf1ee}th{position:sticky;top:0;color:#486058;background:#f4f8f6}
td:first-child,th:first-child,td:last-child,th:last-child{text-align:left}td:first-child{white-space:pre-wrap;word-break:normal;overflow-wrap:anywhere;min-width:125px}
code{overflow-wrap:anywhere;font-size:12px}footer{font-size:12px;color:#526965}label{float:right;margin-left:10px;font-size:13px;cursor:pointer;border:1px solid #afc6be;border-radius:7px;padding:6px 12px}
#en{position:absolute;left:-999px}#en:focus-visible+label{outline:2px solid #116449}
#en:not(:checked)~main [lang=en],#en:checked~main [lang=zh],#en:checked+label [lang=en],#en:not(:checked)+label [lang=zh]{display:none}
@media(max-width:560px){body{padding:18px 12px}h1{font-size:21px}header,.stats,.sub,summary{padding:12px}.name{letter-spacing:0}.stats strong{font-size:17px}td,th{padding:8px 10px}}
@media print{label{display:none}.scroll{max-height:none;overflow:visible}body{background:white;padding:0}}
"""


def _dual(zh, en):
    return f'<span lang="zh">{escape(zh)}</span><span lang="en">{escape(en)}</span>'


def _fmt(value):
    return (
        "—"
        if value is None or value == ""
        else escape(f"{value:.7g}" if type(value) == float else str(value))
    )


def _cell_value(row, key):
    raw = row[key]
    if key in {"reading", "reference"} and row["difference"] is not None:
        number = float(raw.replace("−", "-"))
        return f'<td title="{escape(raw)}">{_fmt(number)}</td>'
    return "<td>" + _fmt(raw) + "</td>"


def _value_name(key):
    names = {
        "value": ("数值", "Value"),
        "printed_value": ("格内数值", "Printed value"),
        "color_value": ("色标估读", "Color reading"),
        "estimate": ("点估计", "Estimate"),
        "err_plus": ("正向误差棒长度", "Upper error length"),
        "err_minus": ("负向误差棒长度", "Lower error length"),
        "low": ("下限", "Lower limit"),
        "high": ("上限", "Upper limit"),
        "median": ("中位数", "Median"),
    }
    return _dual(*names[key]) if key in names else escape(key)


def _rows_block(rows, keys, open_details, title):
    if not rows:
        return ""
    fields = ["reading", "reference", "difference", "allowed"]
    header = "".join(
        f"<th>{name}</th>"
        for name in [
            escape(" · ".join(keys)),
            _dual("读数", "Reading"),
            _dual("参考值", "Reference"),
            _dual("差值", "Difference"),
            _dual("允许绝对差", "Tolerance"),
            _dual("读数行 / 参考行", "Lines"),
            _dual("状态", "Status"),
        ]
    )
    body = []
    for r in rows[:100]:
        names = " · ".join(escape(r["key." + k]) for k in keys)
        numbers = "".join(_cell_value(r, k) for k in fields)
        lines = f"{_fmt(r['reading_line'])} / {_fmt(r['reference_line'])}"
        style = ' class="warn"' if open_details else ""
        body.append(
            f"<tr><td>{names}</td>{numbers}<td>{lines}</td><td{style}>{_dual(*_STATES[r['status']])}</td></tr>"
        )
    attr = " open" if open_details else ""
    note = _dual("每组最多预览前 100 行", "First 100 rows per section") if len(rows) > 100 else ""
    return (
        f"<details{attr}><summary>{title} · {len(rows)}　{note}</summary>"
        f'<div class="scroll"><table><thead><tr>{header}</tr></thead><tbody>{"".join(body)}</tbody></table></div></details>'
    )


def _card(result, metric, rows):
    name = metric["read"]
    info = result["metrics"][name]
    passed = info["success"]
    keys = result["config"]["keys"]
    issues = [r for r in rows if r["status"] not in ("within", "confirmed_missing")]
    others = [r for r in rows if r["status"] in ("within", "confirmed_missing")]
    state = _dual("在指定容差内", "Within tolerance") if passed else _dual("需核对", "Review needed")
    stats = [
        (_dual("可比读数", "Compared"), info["compared"]),
        (_dual("超出容差", "Outside"), info["counts"].get("outside", 0)),
        (_dual("无法对比", "Unresolved"), info["unresolved"]),
        (_dual("确认缺失", "Missing"), info["counts"].get("confirmed_missing", 0)),
        (_dual("平均绝对差", "Mean absolute error"), info["mean_absolute_difference"]),
        (_dual("最大绝对差", "Maximum absolute error"), info["max_absolute_difference"]),
    ]
    boxes = []
    for i, (label, val) in enumerate(stats):
        style = ' class="hot"' if i in (1, 2) and val else ""
        boxes.append(f"<small>{label}<strong{style}>{_fmt(val)}</strong></small>")
    badge = "tag" if passed else "tag warn"
    tolerance = (
        f"{_fmt(metric['abs_tol'])} + {_fmt(metric.get('rel_tol', 0))} × |{escape(metric['reference'])}|"
    )
    return (
        f'<section><header><div><h2 title="{escape(name)}">{_value_name(name)} · {_fmt(info["unit"])}</h2>'
        f"<small>{_dual('参考列', 'Reference column')}　{escape(metric['reference'])}</small></div>"
        f'<span class="{badge}">{state}</span></header><div class="stats">{"".join(boxes)}</div>'
        f'<div class="sub">{_dual("允许绝对差", "Allowed absolute difference")} = {tolerance}</div>'
        + _rows_block(issues, keys, True, _dual("待核对", "Review"))
        + _rows_block(others, keys, False, _dual("其余记录", "Other rows"))
        + "</section>"
    )


def comparison_html(result):
    buckets = {key: [] for key in result["metrics"]}
    for r in result["records"]:
        buckets[r["read_column"]].append(r)
    title = _dual("读图与参考表核对", "Reading comparison")
    pair = escape(result["readings"]["file"]) + "　↔　" + escape(result["reference"]["file"])
    count = f"{_dual('匹配组数', 'Matched keys')} {result['matched_keys']}"
    cards = "".join(_card(result, m, buckets[m["read"]]) for m in result["config"]["values"])
    notes = "".join(f'<p class="warn">{escape(w)}</p>' for w in result["warnings"])
    provenance = "".join(
        f"<p>{escape(s['file'])}　<code>{s['sha256']}</code></p>"
        for s in (result["readings"], result["reference"])
    )
    details = _dual(
        "差值等于读数减参考值。表中数值按显示精度取舍。仅用两边均有数字且状态有效的记录计算差值。请再核对单位和分组。",
        "Differences are readings minus references. Numbers are rounded for display. Only valid pairs enter the error summary. Check units and group definitions.",
    )
    csv_file = escape(Path(result["output_csv"]).name) if result["output_csv"] else ""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>读图核对 · Chart comparison</title><style>{_STYLE}</style></head>
<body><input id="en" type="checkbox"><label for="en">{_dual("中文", "English")}</label>
<main><div class="name">GRAPH VALUE DIGITIZER · v{escape(result["version"])}</div><h1>{title}</h1>
<p class="intro">{pair}　·　{count}</p>{notes}{cards}<footer><p>{details}</p><p>{csv_file}</p>
<details><summary>{_dual("源表文件核对码", "Source file checksums")} · SHA-256</summary>{provenance}</details>
</footer></main></body></html>"""
