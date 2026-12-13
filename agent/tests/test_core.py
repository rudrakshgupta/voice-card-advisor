"""Tests for everything that does not need a model or a network call.

Run from the agent folder:  python -m pytest -q
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kb  # noqa: E402
import leads  # noqa: E402
import rules  # noqa: E402
from rules import Profile  # noqa: E402

# --------------------------------------------------------------------------- knowledge base


def test_catalog_is_internally_consistent():
    cards = kb.all_cards()
    assert len(cards) == 5
    ids = [c["id"] for c in cards]
    assert len(set(ids)) == len(ids)
    for c in cards:
        # A card with no annual fee cannot have a waiver threshold, and vice versa.
        assert (c["annual_fee"] == 0) == (c["fee_waiver_spend"] is None), c["id"]
        assert c["rewards"] and c["fee_note"] and c["eligibility"]


def test_prompt_catalog_mentions_every_card_and_uses_indian_grouping():
    text = kb.catalog_for_prompt()
    for c in kb.all_cards():
        assert c["name"] in text
    assert "₹1,00,000" in text  # Voyage income threshold, Indian digit grouping
    assert "₹4,00,000" in text  # Voyage fee waiver spend


def test_inr_formatting():
    assert kb._inr(499) == "₹499"
    assert kb._inr(25000) == "₹25,000"
    assert kb._inr(120000) == "₹1,20,000"
    assert kb._inr(1200000) == "₹12,00,000"


def test_resolve_card_accepts_loose_names():
    assert kb.resolve_card("sample_voyage")["id"] == "sample_voyage"
    assert kb.resolve_card("Voyage")["id"] == "sample_voyage"
    assert kb.resolve_card("the Sample Spark card")["id"] == "sample_spark"
    assert kb.resolve_card("platinum") is None
    assert kb.resolve_card("") is None


FAQ_CASES = [
    ("will applying reduce my cibil score", "apply-cibil-impact"),
    ("what documents do I need to apply", "elig-documents"),
    ("I lost my card what should I do", "security-lost"),
    ("can I use the card for UPI payments", "upi-link"),
    ("how does lounge access work", "lounge-access"),
    ("are there hidden charges", "fees-hidden"),
    ("can I convert a purchase to EMI", "emi-convert"),
    ("can a student get a card without income proof", "elig-student-homemaker"),
    ("charges for international transactions abroad", "fees-forex"),
    ("how to do a balance transfer from another card", "balance-transfer"),
    ("will the bank ask for my OTP", "security-never-share"),
    ("how is the annual fee waived", "fees-annual-waiver"),
    ("I am self employed can I apply", "elig-self-employed"),
    ("what happens if I pay late", "fees-late"),
]


def test_faq_search_finds_the_right_entry():
    misses = []
    for query, expected in FAQ_CASES:
        hits = kb.search_faq(query)
        if not hits or hits[0]["id"] != expected:
            misses.append((query, expected, [h["id"] for h in hits]))
    assert not misses, misses


def test_faq_search_returns_nothing_for_off_topic_queries():
    assert kb.search_faq("what is the weather in Mumbai tomorrow") == []
    assert kb.search_faq("") == []


# --------------------------------------------------------------------------- recommendation rules


def rec(**kw):
    return rules.recommend(Profile.from_raw(**kw))


def test_recommend_by_spend_category():
    assert rec(primary_spend="travel", monthly_income=150000, employment="salaried")["recommended_card"]["id"] == "sample_voyage"
    assert rec(primary_spend="fuel", monthly_income=45000, employment="salaried")["recommended_card"]["id"] == "sample_drive"
    assert rec(primary_spend="dining_entertainment", monthly_income=60000, employment="salaried")["recommended_card"]["id"] == "sample_spark"
    assert rec(primary_spend="everyday", monthly_income=30000, employment="salaried")["recommended_card"]["id"] == "sample_zero"


def test_recommend_respects_income_and_explains_what_was_ruled_out():
    r = rec(primary_spend="travel", monthly_income=50000, employment="salaried")
    assert r["recommended_card"]["id"] == "sample_spark"  # best travel-ish card they qualify for
    assert r["ruled_out"]["name"] == "Sample Voyage"


def test_recommend_no_fee_preference_wins_over_category():
    r = rec(primary_spend="online_shopping", monthly_income=80000, employment="salaried", fee_preference="no_fee")
    assert r["recommended_card"]["id"] == "sample_zero"


def test_recommend_secured_card_for_no_income_or_low_score():
    assert rec(employment="student")["recommended_card"]["id"] == "sample_secure"
    assert rec(employment="homemaker", primary_spend="groceries_bills")["recommended_card"]["id"] == "sample_secure"
    assert rec(primary_spend="travel", monthly_income=200000, employment="salaried", credit_score=610)["recommended_card"]["id"] == "sample_secure"


def test_recommend_with_nothing_known_asks_instead_of_pitching_a_default():
    # A default card pitched to someone we know nothing about is not a recommendation.
    r = rec()
    assert r["recommended_card"] is None and "one open question" in r["ask_first"]
    # Age or being salaried says nothing about what they need.
    assert rec(age=30, employment="salaried")["recommended_card"] is None


def test_one_fact_of_any_kind_is_enough_to_recommend():
    assert rec(primary_spend="fuel")["recommended_card"]["id"] == "sample_drive"
    assert rec(looking_for="cashback")["recommended_card"]["id"] == "sample_zero"
    assert rec(looking_for="travel_benefits")["recommended_card"]["id"] == "sample_voyage"
    assert rec(looking_for="first_card")["recommended_card"]["id"] == "sample_zero"
    assert rec(looking_for="low_fee")["recommended_card"]["id"] == "sample_zero"
    assert rec(monthly_income=45000, employment="salaried")["recommended_card"] is not None
    # Loose wording from the model is accepted.
    assert rec(looking_for="lounge access")["recommended_card"]["id"] == "sample_voyage"
    assert rec(looking_for="Premium")["recommended_card"]["id"] == "sample_voyage"


def test_a_card_they_hold_is_a_starting_point_not_a_recommendation():
    # From a real call: the customer opened with the card they hold, and the agent kept asking
    # where they spend. Holding a card says where they are, so the next step is to ask where to.
    r = rec(existing_card="Paytm card", current_credit_limit=130000)
    assert r["recommended_card"] is None
    assert "a step up from that card, or a second card" in r["ask_first"]


def test_an_upgrade_is_a_step_up_and_says_what_it_takes():
    r = rec(looking_for="upgrade", existing_card="Paytm card", current_credit_limit=130000)
    assert r["recommended_card"]["id"] == "sample_voyage"  # the premium card, with no spending category given
    # Income is unknown and this card has an income bar: say it, and ask.
    assert "₹1,00,000" in r["eligibility_to_confirm"]
    assert "monthly income" in r["worth_asking_next"]
    assert "the card they hold now" in r["how_to_pitch"]
    # With an income that rules the premium card out, the upgrade is the next tier down, not entry level.
    r = rec(looking_for="upgrade", existing_card="Paytm card", monthly_income=60000, employment="salaried")
    assert r["recommended_card"]["id"] == "sample_spark" and "eligibility_to_confirm" not in r
    assert r["ruled_out"]["name"] == "Sample Voyage"


def test_an_upgrade_never_steps_down_from_a_card_in_the_catalogue():
    r = rec(looking_for="upgrade", existing_card="Sample Spark")
    assert r["recommended_card"]["id"] == "sample_voyage"
    top = rec(looking_for="upgrade", existing_card="Sample Voyage")
    assert top["recommended_card"] is None and "highest card here" in top["message"]
    # A second card is never the one they already hold.
    assert rec(primary_spend="online_shopping", existing_card="Sample Spark")["recommended_card"]["id"] != "sample_spark"


def test_holding_a_card_counts_as_a_credit_history():
    assert rules._has_history(Profile.from_raw(existing_card="any card")) is True
    assert rules._has_history(Profile.from_raw(looking_for="first_card")) is False
    assert rules._has_history(Profile.from_raw(existing_card="any card", has_credit_history=False)) is False  # what they said wins


def test_only_one_thing_is_suggested_to_ask_next():
    # A list of gaps turned the call into a questionnaire. Income first: it decides eligibility.
    assert "monthly income" in rec(primary_spend="fuel")["worth_asking_next"]
    assert "salaried or self-employed" in rec(primary_spend="fuel", monthly_income=40000)["worth_asking_next"]
    assert "worth_asking_next" not in rec(primary_spend="fuel", monthly_income=40000, employment="salaried")


def test_recommend_tolerates_loose_model_arguments():
    r = rec(primary_spend="Online Shopping", monthly_income="85,000", employment="Salaried", fee_preference="ok")
    assert r["recommended_card"]["id"] == "sample_spark"
    r = rec(primary_spend="petrol", monthly_income="40000", employment="job")
    assert r["recommended_card"]["id"] == "sample_drive"


def test_self_employed_uses_annual_itr_threshold():
    # 90,000 a month is 10.8 lakh a year: under Voyage's 12 lakh ITR requirement.
    r = rec(primary_spend="travel", monthly_income=90000, employment="self_employed")
    assert r["recommended_card"]["id"] != "sample_voyage"
    r = rec(primary_spend="travel", monthly_income=110000, employment="self_employed")
    assert r["recommended_card"]["id"] == "sample_voyage"


def test_eligibility_statuses():
    ok = rules.check_eligibility("Voyage", Profile.from_raw(age=34, monthly_income=150000, employment="salaried"))
    assert ok["status"] == "likely_eligible" and "subject to verification" in ok["note"]

    low = rules.check_eligibility("Voyage", Profile.from_raw(age=34, monthly_income=60000, employment="salaried"))
    assert low["status"] == "not_eligible"
    assert low["suggest_instead"]["id"] != "sample_voyage"

    partial = rules.check_eligibility("Spark", Profile.from_raw(monthly_income=60000))
    assert partial["status"] == "need_more_info"
    assert "age" in partial["ask_customer_for"]

    young = rules.check_eligibility("Zero", Profile.from_raw(age=19, monthly_income=30000, employment="salaried"))
    assert young["status"] == "not_eligible"
    assert young["suggest_instead"]["id"] == "sample_secure"

    assert rules.check_eligibility("Platinum", Profile())["status"] == "unknown_card"


# --------------------------------------------------------------------------- leads


def test_phone_normalisation():
    n = leads.normalize_indian_mobile
    assert n("9876543210") == "9876543210"
    assert n("98765 43210") == "9876543210"
    assert n("+91-98765-43210") == "9876543210"
    assert n("09876543210") == "9876543210"
    assert n("919876543210") == "9876543210"
    assert n("nine eight seven six five four three two one zero") == "9876543210"
    assert n("९८७६५४३२१०") == "9876543210"
    assert n("12345") is None
    assert n("5876543210") is None  # Indian mobiles start with 6-9
    assert n("98765432101") is None
    assert n(None) is None


def test_phone_masking_and_readback():
    assert leads.mask_phone("9876543210") == "••••••3210"
    assert leads.speakable_phone("9876543210") == "9 8 7 6 5, 4 3 2 1 0"


def test_callback_slots():
    wed_11am = datetime(2026, 12, 16, 11, 0, tzinfo=leads.IST)  # a Wednesday
    r = leads.resolve_callback_slot("tomorrow", "evening", now=wed_11am)
    assert r["ok"] and r["date"] == "2026-12-17" and "Thursday" in r["slot_label"]

    # Morning has already passed at 1 pm, so "today morning" moves to tomorrow.
    wed_1pm = wed_11am.replace(hour=13)
    r = leads.resolve_callback_slot("today", "morning", now=wed_1pm)
    assert r["date"] == "2026-12-17" and r["moved_because"]

    # Saturday asking for tomorrow lands on Sunday, which moves to Monday.
    sat = datetime(2026, 12, 19, 11, 0, tzinfo=leads.IST)
    r = leads.resolve_callback_slot("tomorrow", "afternoon", now=sat)
    assert r["date"] == "2026-12-21" and "Sundays" in r["moved_because"][0]

    r = leads.resolve_callback_slot("friday", "morning", now=wed_11am)
    assert r["date"] == "2026-12-18"

    # Hindi words the speech-to-text may pass through.
    r = leads.resolve_callback_slot("kal", "shaam", now=wed_11am)
    assert r["ok"] and r["window"] == "evening"

    assert not leads.resolve_callback_slot("tomorrow", "midnight", now=wed_11am)["ok"]
    assert not leads.resolve_callback_slot("someday", "morning", now=wed_11am)["ok"]
    assert not leads.resolve_callback_slot("2027-06-01", "morning", now=wed_11am)["ok"]


def test_lead_store_writes_jsonl(tmp_path, monkeypatch):
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_TOKEN", raising=False)
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    store = leads.LeadStore()
    assert store.backend == "jsonl"
    record = asyncio.run(store.save("lead", "room-1", name="Asha", phone="9876543210", card="sample_zero"))
    assert record["id"].startswith("LE-")
    saved = json.loads((tmp_path / "leads.jsonl").read_text(encoding="utf-8").strip())
    assert saved["name"] == "Asha" and saved["kind"] == "lead" and saved["room"] == "room-1"


# --------------------------------------------------------------------------- call summary


def test_summary_parser_repairs_the_almost_json_a_real_model_wrote():
    from summary import _parse_json

    # Verbatim shape of what sarvam-105b returned on the first live call: sentence values unquoted.
    raw = """{
  "interest_level": "high",
  "customer_needs": The customer wants a card with travel benefits such as miles and lounge visits.
  "objections": [
    "The annual fee is too high",
    "Will applying hurt my CIBIL score?"
  ],
  "next_step": The team should follow up once the customer completes the application.
  "summary": The customer travels for work and agreed to start the application. The agent saved the details.
  "language": "English"
}"""
    notes = _parse_json(raw)
    assert notes["interest_level"] == "high" and notes["language"] == "English"
    assert notes["customer_needs"].startswith("The customer wants a card")
    assert notes["objections"] == ["The annual fee is too high", "Will applying hurt my CIBIL score?"]
    assert notes["summary"].endswith("The agent saved the details.")

    # Valid JSON still takes the normal path.
    assert _parse_json('noise {"interest_level": "low", "objections": []} trailing')["interest_level"] == "low"


def test_fee_line_cannot_be_read_as_waiving_the_joining_fee():
    # A live call once said "both fees are waived". Only the yearly fee is waived by spending.
    fees = rec(primary_spend="travel", monthly_income=150000, employment="salaried")["fees"]
    assert fees.startswith("₹2,999 plus GST to join, then ₹2,999 plus GST a year")
    assert "the yearly fee is waived if you spend ₹4,00,000" in fees
    # A lifetime-free card has no waiver to explain.
    free = rec(primary_spend="everyday", monthly_income=30000, employment="salaried")["fees"]
    assert "Lifetime free" in free and "waived" not in free


def test_fee_for_a_customer_whose_yearly_spend_is_known_from_a_statement():
    card = {"joining_fee": 1000, "annual_fee": 1000, "fee_waiver_spend": 100000, "fee_note": ""}
    above = rules.fee_for_spender(card, 443000)
    assert above == "It costs ₹1,000 plus GST to join, and at your current spending the yearly fee would be waived."
    below = rules.fee_for_spender(card, 60000)
    assert "₹1,000 plus GST to join and ₹1,000 plus GST a year" in below
    assert "below the ₹1,00,000 a year" in below and "would be waived" not in below
    # Either way the joining fee is stated as payable, never as waived.
    for line in (above, below):
        assert line.startswith("It costs ₹1,000 plus GST to join")
    # Without a yearly spend, or for a card with no waiver or no fee, the general wording is used.
    assert rules.fee_for_spender(card, None) == rules.fee_sentence(card)
    free = {"joining_fee": 0, "annual_fee": 0, "fee_waiver_spend": None, "fee_note": "lifetime free"}
    assert rules.fee_for_spender(free, 443000) == "lifetime free."


def test_the_spoken_fee_sentence_names_both_fees_and_only_waives_the_yearly_one():
    card = {"joining_fee": 1000, "annual_fee": 1000, "fee_waiver_spend": 100000, "fee_note": ""}
    assert rules.fee_sentence(card) == (
        "It costs ₹1,000 plus GST to join and ₹1,000 plus GST a year, "
        "and the yearly fee is waived if you spend ₹1,00,000 in a year."
    )
    no_waiver = dict(card, fee_waiver_spend=None)
    assert rules.fee_sentence(no_waiver) == "It costs ₹1,000 plus GST to join and ₹1,000 plus GST a year."
