"""Rebuild all synthetic fixtures, fixing workbook and ZIP timestamps."""

import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import yaml
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1] / "examples"


def generate(root=ROOT):
    root.mkdir(exist_ok=True, parents=True)
    w = Workbook()
    w.active.title = "empty"
    sales = w.create_sheet("sales")
    for row in [
        [],
        [],
        ["تاریخ", "منطقه", "مبلغ‌فروش", "کد ملی"],
        ["۱۴۰۳/۰۱/۰۱", "شمال", "۱٬۲۰۰", "0000000001"],
        ["۱۴۰۳/۰۱/۰۱", "شمال", "۳۰۰", "0000000002"],
        ["۱۴۰۳/۰۱/۰۱", "جنوب", None, "0000000003"],
        ["۱۴۰۳/۰۱/۰۲", "غرب", "(۵۰)", "0000000004"],
    ]:
        sales.append(row)
    w.create_sheet("notes").append(["synthetic"])
    buf = BytesIO()
    w.save(buf)
    with ZipFile(buf) as src, ZipFile(root / "messy_sales.xlsx", "w") as dst:
        for name in sorted(src.namelist()):
            data = src.read(name)
            if name == "docProps/core.xml":
                data = re.sub(rb"\d{4}-\d\d-\d\dT[0-9:.]+Z", b"2024-03-20T00:00:00Z", data)
            dst.writestr(ZipInfo(name), data)
    for name, values in [("source", [1500, 500, 250]), ("dashboard", [1300, 700, 250])]:
        rows = ["date,region,revenue"] + [
            f"2024-03-{d},{r},{v}"
            for (d, r), v in zip(
                [(20, "north"), (20, "south"), (21, "west")], values, strict=True
            )
        ]
        (root / f"{name}.csv").write_text(
            "\n".join(rows) + "\n", encoding="utf-8", newline="\n"
        )
    c = dict(
        version=1,
        dataset=dict(name="messy_sales", owner="analytics"),
        columns=[
            dict(name="تاریخ", type="date", required=True),
            dict(
                name="منطقه",
                type="string",
                required=True,
                allowed_values=["شمال", "جنوب", "غرب", "شرق"],
            ),
            dict(name="مبلغ فروش", type="decimal", required=True, min=0),
            dict(name="کد ملی", type="string", required=True),
        ],
        keys=[["تاریخ", "منطقه"]],
        metrics=[
            dict(
                name="revenue_total",
                column="مبلغ فروش",
                aggregation="sum",
                definition="Sum of recognized sales for the reporting period.",
                unit="IRR",
            )
        ],
    )
    (root / "contract.yaml").write_text(
        yaml.safe_dump(c, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    generate()
