"""Lead capture: validation, callback slots and storage.

This module is the stand-in for the bank's CRM. `LeadStore.save` is the one
place a real integration (Salesforce, LeadSquared, an internal lead API) would
plug in.

Storage backends:
* Upstash Redis over REST when UPSTASH_REDIS_REST_URL and _TOKEN are set. Used in
  the deployed demo because the agent container has no durable disk.
* A local JSONL file otherwise. Good for development.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger("advisor.leads")

try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # Windows without the tzdata package
    from datetime import timezone

    IST = timezone(timedelta(hours=5, minutes=30), "IST")  # type: ignore[assignment]

REDIS_KEY = "advisor:records"

# --------------------------------------------------------------------------- phone numbers

_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5",
    "छह": "6", "छः": "6", "सात": "7", "आठ": "8", "नौ": "9",
}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalize_indian_mobile(raw: str | None) -> str | None:
    """Return a 10-digit Indian mobile number, or None if it is not one.

    Speech-to-text can hand back '98765 43210', '+91-9876543210', Devanagari
    digits, or number words, so be forgiving about format and strict about the
    result: exactly 10 digits starting with 6, 7, 8 or 9.
    """
    if not raw:
        return None
    text = str(raw).translate(_DEVANAGARI_DIGITS).lower()
    for word, digit in _DIGIT_WORDS.items():
        text = re.sub(rf"(?<![^\W\d_]){re.escape(word)}(?![^\W\d_])", digit, text)
    digits = re.sub(r"\D", "", text)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return digits
    return None


def mask_phone(phone: str) -> str:
    """9876543210 -> ••••••3210. The UI and logs never show the full number."""
    return "•" * 6 + phone[-4:]


def speakable_phone(phone: str) -> str:
    """Digits spaced out so the voice reads them one by one for confirmation."""
    return " ".join(phone[:5]) + ", " + " ".join(phone[5:])


# --------------------------------------------------------------------------- callback slots

WINDOWS = {
    "morning": ("10 am to 12 noon", 12),
    "afternoon": ("2 pm to 4 pm", 16),
    "evening": ("5 pm to 7 pm", 19),
}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY_ALIASES = {"aaj": "today", "kal": "tomorrow", "parso": "day_after", "आज": "today", "कल": "tomorrow", "परसों": "day_after"}
_WINDOW_ALIASES = {
    "subah": "morning", "dopahar": "afternoon", "shaam": "evening", "sham": "evening",
    "सुबह": "morning", "दोपहर": "afternoon", "शाम": "evening", "noon": "afternoon",
    "night": "evening", "lunch": "afternoon",
}


def resolve_callback_slot(day: str, window: str, now: datetime | None = None) -> dict[str, Any]:
    """Turn 'tomorrow' + 'evening' into a concrete slot in IST.

    Advisors call Monday to Saturday, 10 am to 7 pm. A request that falls on a
    Sunday, or in a window that has already passed today, moves to the next
    working slot and the result says so, so the agent can tell the customer.
    """
    now = now or datetime.now(IST)
    d = (day or "").strip().lower()
    d = _DAY_ALIASES.get(d, d)
    w = (window or "").strip().lower()
    w = _WINDOW_ALIASES.get(w, w)
    if w not in WINDOWS:
        w = next((k for k in WINDOWS if k in w), "")
    if not w:
        return {"ok": False, "error": "time_window must be morning, afternoon or evening"}

    target: date | None = None
    if d in ("today", "now", ""):
        target = now.date()
    elif d == "tomorrow":
        target = now.date() + timedelta(days=1)
    elif d in ("day_after", "day after tomorrow", "day_after_tomorrow"):
        target = now.date() + timedelta(days=2)
    elif d in _WEEKDAYS:
        ahead = (_WEEKDAYS.index(d) - now.weekday()) % 7
        target = now.date() + timedelta(days=ahead or 7)
    else:
        try:
            target = date.fromisoformat(d)
        except ValueError:
            return {
                "ok": False,
                "error": "day must be today, tomorrow, a weekday name, or a date as YYYY-MM-DD",
            }

    moved: list[str] = []
    if target < now.date():
        return {"ok": False, "error": "that date is in the past; ask for another day"}
    if target > now.date() + timedelta(days=14):
        return {"ok": False, "error": "callbacks can be booked up to 14 days ahead; ask for a nearer day"}
    if target == now.date() and now.hour >= WINDOWS[w][1]:
        target += timedelta(days=1)
        moved.append("that time has already passed today")
    if target.weekday() == 6:
        target += timedelta(days=1)
        moved.append("advisors do not call on Sundays")

    label = f"{target.strftime('%A')}, {target.day} {target.strftime('%B')}, {WINDOWS[w][0]}"
    return {
        "ok": True,
        "date": target.isoformat(),
        "window": w,
        "slot_label": label,
        "moved_because": moved or None,
    }


# --------------------------------------------------------------------------- storage


class LeadStore:
    """Append-only record store. One record per lead, callback, opt-out or call summary."""

    def __init__(self) -> None:
        self._url = os.getenv("UPSTASH_REDIS_REST_URL", "").rstrip("/")
        self._token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
        self._path = Path(os.getenv("LEADS_FILE", Path(__file__).parent / "data" / "leads.jsonl"))

    @property
    def backend(self) -> str:
        return "upstash" if self._url and self._token else "jsonl"

    async def save(self, kind: str, room: str, **fields: Any) -> dict[str, Any]:
        record = {
            "id": f"{kind[:2].upper()}-{uuid.uuid4().hex[:8].upper()}",
            "kind": kind,
            "created_at": datetime.now(IST).isoformat(timespec="seconds"),
            "room": room,
            **fields,
        }
        try:
            await asyncio.to_thread(self._write, record)
        except Exception:
            # Losing a lead silently is the worst outcome for a sales agent, so
            # make the failure loud in logs. The caller decides what to tell the customer.
            logger.exception("lead store write failed (backend=%s)", self.backend)
            raise
        return record

    def _redis(self, command: list[str]) -> Any:
        req = urllib.request.Request(
            self._url,
            data=json.dumps(command).encode("utf-8"),
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8")).get("result")

    def _write(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False)
        if self.backend == "upstash":
            self._redis(["LPUSH", REDIS_KEY, line])
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    async def count_call_today(self) -> int | None:
        """Count this call against today's budget and return the running total.

        Needs the shared store, because every call runs in its own process.
        Returns None when there is no shared store or it cannot be reached, in
        which case the caller lets the call go ahead.
        """
        if self.backend != "upstash":
            return None
        key = f"advisor:calls:{datetime.now(IST).date().isoformat()}"
        try:
            total = await asyncio.to_thread(self._redis, ["INCR", key])
            await asyncio.to_thread(self._redis, ["EXPIRE", key, "172800"])
            return int(total)
        except Exception:
            logger.exception("could not read the daily call counter")
            return None
