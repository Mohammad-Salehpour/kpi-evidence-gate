from html import escape

import simplejson as json


def encoded(obj):
    return (
        json.dumps(obj, ensure_ascii=False, use_decimal=True, indent=2, allow_nan=False) + "\n"
    )


def title(name):
    return escape(name.replace("_", " ").capitalize())


def render(v):
    if isinstance(v, list):
        if not v:
            return "<em>None</em>"
        if all(isinstance(x, dict) for x in v):
            fields = list(dict.fromkeys(k for x in v for k in x))
            head = "".join(f"<th>{title(k)}</th>" for k in fields)
            rows = "".join(
                "<tr>" + "".join("<td>" + render(x.get(k)) + "</td>" for k in fields) + "</tr>"
                for x in v
            )
            return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
        return " · ".join(map(render, v))
    if isinstance(v, dict):
        return (
            "<dl>"
            + "".join(f"<dt>{title(k)}</dt><dd>{render(x)}</dd>" for k, x in v.items())
            + "</dl>"
        )
    if v is None:
        return "—"
    return '<bdi dir="auto">' + escape(str(v)) + "</bdi>"


STYLE = """
*{box-sizing:border-box}body{margin:3% auto;padding:0 4%;max-width:1500px;background:#f5f7fa;color:#162f44;font:15px/1.55 system-ui,Tahoma,sans-serif}
header{background:#112f43;color:white;padding:24px 30px;border-radius:12px;border-left:8px solid #2bb398}
header.fail{border-color:#f97562}header.warning{border-color:#f4b850}h1{margin:5px 0;font-size:30px}small{letter-spacing:2px}
section{margin:20px 0;background:white;padding:16px 24px;border:1px solid #dce5ec;border-radius:10px}h2{margin:0 0 12px;font-size:19px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left}td,th{padding:10px;vertical-align:top;border-bottom:1px solid #dde6ea}th,dt{color:#156357;font-weight:650}th{background:#e7f4f1;white-space:nowrap}tr:nth-child(even){background:#f8fafc}dl{margin:0}dt{margin-top:5px}dd{margin:0 0 8px}bdi{overflow-wrap:anywhere}td bdi{display:block;min-width:5ch}td dl{min-width:110px}details{margin-top:12px}summary{cursor:pointer}
@media print{.scroll{overflow:visible}body{font-size:9px;padding:0}td,th{padding:3px;white-space:normal}}
"""


def html(doc):
    e = doc["evidence"]
    command = e["command"]
    status = e["status"]
    out = f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>KPI Evidence Gate · {command}</title><style>{STYLE}</style><body><header class="{status}"><small>KPI EVIDENCE GATE / {e["tool_version"]}</small><h1>{command.title()} · {status.upper()}</h1>{len(e["findings"])} findings · {e["generated_at"]}</header>'

    def section(name, data):
        return f"<section><h2>{title(name)}</h2>{render(data)}</section>"

    out += section("findings", e["findings"])
    if "reconciliation" in e:
        out += section("reconciliation", e["reconciliation"])
    for name, data in doc[command].items():
        if isinstance(data, list) and data and isinstance(data[0], dict):
            out += section(name, data)
    out += section(
        "summary",
        {
            k: v
            for k, v in doc[command].items()
            if not (isinstance(v, list) and v and isinstance(v[0], dict))
        },
    )
    for item in e["inputs"]:
        out += (
            section("input", {k: v for k, v in item.items() if k != "columns"})
            + "<details><summary>Header mapping</summary>"
            + render(item["columns"])
            + "</details>"
        )
    if e["contract"]:
        out += section("contract", e["contract"])
    return out + section("normalization", e["normalization"]) + "</body></html>"
