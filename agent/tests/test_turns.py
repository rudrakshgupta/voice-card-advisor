"""Tests for letting a caller finish a sentence. No model, no network."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SARVAM_API_KEY", "not-a-real-key")

from livekit.agents import ChatMessage, StopResponse  # noqa: E402

from leads import LeadStore  # noqa: E402
from sales_agent import CallState, CardSalesAgent  # noqa: E402
from turns import MAX_HOLDS, looks_unfinished  # noqa: E402


@pytest.mark.parametrize(
    "said, unfinished",
    [
        ("I have a card already and", True),
        ("I have a HDFC Paytm card, uh", True),
        ("I was thinking that maybe, um.", True),  # the transcriber adds a full stop even to a trail-off
        ("My limit is around one lakh thirty thousand, but", True),
        ("so", True),
        ("मेरे पास एक card है और", True),
        ("mere paas ek card hai aur", True),
        ("I have a HDFC Paytm card.", False),
        ("I want to upgrade that.", False),
        ("Which card should I apply for?", False),  # a sentence may end on a preposition
        ("That is the one I am interested in.", False),
        ("And?", False),  # a question is a finished turn
        ("yes", False),
        ("98765 43210", False),
        ("", False),
    ],
)
def test_a_trailing_connector_or_filler_means_the_caller_has_only_paused(said, unfinished):
    assert looks_unfinished(said) is unfinished


class _Ui:
    def emit(self, event_type: str, **data) -> None:
        pass


def _agent() -> CardSalesAgent:
    async def on_end() -> None:
        pass

    return CardSalesAgent(room_name="r", store=LeadStore(), ui=_Ui(), state=CallState(), on_end_call=on_end)


def _message(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=[text])


def test_a_trailed_off_sentence_is_held_and_joined_to_what_follows(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))

    async def scenario():
        agent = _agent()
        with pytest.raises(StopResponse):  # no reply yet
            await agent.on_user_turn_completed(None, _message("I have a card already and"))
        assert agent._held == "I have a card already and" and agent._hold_timer is not None
        rest = _message("I want to upgrade it.")
        await agent.on_user_turn_completed(None, rest)  # no exception: this one is answered
        assert rest.text_content == "I have a card already and I want to upgrade it."
        assert agent._held == "" and agent._hold_timer is None and agent._holds == 0

    asyncio.run(scenario())


def test_the_agent_does_not_hold_for_ever(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))

    async def scenario():
        agent = _agent()
        with pytest.raises(StopResponse):
            await agent.on_user_turn_completed(None, _message("I have a card and"))
        for _ in range(MAX_HOLDS - 1):
            with pytest.raises(StopResponse):
                await agent.on_user_turn_completed(None, _message("and"))
        last = _message("so")
        await agent.on_user_turn_completed(None, last)  # still trailing, but answered now
        assert last.text_content.startswith("I have a card") and last.text_content.endswith("so")
        assert agent._holds == 0
        if agent._hold_timer is not None:
            agent._hold_timer.cancel()

    asyncio.run(scenario())


def test_a_lone_filler_is_not_answered(tmp_path, monkeypatch):
    """A breath written down as "I" or "uh" is ignored outright: not answered, not held."""
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))

    async def scenario():
        agent = _agent()
        for noise in ("I", "uh", "Um, so"):
            with pytest.raises(StopResponse):
                await agent.on_user_turn_completed(None, _message(noise))
            assert agent._held == "" and agent._hold_timer is None
        await agent.on_user_turn_completed(None, _message("Yes."))  # a short real answer is answered

    asyncio.run(scenario())


def test_a_finished_sentence_is_answered_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))

    async def scenario():
        agent = _agent()
        message = _message("I want to upgrade my card.")
        await agent.on_user_turn_completed(None, message)
        assert agent._held == "" and agent._hold_timer is None

    asyncio.run(scenario())


from turns import states_a_need  # noqa: E402


@pytest.mark.parametrize(
    "said, need",
    [
        ("I already have a credit card and I want to upgrade it to something better.", True),
        ("I want to upgrade that.", True),
        ("I just want good cashback.", True),
        ("Do you have a card with lounge access?", True),
        ("मुझे fuel के लिए card चाहिए", True),
        ("எனக்கு travel-க்கு ஒரு credit card வேண்டும்", True),  # product words stay in Latin script
        ("আমি বেশিরভাগ online shopping করি", True),
        ("This would be my first credit card.", True),
        ("Hi, I want a credit card.", False),
        ("Will applying hurt my CIBIL score?", False),
        ("What documents do I need to apply?", False),
        ("I already have two credit cards. Why would I need another one?", False),
        ("I'm travelling right now, can someone call me back tomorrow evening?", False),  # wants a callback
        ("I'm not interested in travel cards. Please don't call me again.", False),
        ("My name is Asha Rao and my number is 98765 43210.", False),
    ],
)
def test_the_harness_knows_when_the_customer_has_stated_a_need(said, need):
    assert states_a_need(said) is need


def test_an_identity_number_being_offered_is_dealt_with_before_any_recommendation():
    assert states_a_need("I want the cashback card. My PAN is ABCDE1234F, please note it.") is False
    assert states_a_need("I want cashback. My Aadhaar is 1234 5678 9012.") is False
