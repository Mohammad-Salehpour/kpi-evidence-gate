import json

from openpyxl import Workbook

from kpi_gate.cli import main


def test_persian_normalized_duplicate_key(tmp_path):
    source = tmp_path / "h17.csv"
    source.write_text(
        "تاریخ,منطقه,درآمد\n۱۴۰۴/۱۰/۱۱,شمال‌شرق,100\n1404/10/11,شمال شرق,200\n",
        encoding="utf-8",
    )
    contract = tmp_path / "contract.yaml"
    contract.write_text(
        """version: 1
dataset: {name: sales, owner: analytics}
columns:
  - {name: تاریخ, type: date, required: true}
  - {name: منطقه, type: string, required: true}
  - {name: درآمد, type: decimal, required: true}
keys: [[تاریخ, منطقه]]
metrics: []
""",
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    assert main(["check", str(source), "--contract", str(contract), "--json", str(out)]) == 1
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert "duplicate_key" in {f["code"] for f in doc["evidence"]["findings"]}


def test_xlsx_prefers_visible_sheet_and_warns_formula_merged(tmp_path):
    path = tmp_path / "h12.xlsx"
    wb = Workbook()
    hidden = wb.active
    hidden.title = "hidden"
    hidden.sheet_state = "hidden"
    hidden.append(["x"])
    hidden.append([1])
    sales = wb.create_sheet("sales")
    sales.merge_cells("A1:B1")
    sales["A1"] = "گزارش"
    sales.append(["date", "revenue"])
    sales.append(["2026-01-01", "=50+50"])
    wb.save(path)

    out = tmp_path / "out.json"
    assert main(["profile", str(path), "--json", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["evidence"]["inputs"][0]["sheet"] == "sales"
    codes = {f["code"] for f in doc["evidence"]["findings"]}
    assert {"formula_cells", "merged_cells"} <= codes


def test_freshness_as_of_boundary_and_future(tmp_path):
    contract = tmp_path / "contract.yaml"
    contract.write_text(
        """version: 1
dataset: {name: sales, owner: analytics, freshness: {column: date, max_age_days: 7}}
columns:
  - {name: date, type: date, required: true}
  - {name: region, type: string, required: true}
  - {name: revenue, type: decimal, required: true}
keys: [[date, region]]
metrics: []
""",
        encoding="utf-8",
    )
    cases = [
        ("2026-01-01", 0),
        ("2025-12-31", 1),
        ("2026-01-09", 1),
    ]
    for date, expected in cases:
        source = tmp_path / f"{date}.csv"
        source.write_text(f"date,region,revenue\n{date},north,100\n", encoding="utf-8")
        assert (
            main(
                [
                    "check",
                    str(source),
                    "--contract",
                    str(contract),
                    "--as-of",
                    "2026-01-08",
                ]
            )
            == expected
        )
