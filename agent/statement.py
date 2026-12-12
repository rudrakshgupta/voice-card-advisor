"""Read a card or bank statement the customer chose to share, and reduce it to a
summary of spending by category.

Privacy is the design constraint here, not an afterthought:

* The file arrives over the call's own encrypted connection, is held in memory
  only, and is never written to disk or sent to any other service.
* Only the totals leave this module. Transaction lines, merchant names, account
  and card numbers are dropped as soon as the totals are computed, and nothing
  from the file is logged except counts.
* It runs only after the customer has agreed on the page (see the consent panel
  in web/components/StatementShare.tsx).

Reading is best effort: CSV exports and text-based PDFs. A scanned or image-only
statement has no text to read; that is the case for an OCR service such as
Sarvam's document intelligence API, and `extract_text` is where it would plug in.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

MAX_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 40
MIN_TRANSACTIONS = 5

# Same category keys the recommendation rules use, so a statement feeds straight into them.
CATEGORY_LABELS = {
    "online_shopping": "Online shopping",
    "dining_entertainment": "Food delivery, dining and entertainment",
    "groceries_bills": "Groceries and bills",
    "fuel": "Fuel",
    "travel": "Travel",
    "everyday": "Everything else",
}

# Checked in this order: the more specific words first ("instamart" before "swiggy").
_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("fuel", ("petrol", "diesel", "fuel", "hpcl", "bpcl", "iocl", "indian oil", "indianoil",
              "bharat petroleum", "hindustan petroleum", "shell", "nayara", "filling station")),
    ("groceries_bills", ("bigbasket", "blinkit", "zepto", "instamart", "dmart", "d mart", "jiomart",
                         "reliance fresh", "supermarket", "grocery", "kirana", "electricity", "bescom",
                         "tata power", "adani electricity", "airtel", "jio ", "vodafone", "broadband",
                         "fibernet", "piped gas", "mahanagar gas", "indraprastha gas", "water bill",
                         "bill payment", "bbps", "recharge", "dth")),
    ("dining_entertainment", ("swiggy", "zomato", "restaurant", "cafe", "starbucks", "domino", "pizza",
                              "mcdonald", "kfc", "burger", "barbeque", "dineout", "eazydiner",
                              "bookmyshow", "pvr", "inox", "netflix", "hotstar", "spotify", "prime video",
                              "zee5", "sonyliv", "youtube premium", "bar ", "brewery")),
    ("travel", ("indigo", "air india", "vistara", "akasa", "spicejet", "airlines", "airways",
                "makemytrip", "goibibo", "cleartrip", "easemytrip", "yatra", "irctc", "redbus",
                "hotel", "resort", "oyo", "airbnb", "booking.com", "agoda", "marriott", "taj ")),
    ("online_shopping", ("amazon", "flipkart", "myntra", "ajio", "nykaa", "meesho", "tata cliq",
                         "tatacliq", "croma", "reliance digital", "snapdeal", "firstcry", "decathlon",
                         "ikea", "lenskart", "apple store")),
]

# Lines that are not spending at all: payments towards the card, refunds, credits, bank charges.
_NOT_SPEND = ("payment received", "payment - thank you", "payment thank you", "autopay", "auto debit payment",
              "refund", "reversal", "cashback", "salary", "interest", "finance charge", "late fee",
              "late payment", "gst", "igst", "cgst", "sgst", "annual fee", "joining fee", "neft cr",
              "imps cr", "opening balance", "closing balance", "credit interest")

_AMOUNT = r"(?:₹|rs\.?|inr)?\s*-?\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|(?:₹|rs\.?|inr)?\s*-?\d+(?:\.\d{1,2})?"
_DATE = re.compile(
    r"^\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}[ -][A-Za-z]{3,9}[ -,]+\d{2,4})\b"
)
_TRAILING = re.compile(rf"({_AMOUNT})\s*(cr|dr|c|d)?\.?\s*$", re.IGNORECASE)
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y", "%d %b %Y", "%d-%b-%Y",
                 "%d %b %y", "%d-%b-%y", "%d %B %Y", "%d %b, %Y")


class StatementError(Exception):
    """A statement that cannot be used. `code` is safe to show; nothing from the file is in it."""

    MESSAGES = {
        "too_large": "The file is larger than 5 MB.",
        "unsupported_type": "Only PDF and CSV statements can be read.",
        "locked_pdf": "The PDF is password protected.",
        "no_text": "The PDF is a scan or image, with no text to read.",
        "too_few": "Too few transactions could be read from the file.",
        "unreadable": "The file could not be read.",
    }

    def __init__(self, code: str) -> None:
        super().__init__(self.MESSAGES.get(code, code))
        self.code = code


@dataclass
class Txn:
    month: str | None  # "2026-11", used only to count how many months the statement covers
    description: str
    amount: float


def categorise(description: str) -> str | None:
    """The spending category for one line, or None if the line is not spending."""
    text = f" {description.lower()} "
    if any(word in text for word in _NOT_SPEND):
        return None
    for category, words in _KEYWORDS:
        if any(word in text for word in words):
            return category
    return "everyday"


def _to_amount(raw: str) -> float | None:
    cleaned = re.sub(r"[^\d.\-]", "", raw.replace(",", ""))
    try:
        return float(cleaned) if cleaned not in ("", "-", ".") else None
    except ValueError:
        return None


def _month(raw: str) -> str | None:
    raw = re.sub(r"\s+", " ", raw.strip().replace(",", ", ")).replace(" ,", ",")
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m")
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------- reading files


def extract_text(filename: str, data: bytes) -> str:
    """Text of a PDF statement. A scanned PDF raises `no_text`; an OCR service would go here."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:  # pragma: no cover
        raise StatementError("unreadable") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise StatementError("locked_pdf")
        pages = [page.extract_text() or "" for page in reader.pages[:MAX_PDF_PAGES]]
    except StatementError:
        raise
    except (PdfReadError, Exception) as exc:
        raise StatementError("unreadable") from exc
    text = "\n".join(pages)
    if len(re.sub(r"\s", "", text)) < 40:
        raise StatementError("no_text")
    return text


def _from_text(text: str) -> list[Txn]:
    """One transaction per line that starts with a date and ends with an amount."""
    out: list[Txn] = []
    for line in text.splitlines():
        date = _DATE.match(line)
        if not date:
            continue
        rest = line[date.end():]
        # A bank statement line ends "... amount balance"; a card statement line ends "... amount [Cr]".
        tail = _TRAILING.search(rest)
        if not tail:
            continue
        marker = (tail.group(2) or "").lower()
        body = rest[: tail.start()].rstrip()
        earlier = _TRAILING.search(body)
        if earlier and re.search(r"\d\.\d{2}\s*$", earlier.group(1)):
            # Two money columns: the first is the transaction, the second the running balance.
            amount, body = _to_amount(earlier.group(1)), body[: earlier.start()]
            marker = (earlier.group(2) or marker).lower()
        else:
            amount = _to_amount(tail.group(1))
        if amount is None or amount <= 0 or marker in ("cr", "c"):
            continue
        out.append(Txn(_month(date.group(1)), body.strip(), amount))
    return out


def _from_csv(data: bytes) -> list[Txn]:
    text = data.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    header_at = next(
        (i for i, row in enumerate(rows[:25]) if any("date" in c.lower() for c in row) and len(row) >= 3), None
    )
    if header_at is None:
        return _from_text(text.replace(",", " "))
    header = [c.strip().lower() for c in rows[header_at]]

    def col(*names: str) -> int | None:
        return next((i for i, h in enumerate(header) if any(n in h for n in names)), None)

    date_c = col("date")
    desc_c = col("description", "narration", "particular", "details", "merchant", "transaction")
    debit_c, credit_c = col("debit", "withdrawal"), col("credit", "deposit")
    amount_c, type_c = col("amount"), col("type", "dr/cr", "cr/dr")
    if desc_c is None or (amount_c is None and debit_c is None):
        return []
    out: list[Txn] = []
    for row in rows[header_at + 1:]:
        if len(row) <= desc_c:
            continue
        cell = lambda i: row[i].strip() if i is not None and i < len(row) else ""  # noqa: E731
        if debit_c is not None:
            amount = _to_amount(cell(debit_c))
        else:
            raw = cell(amount_c)
            kind = cell(type_c).lower()
            is_credit = kind.startswith("c") or raw.lower().rstrip(". ").endswith("cr") or raw.strip().startswith("-")
            amount = None if is_credit else _to_amount(raw)
        if amount is None or amount <= 0:
            continue
        out.append(Txn(_month(cell(date_c)), cell(desc_c), amount))
    return out


# --------------------------------------------------------------------------- the summary


def summarise(filename: str, data: bytes) -> dict[str, Any]:
    """Spending by category from one statement file. Raises StatementError if it cannot be used."""
    if len(data) > MAX_BYTES:
        raise StatementError("too_large")
    name = filename.lower()
    if name.endswith(".pdf") or data[:5] == b"%PDF-":
        txns = _from_text(extract_text(filename, data))
    elif name.endswith((".csv", ".txt")):
        txns = _from_csv(data)
    else:
        raise StatementError("unsupported_type")

    totals: dict[str, float] = {}
    months: set[str] = set()
    counted = 0
    for t in txns:
        category = categorise(t.description)
        if category is None:
            continue
        totals[category] = totals.get(category, 0.0) + t.amount
        counted += 1
        if t.month:
            months.add(t.month)
    if counted < MIN_TRANSACTIONS:
        raise StatementError("too_few")

    n_months = max(len(months), 1)
    monthly_total = sum(totals.values()) / n_months
    categories = [
        {
            "key": key,
            "label": CATEGORY_LABELS[key],
            "monthly": int(round(amount / n_months, -2)),
            "share": round(100 * amount / sum(totals.values())),
        }
        for key, amount in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
        if amount > 0
    ]
    # "Everything else" is never the headline: a card is chosen for a named category.
    named = [c for c in categories if c["key"] != "everyday"]
    ordered = sorted(months)
    return {
        "ok": True,
        "transactions": counted,
        "months": n_months,
        "period": _period(ordered),
        "monthly_spend": int(round(monthly_total, -2)),
        "annual_spend": int(round(monthly_total * 12, -3)),
        "categories": categories,
        "top": (named[0] if named else categories[0])["key"],
    }


def _period(months: list[str]) -> str | None:
    if not months:
        return None
    first, last = (datetime.strptime(m, "%Y-%m").strftime("%b %Y") for m in (months[0], months[-1]))
    return first if first == last else f"{first} to {last}"


def spoken_brief(summary: dict[str, Any]) -> str:
    """The summary as one line of plain facts for the LLM to turn into speech."""
    parts = [f"{c['label'].lower()} about ₹{c['monthly']:,} a month" for c in summary["categories"][:3]]
    return (
        f"Over {summary['months']} month(s), total card spending is about ₹{summary['monthly_spend']:,} a month "
        f"(about ₹{summary['annual_spend']:,} a year). Largest categories: " + "; ".join(parts) + "."
    )
