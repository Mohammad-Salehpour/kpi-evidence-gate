import hashlib
import json
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from openpyxl import Workbook

from kpi_gate.cli import main
from kpi_gate.normalize import header, parse, sensitive
from scripts.generate_examples import generate

EX = Path("examples")


def write(p, data):
    p.write_text(data, encoding="utf8")
    return p


def execute(tmp, *args, code=0):
    j = tmp / "out.json"
    h = tmp / "out.html"
    assert main(list(map(str, [*args, "--json", j, "--html", h]))) == code
    doc = json.loads(j.read_text(encoding="utf8"))
    e = doc["evidence"]
    assert e["tool"] == "kpi-gate" and e["tool_version"] == "0.1.0"
    assert datetime.fromisoformat(e.pop("generated_at")).tzinfo
    html = h.read_text(encoding="utf8")
    assert "<script" not in html and 'dir="auto"' in html
    for item in e["inputs"]:
        raw = Path(item["path"]).read_bytes()
        assert (
            len(raw) == item["size_bytes"]
            and item["sha256"] == hashlib.sha256(raw).hexdigest()
            and item["sha256"] in html
        )
    for f in e["findings"]:
        assert set(f) >= {"code", "severity", "location", "expected", "observed", "remediation"}
    return doc


def codes(d):
    return {f["code"] for f in d["evidence"]["findings"]}


@pytest.mark.parametrize(
    "s,n",
    [
        ("۱۲٬۳۴۵٫۶", "12345.6"),
        ("١٢٪", "0.12"),
        ("(2,123.45)", "-2123.45"),
        ("1.234,56", "1234.56"),
        ("1 200", "1200"),
        ("0,25", "0.25"),
        ("−۵", "-5"),
    ],
)
def test_numbers(s, n):
    assert parse(s)[1] == Decimal(n)


def test_calendar_header():
    assert header(" كد‌ ملي ") == header("کدملی") and header("A B") == "ab"
    assert parse("۱۴۰۳/۰۱/۰۱") == parse("2024-03-20")
    assert parse("1402-12-30")[0] == "string"
    assert parse("2024-02-29T12:15:00")[0] == "datetime"


def test_bom_semicolon(tmp_path):
    p = write(
        tmp_path / "values.csv",
        '\ufeff\n\nFlag;qty;day;mix;note\ntrue;۱,۵;۱۴۰۳-۰۱-۰۱;3;"a;b"\nfalse;2;2024/03/22;abc;\nfalse;2;2024/03/22;abc;\n',
    )
    d = execute(tmp_path, "profile", p)["profile"]
    assert (d["duplicate_row_count"], d["row_count"], d["column_count"]) == (1, 3, 5)
    b, q, t, m, n = d["columns"]
    assert b["type"] == "boolean" and q["sum"] == 5.5 and q["min"] == 1.5 and q["max"] == 2
    assert t["min"] == "2024-03-20" and t["max"] == "2024-03-22"
    assert (
        m["type"] == "string"
        and n["missing_count"] == 2
        and n["missing_percentage"] == pytest.approx(200 / 3)
    )


def test_ambiguous(tmp_path):
    p = write(tmp_path / "a.csv", "a,A,,b\n1,2,3,4")
    assert codes(execute(tmp_path, "profile", p)) == {"duplicate_header", "blank_header"}
    assert main(["contract", "init", str(p), "--out", str(tmp_path / "d")]) == 2


def test_xlsx(tmp_path):
    p = EX / "messy_sales.xlsx"
    d = execute(tmp_path, "profile", p)
    m = d["evidence"]["inputs"][0]
    assert (
        m["sheet"] == "sales"
        and m["header_row"] == 3
        and m["columns"][2]["normalized"] == "مبلغفروش"
    )
    assert d["profile"]["columns"][2]["sum"] == 1450
    assert execute(tmp_path, "profile", p, "--sheet", "notes")["profile"]["row_count"] == 0
    assert main(["profile", str(p), "--sheet", "absent"]) == 2
    assert d == execute(tmp_path, "profile", p)


def test_generated(tmp_path):
    generate(tmp_path)
    originals = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    generate(tmp_path)
    assert originals == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_check(tmp_path):
    contract = EX / "contract.yaml"
    d = execute(tmp_path, "check", EX / "messy_sales.xlsx", "--contract", contract, code=1)
    assert codes(d) == {
        "duplicate_key",
        "out_of_range",
        "missing_required",
        "invalid_metric",
        "sensitive_column",
    }
    assert d["check"]["metrics"][0]["total"] is None
    assert (
        d["evidence"]["contract"]["sha256"] == hashlib.sha256(contract.read_bytes()).hexdigest()
    )


def test_contract_roundtrip(tmp_path):
    p = write(
        tmp_path / "a.csv",
        "day,region,v\n2020-01-01,north,4\n2020-01-01,south,4\n2020-01-02,north,4\n",
    )
    c = tmp_path / "c.yaml"
    assert main(["contract", "init", str(p), "--out", str(c)]) == 0
    data = yaml.safe_load(c.read_text(encoding="utf8"))
    assert data["keys"] == [["day", "region"]]
    assert not codes(execute(tmp_path, "check", p, "--contract", c))
    data["columns"][1]["allowed_values"] = ["south"]
    data["dataset"]["freshness"] = dict(column="day", max_age_days=1)
    data["metrics"] = [
        dict(name="total", column="v", aggregation="sum", definition="Sum", unit="items")
    ]
    write(c, yaml.safe_dump(data))
    d = execute(tmp_path, "check", p, "--contract", c, code=1)
    assert codes(d) == {"stale_data", "not_allowed"} and d["check"]["metrics"][0]["total"] == 12
    write(p, "day,extra,v\n2020-01-01,x,oops")
    assert codes(execute(tmp_path, "check", p, "--contract", c, code=1)) >= {
        "missing_column",
        "unexpected_column",
        "type_mismatch",
        "invalid_metric",
    }


@pytest.mark.parametrize(
    "value",
    [
        "[",
        "{}",
        "version: 2",
        "version: 1\nversion: 1",
        "columns: null",
        "!!python/object:object {}",
    ],
)
def test_invalid_contract(tmp_path, value, capsys):
    c = write(tmp_path / "invalid.yaml", value)
    assert main(["check", str(EX / "source.csv"), "--contract", str(c)]) == 2
    assert str(c) in capsys.readouterr().err


def test_bad_input(tmp_path, capsys):
    for name in ("absent.csv", "broken.xlsx", "empty.csv", "bad.csv"):
        p = tmp_path / name
        if name != "absent.csv":
            p.write_bytes(b"" if name == "empty.csv" else b"\xff")
        assert main(["profile", str(p)]) == 2
        assert name in capsys.readouterr().err
    p = write(tmp_path / "a.csv", "v\n1")
    assert main(["profile", str(p), "--json", str(p)]) == 2 and p.read_text() == "v\n1"


def test_drift(tmp_path):
    p = write(
        tmp_path / "old.csv", "id,مبلغ‌فروش,region,old_field,x\n1,2,north,a,1\n2,3,south,b,2"
    )
    q = write(
        tmp_path / "new.csv",
        "ID,مبلغ فروش,region_name,new_field,x\n1,5,north,d,z\n1,,south,e,z\n3,1,west,f,z",
    )
    d = execute(tmp_path, "diff", p, q)["diff"]
    assert d["duplicate_keys"]["delta"] == 1 and d["row_count"]["delta"] == 1
    assert "region" in d["removed"] and "region_name" in d["added"]
    assert any(
        r["old"] == "region" and r["confidence"] == "probable" for r in d["probable_renames"]
    )
    x = d["columns"][1]
    assert (
        x["sum"]["delta"] == 1
        and x["mean"]["delta"] == 0.5
        and x["missing_percentage"]["delta"] > 33
    )
    assert d["columns"][2]["type_changed"]


def test_grand_total(tmp_path):
    args = [
        "reconcile",
        EX / "source.csv",
        EX / "dashboard.csv",
        "--key",
        "date,region",
        "--metric",
        "revenue",
    ]
    d = execute(tmp_path, *args, code=1)
    assert d == execute(tmp_path, *args, code=1)
    s = d["evidence"]["reconciliation"]
    assert s["total_status"] == "exact" and s["left_total"] == s["right_total"] == 2250
    assert (
        s["status_counts"]["mismatch"] == 2
        and d["reconcile"]["groups"][0]["difference"] == -200
    )


@pytest.mark.parametrize(
    "options,status,code",
    [
        ([], "mismatch", 1),
        (["--tolerance", "1"], "within_tolerance", 0),
        (["--relative-tolerance", "0.01"], "within_tolerance", 0),
        (["--aggregation", "count"], "exact", 0),
        (["--aggregation", "mean", "--tolerance", "0.5"], "within_tolerance", 0),
    ],
)
def test_tolerance(tmp_path, options, status, code):
    p = write(tmp_path / "a.csv", "k,v\na,20\na,80")
    q = write(tmp_path / "b.csv", "k,v\na,21\na,80")
    d = execute(tmp_path, "reconcile", p, q, "--key", "k", "--metric", "v", *options, code=code)
    assert d["reconcile"]["groups"][0]["status"] == status


def test_one_sided_and_invalid(tmp_path):
    p = write(tmp_path / "a.csv", "k,v\na,6\nb,1\nc,0\nd,1")
    q = write(tmp_path / "b.csv", "k,v\na,7\nb,100\ne,0\nd,oops")
    d = execute(tmp_path, "reconcile", p, q, "--key", "k", "--metric", "v", code=1)
    assert codes(d) >= {"missing_left", "missing_right", "invalid_metric"}
    assert (
        d["reconcile"]["groups"][0]["difference"] == 99 and d["reconcile"]["total"]["left"] == 8
    )


def test_cross_format(tmp_path):
    w = Workbook()
    w.active.append(["day", "v"])
    w.active.append(["۱۴۰۳/۰۱/۰۱", "۳٫۵"])
    p = tmp_path / "a.xlsx"
    w.save(p)
    q = write(tmp_path / "b.csv", "day,v\n2024-03-20,3.5")
    assert (
        execute(tmp_path, "reconcile", p, q, "--key", "day", "--metric", "v")["reconcile"][
            "total"
        ]["status"]
        == "exact"
    )


@pytest.mark.parametrize(
    "name",
    [
        "national ID",
        "PhoneNumber",
        "e-mail",
        "customer_id",
        "account",
        "card",
        "password",
        "API_TOKEN",
        "كد‌ ملي",
        "موبایل",
        "ایمیل",
        "شماره حساب",
        "رمز",
    ],
)
def test_sensitive(name):
    assert sensitive(name)


def test_redaction(tmp_path, capsys, caplog):
    secret = "987654321012345"
    p = write(tmp_path / "a.csv", f"کد‌ملی,email,v\n{secret},SYNTHETIC_CANARY,1")
    q = write(tmp_path / "b.csv", "کد ملی,email,v\n1,other,1")
    c = tmp_path / "draft.yaml"
    assert main(["contract", "init", str(p), "--out", str(c)]) == 0
    spec = yaml.safe_load(c.read_text(encoding="utf8"))
    spec["columns"][0].update(type="integer", max=1)
    spec["metrics"] = [
        dict(name="total", column="کد ملی", aggregation="sum", definition="Synthetic", unit="u")
    ]
    write(c, yaml.safe_dump(spec))
    for args, code in [
        (["profile", p], 0),
        (["diff", p, q], 0),
        (["check", p, "--contract", c], 1),
        (["reconcile", p, q, "--key", "کد ملی,email", "--metric", "v"], 1),
    ]:
        execute(tmp_path, *args, code=code)
        assert main(list(map(str, args))) == code
        out, err = capsys.readouterr()
        for value in (secret, "SYNTHETIC_CANARY"):
            assert value not in out + err + caplog.text + "".join(
                x.read_text(encoding="utf8") for x in tmp_path.iterdir() if x.suffix != ".csv"
            )
    assert main(["reconcile", str(p), str(q), "--key", "v", "--metric", "email"]) == 2


def test_escape(tmp_path):
    p = write(tmp_path / "a.csv", "k,v\n<script>alert(1)</script>,1")
    execute(tmp_path, "reconcile", p, p, "--key", "k", "--metric", "v")
    assert "&lt;script&gt;" in (tmp_path / "out.html").read_text(encoding="utf8")


def test_cli_exit():
    for args, code in [
        (["profile", "examples/source.csv"], 0),
        (["check", "examples/messy_sales.xlsx", "--contract", "examples/contract.yaml"], 1),
        (["profile"], 2),
    ]:
        assert subprocess.run([sys.executable, "-m", "kpi_gate.cli", *args]).returncode == code
