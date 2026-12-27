import json

from kpi_gate.cli import main


def run_profile(tmp_path, name, text, *extra):
    source = tmp_path / name
    source.write_text(text, encoding="utf-8")
    out_json = tmp_path / f"{name}.json"
    out_html = tmp_path / f"{name}.html"
    assert (
        main(
            [
                "profile",
                str(source),
                "--json",
                str(out_json),
                "--html",
                str(out_html),
                *extra,
            ]
        )
        == 0
    )
    return (
        json.loads(out_json.read_text(encoding="utf-8")),
        out_json.read_text(encoding="utf-8") + out_html.read_text(encoding="utf-8"),
        out_html.read_text(encoding="utf-8"),
    )


def test_phone_under_neutral_header_is_redacted(tmp_path):
    doc, text, _html = run_profile(
        tmp_path,
        "h01.csv",
        "date,revenue,col5\n2026-01-01,100,09123456789\n2026-01-02,200,09123456780\n",
    )
    column = doc["profile"]["columns"][2]
    assert column["sensitive"] is True
    assert "sum" not in column and "min" not in column and "max" not in column
    assert "09123456789" not in text and "09123456780" not in text


def test_ten_digit_identifier_under_misleading_header_is_redacted(tmp_path):
    doc, text, _html = run_profile(
        tmp_path,
        "h02.csv",
        "date,revenue,sales_contact\n2026-01-01,100,0012345678\n2026-01-02,200,0012345679\n",
    )
    column = doc["profile"]["columns"][2]
    assert column["sensitive"] is True
    assert "sum" not in column and "mean" not in column
    assert "0012345678" not in text and "0012345679" not in text


def test_email_and_iban_in_note_are_redacted(tmp_path):
    doc, text, _html = run_profile(
        tmp_path,
        "h03.csv",
        "date,revenue,note\n"
        "2026-01-01,100,contact canary.user@example.test "
        "IBAN IR123456789012345678901234\n",
    )
    assert doc["profile"]["columns"][2]["sensitive"] is True
    assert "canary.user@example.test" not in text
    assert "IR123456789012345678901234" not in text


def test_manual_sensitive_column(tmp_path):
    doc, text, _html = run_profile(
        tmp_path,
        "manual.csv",
        "date,revenue,internal_code\n2026-01-01,100,123456\n",
        "--sensitive-column",
        "internal_code",
    )
    column = doc["profile"]["columns"][2]
    assert column["sensitive"] is True
    assert column["sensitive_reason"] == "declared sensitive"
    assert "sum" not in column
    assert "123456" not in text


def test_sensitive_key_and_metric_reconcile(tmp_path):
    left = tmp_path / "left.csv"
    right = tmp_path / "right.csv"
    left.write_text("customer_id,revenue\nCUST-CANARY-123,100\n", encoding="utf-8")
    right.write_text("customer_id,revenue\nCUST-CANARY-123,90\n", encoding="utf-8")
    out_json = tmp_path / "rec.json"
    out_html = tmp_path / "rec.html"
    assert (
        main(
            [
                "reconcile",
                str(left),
                str(right),
                "--key",
                "customer_id",
                "--metric",
                "revenue",
                "--json",
                str(out_json),
                "--html",
                str(out_html),
            ]
        )
        == 1
    )
    text = out_json.read_text(encoding="utf-8") + out_html.read_text(encoding="utf-8")
    assert "CUST-CANARY-123" not in text

    left.write_text("region,account_balance\nnorth,987654321\n", encoding="utf-8")
    right.write_text("region,account_balance\nnorth,987654320\n", encoding="utf-8")
    assert (
        main(
            [
                "reconcile",
                str(left),
                str(right),
                "--key",
                "region",
                "--metric",
                "account_balance",
            ]
        )
        == 2
    )


def test_html_injection_is_escaped(tmp_path):
    _, _text, text = run_profile(
        tmp_path,
        "h06.csv",
        "date,<script>alert(1)</script>,مبلغ‌فروش\n2026-01-01,<script>alert(2)</script>,100\n",
    )
    assert "<script>alert" not in text.lower()
    assert "&lt;script" in text.lower()
