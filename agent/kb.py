"""Knowledge base: the card catalogue and the FAQ.

Two different retrieval strategies, on purpose:

* The card catalogue is small and needed on almost every turn, so it is rendered
  into the system prompt (`catalog_for_prompt`). Pitching a card then costs no
  tool round trip.
* The FAQ is the long tail, so it sits behind the `search_faq` tool. With ~40
  entries a keyword ranker (BM25) is enough; a vector database would add a
  network hop and an embedding model for no gain at this size.
"""

from __future__ import annotations

import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Everything bank-specific lives in one folder per bank (a "tenant"): its cards, its FAQ and
# its wording. TENANT picks the folder, so the same agent serves another bank by pointing it
# at another folder. Nothing else in the code names a bank.
# This module is the first to need a setting, so it loads the local env file itself.
load_dotenv(Path(__file__).parent / ".env.local")
load_dotenv(Path(__file__).parent / ".env")
TENANT = os.getenv("TENANT", "sample_bank")
KB_DIR = Path(__file__).parent / "tenants" / TENANT

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "to", "of", "in", "on", "for", "and",
    "or", "do", "does", "did", "i", "my", "me", "you", "your", "it", "its", "with", "can",
    "will", "what", "how", "when", "which", "there", "any", "this", "that", "if", "at", "by",
    "from", "as", "have", "has", "get", "about", "bank", "card", "cards", "credit",
}


@lru_cache(maxsize=1)
def load_catalog() -> dict[str, Any]:
    return json.loads((KB_DIR / "cards.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_faq() -> list[dict[str, Any]]:
    return json.loads((KB_DIR / "faq.json").read_text(encoding="utf-8"))


def all_cards() -> list[dict[str, Any]]:
    return load_catalog()["cards"]


def bank() -> dict[str, Any]:
    """The bank's name and wording: advisor name, greeting, identity rule, next-step text."""
    return load_catalog()["bank"]


def _bank_words() -> set[str]:
    return set(re.findall(r"[a-z]+", bank()["name"].lower()))


def _card_key(text: str) -> str:
    """'the Sample Spark card' -> 'spark': drop the bank's name and filler words."""
    noise = _bank_words() | {"the", "credit", "card", "cards"}
    words = [w for w in re.findall(r"[a-z0-9_+]+", text.lower()) if w not in noise]
    return re.sub(r"[^a-z0-9]", "", "".join(words))


def names_a_card(text: str) -> bool:
    """Does the text mention one of this bank's cards by name?"""
    squashed = re.sub(r"[^a-z0-9]", "", text.lower())
    return any(_card_key(c["name"]) in squashed for c in all_cards())


def resolve_card(name_or_id: str | None) -> dict[str, Any] | None:
    """Find a card from whatever the model passed: an id, a full name or just 'Voyage'."""
    needle = _card_key(name_or_id or "")
    if not needle:
        return None
    for card in all_cards():
        short = _card_key(card["name"])
        if needle == _card_key(card["id"]) or needle == short or needle in short or short in needle:
            return card
    return None


def stt_keyterms(limit: int = 10) -> list[str]:
    """Words the speech recogniser should favour: the bank, its card names, and card jargon."""
    names = [bank()["name"].split()[0]] + [_card_key(c["name"]).capitalize() for c in all_cards()]
    seen: list[str] = []
    for term in names + ["CIBIL", "cashback", "lounge", "UPI", "EMI", "annual fee"]:
        if term and term not in seen:
            seen.append(term)
    return seen[:limit]


def _inr(amount: int) -> str:
    """Format rupees with Indian digit grouping: 120000 -> ₹1,20,000."""
    s = str(int(amount))
    if len(s) <= 3:
        return f"₹{s}"
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


def catalog_for_prompt() -> str:
    """Compact, factual rendering of every card for the system prompt."""
    catalog = load_catalog()
    lines: list[str] = []
    for c in catalog["cards"]:
        e = c["eligibility"]
        if e.get("secured"):
            elig = (
                f"age {e['min_age']}+, needs a fixed deposit of at least "
                f"{_inr(e['min_fixed_deposit'])}, no income proof, no credit history needed"
            )
        else:
            # A figure the bank has not published is null in the catalogue and simply left out.
            parts = [f"age {e['min_age']}-{e['max_age']}"]
            if e.get("min_monthly_income") is not None:
                parts.append(f"monthly income {_inr(e['min_monthly_income'])}+")
            if e.get("min_annual_itr_self_employed") is not None:
                parts.append(f"self-employed: annual ITR {_inr(e['min_annual_itr_self_employed'])}+")
            if e.get("min_credit_score") is not None:
                parts.append(f"credit score {e['min_credit_score']}+")
            if e.get("new_to_credit_ok"):
                parts.append("first-time applicants considered")
            if e.get("note"):
                parts.append(e["note"])
            elig = ", ".join(parts)
        lines += [
            f"## {c['name']} (id: {c['id']}): {c['tagline']}",
            f"Best for: {', '.join(c['best_for'])}",
            f"Fees: {c['fee_note']}",
            "Rewards: " + "; ".join(c["rewards"]),
            f"Welcome benefit: {c['welcome_benefit']}",
            "Other benefits: " + "; ".join(c["other_benefits"]),
            f"Lounge access: {c['lounge_access']}",
            f"Eligibility: {elig}",
            "",
        ]
    lines.append("## Terms common to all cards")
    for key, value in catalog["common_terms"].items():
        lines.append(f"- {key.replace('_', ' ')}: {value}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- FAQ search


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    skip = _STOPWORDS | _bank_words()
    out = []
    for w in words:
        if w in skip:
            continue
        if len(w) > 3 and w.endswith("s"):  # crude plural folding: fees -> fee
            w = w[:-1]
        out.append(w)
    return out


@lru_cache(maxsize=1)
def _index() -> dict[str, Any]:
    docs = []
    for entry in load_faq():
        # Question and keywords matter more than the answer body, so repeat them.
        weighted = " ".join(
            [entry["q"]] * 3 + [" ".join(entry["keywords"])] * 3 + [entry["a"], entry["category"]]
        )
        docs.append(_tokens(weighted))
    doc_freq: dict[str, int] = {}
    for toks in docs:
        for t in set(toks):
            doc_freq[t] = doc_freq.get(t, 0) + 1
    avg_len = sum(len(d) for d in docs) / max(len(docs), 1)
    return {"docs": docs, "doc_freq": doc_freq, "avg_len": avg_len, "n": len(docs)}


def search_faq(query: str, k: int = 2, min_score: float = 2.0) -> list[dict[str, Any]]:
    """Return the top-k FAQ entries for an English query, best first (BM25)."""
    idx = _index()
    q_tokens = _tokens(query)
    if not q_tokens:
        return []
    k1, b = 1.4, 0.75
    scored: list[tuple[float, int]] = []
    for i, toks in enumerate(idx["docs"]):
        score = 0.0
        for t in set(q_tokens):
            tf = toks.count(t)
            if not tf:
                continue
            idf = math.log(1 + (idx["n"] - idx["doc_freq"][t] + 0.5) / (idx["doc_freq"][t] + 0.5))
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(toks) / idx["avg_len"]))
        # Exact multi-word keyword phrases ("balance transfer") are strong signals.
        for phrase in load_faq()[i]["keywords"]:
            if " " in phrase and phrase in query.lower():
                score += 2.0
        if score >= min_score:
            scored.append((score, i))
    scored.sort(reverse=True)
    faq = load_faq()
    return [
        {
            "id": faq[i]["id"],
            "category": faq[i]["category"],
            "question": faq[i]["q"],
            "answer": faq[i]["a"],
            "score": round(score, 2),
        }
        for score, i in scored[:k]
    ]
