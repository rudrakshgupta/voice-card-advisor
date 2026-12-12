"""Tests for reading a shared statement. No model, no network."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import statement  # noqa: E402
from statement import StatementError  # noqa: E402

SAMPLE = Path(__file__).resolve().parents[2] / "web" / "public" / "sample-statement.csv"


def test_sample_statement_is_summarised_by_category():
    s = statement.summarise("sample-statement.csv", SAMPLE.read_bytes())
    assert s["ok"] and s["months"] == 3 and s["period"] == "Sep 2026 to Nov 2026"
    assert s["top"] == "online_shopping"
    keys = [c["key"] for c in s["categories"]]
    assert keys[:2] == ["online_shopping", "dining_entertainment"]
    assert sum(c["share"] for c in s["categories"]) in range(98, 103)  # rounded shares
    # 66 rows in the file: 3 card payments, 1 refund and 1 late fee are not spending.
    assert s["transactions"] == 61
    assert 400_000 < s["annual_spend"] < 500_000


def test_summary_carries_totals_only_never_lines_from_the_file():
    s = statement.summarise("sample-statement.csv", SAMPLE.read_bytes())
    blob = (json.dumps(s) + statement.spoken_brief(s)).lower()
    for leaked in ("amazon", "swiggy", "hpcl", "xxxx", "0000", "bangalore", "thank you"):
        assert leaked not in blob


def test_lines_that_are_not_spending_are_ignored():
    assert statement.categorise("PAYMENT RECEIVED - THANK YOU") is None
    assert statement.categorise("REFUND - FLIPKART INTERNET") is None
    assert statement.categorise("LATE PAYMENT FEE") is None
    assert statement.categorise("SWIGGY INSTAMART") == "groceries_bills"  # the specific word wins
    assert statement.categorise("SWIGGY BANGALORE") == "dining_entertainment"
    assert statement.categorise("INDIAN OIL PETROL PUMP") == "fuel"
    assert statement.categorise("SOME LOCAL SHOP") == "everyday"


def test_csv_with_separate_debit_and_credit_columns():
    rows = ["Txn Date,Narration,Withdrawal Amt,Deposit Amt,Balance"]
    rows += [f"0{i}/10/2026,UPI-ZOMATO ONLINE ORDER,{400 + i}.00,,50000.00" for i in range(1, 7)]
    rows += ["07/10/2026,NEFT CR SALARY OCT,,85000.00,135000.00"]
    s = statement.summarise("bank.csv", "\n".join(rows).encode())
    assert s["transactions"] == 6 and s["top"] == "dining_entertainment" and s["months"] == 1


def _tiny_pdf(lines: list[str]) -> bytes:
    """A minimal one-page text PDF, built by hand so the test needs no PDF-writing library."""
    stream = "BT /F1 10 Tf 12 TL 40 780 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def test_text_pdf_statement_is_read():
    lines = ["Card statement  01 Nov 2026 to 30 Nov 2026", "Date        Description                 Amount"]
    lines += [f"0{i}/11/2026  HPCL FUEL STATION            2,{100 + i}50.00" for i in range(1, 5)]
    lines += ["12/11/2026  AMAZON PAY INDIA             1,999.00", "15/11/2026  PAYMENT RECEIVED THANK YOU   9,000.00 Cr"]
    s = statement.summarise("november.pdf", _tiny_pdf(lines))
    assert s["transactions"] == 5 and s["top"] == "fuel" and s["period"] == "Nov 2026"


def test_unusable_files_are_refused_with_a_reason():
    with pytest.raises(StatementError) as too_big:
        statement.summarise("big.csv", b"x" * (statement.MAX_BYTES + 1))
    assert too_big.value.code == "too_large"

    with pytest.raises(StatementError) as wrong_type:
        statement.summarise("photo.heic", b"not a statement")
    assert wrong_type.value.code == "unsupported_type"

    with pytest.raises(StatementError) as empty:
        statement.summarise("empty.csv", b"Date,Description,Amount\n01/11/2026,AMAZON,100.00\n")
    assert empty.value.code == "too_few"

    with pytest.raises(StatementError) as scanned:
        statement.summarise("scan.pdf", _tiny_pdf([]))
    assert scanned.value.code == "no_text"

    with pytest.raises(StatementError) as broken:
        statement.summarise("broken.pdf", b"%PDF-1.4 this is not really a pdf")
    assert broken.value.code == "unreadable"
