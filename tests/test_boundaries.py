import json
from datetime import date

from openpyxl import Workbook

from kpi_gate.cli import main


def test_excel_native_date(tmp_path):
    book = Workbook()
    book.active.append(["d", "value"])
    book.active.append([date(2024, 3, 20), 125])
    book.save(tmp_path / "a.xlsx")
    (tmp_path / "b.csv").write_text("d,value\n۱۴۰۳/۰۱/۰۱,۱۲۵", encoding="utf8")
    assert (
        main(
            [
                "reconcile",
                str(tmp_path / "a.xlsx"),
                str(tmp_path / "b.csv"),
                "--key",
                "d",
                "--metric",
                "value",
            ]
        )
        == 0
    )


def test_rename_by_content(tmp_path):
    a, b, j = (tmp_path / name for name in ("a.csv", "b.csv", "out.json"))
    a.write_text("city,id\nx,1\ny,2")
    b.write_text("market,id\ny,2\nx,1")
    assert main(["diff", str(a), str(b), "--json", str(j)]) == 0
    (rename,) = json.loads(j.read_text(encoding="utf8"))["diff"]["probable_renames"]
    assert rename["matching_distinct_values"] and rename["confidence"] == "probable"


def test_total_can_fail_independently(tmp_path):
    a, b, j = (tmp_path / name for name in ("a.csv", "b.csv", "out.json"))
    a.write_text("k,v\nx,0.1\nx,0.2\ny,0.3")
    b.write_text("k,v\nx,0.4\ny,0.4")
    assert (
        main(
            [
                "reconcile",
                str(a),
                str(b),
                "--key",
                "k",
                "--metric",
                "v",
                "--tolerance",
                "0.1",
                "--json",
                str(j),
            ]
        )
        == 1
    )
    summary = json.loads(j.read_text(encoding="utf8"))["evidence"]["reconciliation"]
    assert (
        summary["status_counts"]["within_tolerance"] == 2
        and summary["total_status"] == "mismatch"
    )


def test_mean_weighted(tmp_path):
    a, j = tmp_path / "a.csv", tmp_path / "j.json"
    a.write_text("k,v\nx,3\nx,6\ny,12")
    assert (
        main(
            [
                "reconcile",
                str(a),
                str(a),
                "--key",
                "k",
                "--metric",
                "v",
                "--aggregation",
                "mean",
                "--json",
                str(j),
            ]
        )
        == 0
    )
    assert json.loads(j.read_text(encoding="utf8"))["reconcile"]["total"]["left"] == 7
