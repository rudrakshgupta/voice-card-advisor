"""Tests for the tools the LLM calls, run without any model or network.

They check the guardrails that must hold no matter what the model does:
no lead without consent, no lead with a bad number, facts remembered across
tools, and that the page is told about each step.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SARVAM_API_KEY", "not-a-real-key")  # only needed to construct objects

from leads import LeadStore  # noqa: E402
from sales_agent import CallState, CardSalesAgent  # noqa: E402
from summary import disposition  # noqa: E402
from ui import redact  # noqa: E402


class FakeUi:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def emit(self, event_type: str, **data) -> None:
        self.events.append((event_type, data))

    def types(self) -> list[str]:
        return [t for t, _ in self.events]


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_TOKEN", raising=False)
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    ui, state = FakeUi(), CallState()
    ended = []

    async def on_end() -> None:
        ended.append(True)

    agent = CardSalesAgent(room_name="room-1", store=LeadStore(), ui=ui, state=state, on_end_call=on_end)
    return agent, ui, state, tmp_path / "leads.jsonl"


def run(coro):
    return asyncio.run(coro)


def stored(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_agent_exposes_exactly_the_expected_tools(call):
    agent, *_ = call
    assert sorted(t.id for t in agent.tools) == [
        "check_eligibility", "end_call", "explain_card", "recommend_card", "register_do_not_call",
        "save_lead", "schedule_callback", "search_faq",
    ]


def test_profile_is_remembered_across_tools(call):
    agent, ui, state, _ = call
    r = run(agent.recommend_card(None, primary_spend="travel", monthly_income=150000, employment="salaried"))
    assert r["recommended_card"]["name"] == "Sample Voyage"
    # Eligibility is asked with only the age; income and employment come from the earlier call.
    e = run(agent.check_eligibility(None, card="Voyage", age=34))
    assert e["status"] == "likely_eligible"
    assert state.profile == {"primary_spend": "travel", "monthly_income": 150000, "employment": "salaried", "age": 34}
    assert ui.types() == ["profile", "recommendation", "profile", "eligibility"]


def test_tools_accept_the_loose_arguments_a_real_model_sends(call):
    # Seen in the first live run: sarvam-105b-conversations fills unknown arguments with
    # the string "null" and sends numbers and booleans as text.
    agent, ui, state, _ = call
    r = run(
        agent.recommend_card(
            None, primary_spend="travel", monthly_income="150000", employment="salaried",
            fee_preference="null", travels_internationally="true", has_credit_history="null",
            age="null", credit_score="null",
        )
    )
    assert r["recommended_card"]["name"] == "Sample Voyage"
    assert set(state.profile) == {"primary_spend", "monthly_income", "employment", "travels_internationally"}
    understood = dict(ui.events)["profile"]["profile"]  # what the page is told, after cleaning
    assert understood["monthly_income"] == 150000 and understood["travels_internationally"] is True
    e = run(agent.check_eligibility(None, card="Sample Voyage", age="34", credit_score="null"))
    assert e["status"] == "likely_eligible"
    lead = run(agent.save_lead(None, full_name="Asha Rao", mobile_number="9876543210", consent_to_contact=True, card="null", city="null"))
    assert lead["saved"] is True and lead["card"] == "Sample Voyage"
    assert state.lead["city"] is None


def test_lead_is_refused_without_consent_or_with_a_bad_number(call):
    agent, ui, state, path = call
    no_consent = run(agent.save_lead(None, full_name="Asha Rao", mobile_number="9876543210", consent_to_contact=False))
    assert no_consent["saved"] is False and "Consent" in no_consent["error"]
    bad_number = run(agent.save_lead(None, full_name="Asha Rao", mobile_number="12345", consent_to_contact=True))
    assert bad_number["saved"] is False
    assert stored(path) == [] and state.lead is None and "lead" not in ui.types()


def test_lead_is_saved_with_the_recommended_card_and_masked_for_the_page(call):
    agent, ui, state, path = call
    run(agent.recommend_card(None, primary_spend="fuel", monthly_income=45000, employment="salaried"))
    r = run(agent.save_lead(None, full_name=" Asha Rao ", mobile_number="+91 98765 43210", consent_to_contact=True))
    assert r["saved"] is True and r["card"] == "Sample Drive"
    record = stored(path)[0]
    assert record["kind"] == "lead" and record["phone"] == "9876543210" and record["name"] == "Asha Rao"
    assert record["consent_to_contact"] is True and record["profile"]["primary_spend"] == "fuel"
    lead_event = dict(ui.events)["lead"]
    assert lead_event["phone_masked"] == "••••••3210"
    assert "9876543210" not in json.dumps(lead_event)  # the full number never goes to the browser
    assert disposition(state) == "application_started"


def test_callback_is_booked_and_bad_slots_are_explained(call):
    agent, ui, state, path = call
    bad = run(agent.schedule_callback(None, full_name="Ravi", mobile_number="9876543210", day="tomorrow", time_window="midnight"))
    assert bad["scheduled"] is False
    ok = run(agent.schedule_callback(None, full_name="Ravi", mobile_number="9876543210", day="tomorrow", time_window="evening"))
    assert ok["scheduled"] is True and "5 pm to 7 pm" in ok["slot"]
    assert stored(path)[0]["kind"] == "callback"
    assert disposition(state) == "callback_scheduled"


def test_do_not_call_wins_over_everything_in_the_disposition(call):
    agent, ui, state, path = call
    run(agent.recommend_card(None, primary_spend="everyday"))
    assert disposition(state) == "pitched_no_commitment"
    r = run(agent.register_do_not_call(None))
    assert r["registered"] is True and disposition(state) == "do_not_call"
    assert stored(path)[0]["kind"] == "do_not_call"


def test_faq_tool_tells_the_model_not_to_guess_when_nothing_matches(call):
    agent, *_ = call
    hit = run(agent.search_faq(None, query="can I use the card for UPI payments"))
    assert hit["found"] is True and "RuPay" in hit["answers"][0]["answer"]
    miss = run(agent.search_faq(None, query="what is the weather in Mumbai"))
    assert miss["found"] is False and "Do not guess" in miss["instruction"]


def test_phone_numbers_are_redacted_from_tool_logs():
    assert redact('{"mobile_number": "9876543210"}') == '{"mobile_number": "••••••3210"}'
    assert redact("call +91 98765 43210 now") == "call ••••••3210 now"
    assert redact("income 150000, age 34") == "income 150000, age 34"


SAMPLE_STATEMENT = Path(__file__).resolve().parents[2] / "web" / "public" / "sample-statement.csv"


def share_statement(state) -> dict:
    """What agent.py does once the customer has shared a statement and it has been read."""
    import statement

    totals = statement.summarise("sample-statement.csv", SAMPLE_STATEMENT.read_bytes())
    state.statement = totals
    return totals


def brief_in(instruction: str) -> dict:
    """The recommendation the harness hands the model inside its instruction."""
    return json.loads(instruction[instruction.index("{"):])


def test_first_recommendation_after_a_statement_is_cut_to_three_facts(call):
    # A live call on this path ran to about 70 words, because the model reads out most of what
    # a tool returns. The tool now hands it one statement fact, one benefit and one fee clause.
    agent, ui, state, _ = call
    share_statement(state)
    told = agent.after_statement()
    # The card is picked in code. The model is told to speak, not to call the tool or ask first.
    assert "do not call recommend_card" in told and "do not ask for anything first" in told
    r = brief_in(told)
    assert r["recommended_card"]["name"] == "Sample Spark" and state.profile["primary_spend"] == "online_shopping"
    assert r["say_first"] == "Your biggest spend is online shopping, about ₹11,500 a month."
    assert r["one_reason"].startswith("5% cashback") and "three sentences" in r["how_to_pitch"]
    # About ₹4,43,000 a year is above Spark's ₹1,20,000 threshold. The joining fee is still named.
    assert r["say_about_the_fee"] == (
        "It costs ₹999 plus GST to join, and at your current spending the yearly fee would be waived."
    )
    # One fee statement and one benefit reach the model, not the general wording as well.
    assert "fees" not in r and "why_it_fits" not in r
    # The page is not shortened: it still gets both benefits and the general fee wording.
    shown = [data for kind, data in ui.events if kind == "recommendation"][-1]
    assert len(shown["why_it_fits"]) == 2 and "if you spend ₹1,20,000 in a year" in shown["fees"]


def test_statement_leads_only_the_reply_that_follows_it(call):
    agent, ui, state, _ = call
    totals = share_statement(state)
    agent.after_statement()
    assert state.statement_spoken is False  # not until the reply has been said
    agent.statement_heard()
    again = run(agent.recommend_card(None, primary_spend=totals["top"], monthly_income=80000))
    assert again["unchanged"] is True and "say_first" not in again
    assert "Do not repeat" in again["instruction"]


def test_later_recommendations_keep_the_fee_for_this_customer(call):
    # After the statement, a different card can still come up. Its fee is still stated for
    # this customer's spending: about ₹4,43,000 a year clears Voyage's ₹4,00,000 threshold.
    agent, ui, state, _ = call
    share_statement(state)
    agent.after_statement()
    agent.statement_heard()
    r = run(agent.recommend_card(None, primary_spend="travel", monthly_income=150000, employment="salaried"))
    assert r["recommended_card"]["name"] == "Sample Voyage"
    assert r["say_about_the_fee"] == "It costs ₹2,999 plus GST to join, and at your current spending the yearly fee would be waived."


def test_statement_shared_after_the_pitch_confirms_the_card_without_repeating_it(call):
    agent, ui, state, _ = call
    run(agent.recommend_card(None, primary_spend="online_shopping"))  # pitched from what they said
    share_statement(state)
    r = brief_in(agent.after_statement())
    assert r["unchanged"] is True and "why_it_fits" not in r and "one_reason" not in r
    assert "online shopping" in r["say_first"] and "would be waived" in r["say_about_the_fee"]
    assert "Do not repeat the benefits" in r["instruction"]


def test_recommend_card_needs_no_spending_category(call):
    # The tool used to require one, so a customer who led with anything else was asked for it.
    agent, ui, state, _ = call
    nothing = run(agent.recommend_card(None))
    assert nothing["recommended_card"] is None and state.recommended is None
    assert "recommendation" not in ui.types()  # nothing to show on the page yet
    held = run(agent.recommend_card(None, existing_card="Paytm card", current_credit_limit="1,30,000"))
    assert held["recommended_card"] is None and state.profile["current_credit_limit"] == "1,30,000"
    # What they said about their card is remembered: only the new fact is passed now.
    r = run(agent.recommend_card(None, looking_for="upgrade"))
    assert r["recommended_card"]["name"] == "Sample Voyage" and state.recommended["id"] == "sample_voyage"
    assert "₹1,00,000" in r["eligibility_to_confirm"]
    shown = [data for kind, data in ui.events if kind == "profile"][-1]["profile"]
    assert shown["existing_card"] == "Paytm card" and shown["looking_for"] == "upgrade" and shown["current_credit_limit"] == 130000


def test_a_pitch_hands_the_model_one_reason_and_a_finished_fee_sentence(call):
    # Left to phrase a pitch from two benefits and a fee clause, the model ran to 25 seconds
    # and more. The page still shows everything.
    agent, ui, state, _ = call
    r = run(agent.recommend_card(None, primary_spend="travel", monthly_income=150000, employment="salaried"))
    assert r["one_reason"].startswith("5 Voyage Miles") and "why_it_fits" not in r and "fees" not in r
    assert r["say_about_the_fee"] == (
        "It costs ₹2,999 plus GST to join and ₹2,999 plus GST a year, "
        "and the yearly fee is waived if you spend ₹4,00,000 in a year."
    )
    assert "two short sentences" in r["how_to_pitch"] and r["only_if_asked"]["another_benefit"]
    shown = [data for kind, data in ui.events if kind == "recommendation"][-1]
    assert len(shown["why_it_fits"]) == 2 and shown["fees"].startswith("₹2,999 plus GST to join")
    # A free card says so in its own words.
    free = run(agent.recommend_card(None, looking_for="low_fee"))
    assert free["say_about_the_fee"] == "Lifetime free. No joining fee and no annual fee, ever."


def test_explaining_a_card_returns_short_sentences_for_what_was_asked(call):
    # Answering from the card sheet in its prompt, the model recited most of it (566 characters
    # once). The tool hands back one sentence per thing asked, two things at most.
    agent, ui, state, _ = call
    r = run(agent.explain_card(None, card="Voyage", about="fees, eligibility"))
    assert r["card"] == "Sample Voyage" and len(r["say"]) == 2
    assert r["say"][0] == (
        "It costs ₹2,999 plus GST to join and ₹2,999 plus GST a year, "
        "and the yearly fee is waived if you spend ₹4,00,000 in a year."
    )
    assert r["say"][1] == "You need to be 21 to 65 years old and earn ₹1,00,000 a month or more if you are salaried."
    assert "rewards" in r["can_also_explain"] and "fees" not in r["can_also_explain"]
    assert sum(len(s) for s in r["say"]) < 250
    # Loose wording is accepted, more than two topics are trimmed, and no topic means an overview.
    assert len(run(agent.explain_card(None, card="Spark", about="cost, who can get it, benefits, lounges"))["say"]) == 2
    assert run(agent.explain_card(None, card="the Sample Zero card"))["say"][0].startswith("Sample Zero: Lifetime-free")
    # Someone who said they are self-employed gets that bar, not the salaried one.
    state.merge_profile(employment="self_employed")
    assert "annual ITR" in run(agent.explain_card(None, card="Voyage", about="eligibility"))["say"][0]
    assert run(agent.explain_card(None, card="Platinum Infinite"))["status"] == "unknown_card"
