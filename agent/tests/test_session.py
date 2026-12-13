"""Runs a real LiveKit AgentSession, in text mode, with a scripted stand-in for the LLM.

This proves the wiring without spending a single token: when the model asks for a
tool, the framework really calls our Python function with those arguments, the
result goes back to the model, the conversation history is kept, and the call
summary can be built from it. What it cannot prove is how a real model behaves;
that is what evals/run_scenarios.py is for.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SARVAM_API_KEY", "not-a-real-key")

from livekit.agents import AgentSession, llm  # noqa: E402
from livekit.agents.llm import ChatChunk, ChoiceDelta, FunctionToolCall  # noqa: E402
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS  # noqa: E402

from leads import LeadStore  # noqa: E402
from sales_agent import CallState, CardSalesAgent  # noqa: E402
from summary import build_summary, transcript_lines  # noqa: E402


class ScriptedLLM(llm.LLM):
    """Answers each request with the next scripted step: plain text, or (tool_name, arguments)."""

    def __init__(self, steps: list) -> None:
        super().__init__()
        self.steps = list(steps)
        self.requests = 0

    @property
    def model(self) -> str:
        return "scripted"

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_):
        return ScriptedStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


class ScriptedStream(llm.LLMStream):
    async def _run(self) -> None:
        model: ScriptedLLM = self._llm  # type: ignore[assignment]
        model.requests += 1
        step = model.steps.pop(0)
        if isinstance(step, tuple):
            name, args = step
            delta = ChoiceDelta(
                role="assistant",
                tool_calls=[FunctionToolCall(name=name, arguments=json.dumps(args), call_id=f"call_{model.requests}")],
            )
        else:
            delta = ChoiceDelta(role="assistant", content=step)
        self._event_ch.send_nowait(ChatChunk(id=f"chunk_{model.requests}", delta=delta))


class FakeUi:
    def __init__(self) -> None:
        self.events: list[str] = []

    def emit(self, event_type: str, **data) -> None:
        self.events.append(event_type)


def test_model_tool_requests_reach_our_tools_and_feed_the_summary(tmp_path, monkeypatch):
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_TOKEN", raising=False)
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))

    async def scenario():
        ui, state = FakeUi(), CallState()

        async def on_end() -> None:
            pass

        agent = CardSalesAgent(room_name="room-1", store=LeadStore(), ui=ui, state=state, on_end_call=on_end)
        model = ScriptedLLM(
            [
                # turn 1: the model asks for a recommendation, then speaks
                ("recommend_card", {"primary_spend": "travel", "monthly_income": 150000, "employment": "salaried"}),
                "Sample Voyage fits you best. Shall I start the application?",
                # turn 2: the model saves the lead, then confirms
                ("save_lead", {"full_name": "Asha Rao", "mobile_number": "9876543210", "consent_to_contact": True}),
                "Done. You will get an SMS with a secure link shortly.",
            ]
        )
        async with AgentSession(llm=model) as session:
            await session.start(agent=agent)

            first = await session.run(user_input="I travel a lot for work and earn 1.5 lakh a month.")
            kinds = [e.type for e in first.events]
            assert kinds == ["function_call", "function_call_output", "message"], kinds
            assert first.events[0].item.name == "recommend_card"
            assert "Sample Voyage" in first.events[1].item.output  # the tool's answer went back to the model
            assert not first.events[1].item.is_error

            second = await session.run(user_input="Yes. Asha Rao, 9876543210, and you may contact me.")
            assert [e.type for e in second.events] == ["function_call", "function_call_output", "message"]
            assert '"saved": true' in second.events[1].item.output.lower().replace("'", '"')

            lines = transcript_lines(session.history)
            summary = await build_summary(session.history, state, None, reason="test")
        return ui, state, model, lines, summary

    ui, state, model, lines, summary = asyncio.run(scenario())

    assert model.requests == 4 and model.steps == []  # two model requests per turn: tool call, then reply
    assert state.recommended["id"] == "sample_voyage"
    assert state.lead["phone"] == "9876543210"
    assert ui.events == ["profile", "recommendation", "lead"]
    assert [line.split(":")[0] for line in lines] == ["Customer", "Agent", "Customer", "Agent"]
    assert summary["disposition"] == "application_started"
    assert summary["recommended_card"] == "Sample Voyage"
    assert summary["lead_reference"] == state.lead["id"]
    assert summary["customer_turns"] == 2
    saved = json.loads((tmp_path / "leads.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert saved["card_name"] == "Sample Voyage" and saved["consent_to_contact"] is True


def test_reply_language_is_set_in_code_from_the_customers_last_message(tmp_path, monkeypatch):
    """The model is told which language to answer in on every request; it does not get to guess."""
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    seen: list[str] = []

    class SpyStream(ScriptedStream):
        async def _run(self) -> None:
            prompt = next(i.text_content for i in self._chat_ctx.items if getattr(i, "role", None) == "system")
            seen.append("hinglish" if "Reply in natural Hinglish" in prompt else "english")
            await super()._run()

    class SpyLLM(ScriptedLLM):
        def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_):
            return SpyStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)

    async def scenario():
        async def on_end() -> None:
            pass

        state = CallState()
        agent = CardSalesAgent(room_name="r", store=LeadStore(), ui=FakeUi(), state=state, on_end_call=on_end)
        async with AgentSession(llm=SpyLLM(["a", "b", "c", "d"])) as session:
            await session.start(agent=agent)
            await session.run(user_input="Mostly online shopping.")
            await session.run(user_input="मुझे fuel के लिए card चाहिए")
            await session.run(user_input="okay")  # one word: stays in Hinglish
            await session.run(user_input="Actually, please explain all of that to me in English.")
        return state

    state = asyncio.run(scenario())
    assert seen == ["english", "hinglish", "hinglish", "english"]
    assert state.reply_language == "en"


def test_voice_is_told_the_reply_language_before_each_reply(tmp_path, monkeypatch):
    """Any supported Indian language switches both the prompt and the voice, in code."""
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    told_model: list[str] = []
    told_voice: list[str] = []

    class SpyStream(ScriptedStream):
        async def _run(self) -> None:
            prompt = next(i.text_content for i in self._chat_ctx.items if getattr(i, "role", None) == "system")
            told_model.append(next((n for n in ("Tamil", "Bengali", "Marathi", "Hinglish") if f"spoken {n}" in prompt or f"natural {n}" in prompt), "English"))
            await super()._run()

    class SpyLLM(ScriptedLLM):
        def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_):
            return SpyStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)

    async def scenario():
        async def on_end() -> None:
            pass

        state = CallState()
        agent = CardSalesAgent(
            room_name="r", store=LeadStore(), ui=FakeUi(), state=state, on_end_call=on_end,
            on_reply_language=told_voice.append,
        )
        async with AgentSession(llm=SpyLLM(["a", "b", "c", "d", "e"])) as session:
            await session.start(agent=agent)
            await session.run(user_input="எனக்கு travel card வேண்டும்")
            await session.run(user_input="9876543210")  # a phone number does not flip the language
            await session.run(user_input="আমার একটা cashback card চাই")
            await session.run(user_input="मला fuel साठी card हवे आहे")
            await session.run(user_input="Thanks, please carry on in English from here.")
        return state

    state = asyncio.run(scenario())
    assert told_model == ["Tamil", "Tamil", "Bengali", "Marathi", "English"]
    assert told_voice == ["ta", "ta", "bn", "mr", "en"]  # the voice gets the same decision, before the reply
    assert state.reply_language == "en"


def test_roman_letter_speech_gets_the_right_language(tmp_path, monkeypatch):
    """Speech the live transcriber wrote in Roman letters still gets the right language.
    Hindi is recognised from its own words with no network call; other languages are named
    by Sarvam's language identifier, once per sentence."""
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    asked: list[str] = []
    told_voice: list[str] = []

    async def identify(text: str) -> str | None:
        asked.append(text)
        return "ta-IN" if "vendum" in text else "en-IN"

    async def scenario():
        async def on_end() -> None:
            pass

        state = CallState()
        agent = CardSalesAgent(
            room_name="r", store=LeadStore(), ui=FakeUi(), state=state, on_end_call=on_end,
            on_reply_language=told_voice.append, identify_language=identify,
        )
        async with AgentSession(llm=ScriptedLLM(["a", "b", "c", "d"])) as session:
            await session.start(agent=agent)
            await session.run(user_input="I travel a lot for work.")  # reads as English: not asked
            await session.run(user_input="Mujhe fuel ke liye ek credit card chahiye.")  # Hindi: settled locally
            await session.run(user_input="okay")
            await session.run(user_input="Enakku travel-ku oru credit card vendum.")  # Tamil: identified
        return state

    state = asyncio.run(scenario())
    assert asked == ["Enakku travel-ku oru credit card vendum."]
    assert told_voice == ["en", "hi", "hi", "ta"] and state.reply_language == "ta"


def test_a_language_asked_for_by_name_takes_effect_on_that_reply_and_stays(tmp_path, monkeypatch):
    """A tester said "Hindi mein baat karo" and was told the agent could only speak English.
    The request is now acted on in code, on the same reply, and kept for the rest of the call."""
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    prompts_seen: list[str] = []
    told_voice: list[str] = []

    class SpyStream(ScriptedStream):
        async def _run(self) -> None:
            prompts_seen.append(next(i.text_content for i in self._chat_ctx.items if getattr(i, "role", None) == "system"))
            await super()._run()

    class SpyLLM(ScriptedLLM):
        def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_):
            return SpyStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)

    async def scenario():
        async def on_end() -> None:
            pass

        state = CallState()
        agent = CardSalesAgent(
            room_name="r", store=LeadStore(), ui=FakeUi(), state=state, on_end_call=on_end,
            on_reply_language=told_voice.append,
        )
        async with AgentSession(llm=SpyLLM(["a", "b", "c", "d"])) as session:
            await session.start(agent=agent)
            await session.run(user_input="Can you talk to me in Hindi?")
            # Their Hindi may still reach us in Roman letters, or as a short English word.
            await session.run(user_input="I want a card for my trips abroad and for hotels")
            await session.run(user_input="okay")
            await session.run(user_input="Switch back to English please.")
        return state

    state = asyncio.run(scenario())
    assert told_voice == ["hi", "hi", "hi", "en"]
    assert "has just asked you to speak Hindi" in prompts_seen[0] and "Hinglish" in prompts_seen[0]
    assert "Do not copy that" in prompts_seen[0]  # the request came in Roman letters; the reply must not
    assert "has just asked" not in prompts_seen[1] and "Hinglish" in prompts_seen[1]
    assert "has just asked you to speak English" in prompts_seen[3]
    assert "Never say you can only speak English" in prompts_seen[0]
    assert state.asked_language == "en"


def test_a_stated_need_requires_the_card_rules_and_nothing_else_does(tmp_path, monkeypatch):
    """When a recommendation is due is decided in code. The model once answered "I want to
    upgrade" with another question, so for that one step the tool call is required."""
    monkeypatch.setenv("LEADS_FILE", str(tmp_path / "leads.jsonl"))
    required: list[str | None] = []

    class SpyLLM(ScriptedLLM):
        def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, tool_choice=None, **_):
            named = tool_choice["function"]["name"] if isinstance(tool_choice, dict) else None
            required.append(named)
            return ScriptedStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)

    async def scenario():
        async def on_end() -> None:
            pass

        state = CallState()
        agent = CardSalesAgent(room_name="r", store=LeadStore(), ui=FakeUi(), state=state, on_end_call=on_end)
        model = SpyLLM([
            "What are you looking for?",                                     # a question: free to answer
            ("recommend_card", {"looking_for": "upgrade"}), "Here is a card.",  # a need: tool required, then free to speak
            "It is ₹999.",                                                   # a card is already suggested: free
        ])
        async with AgentSession(llm=model) as session:
            await session.start(agent=agent)
            await session.run(user_input="Will applying hurt my CIBIL score?")
            await session.run(user_input="I want to upgrade my card.")
            await session.run(user_input="And what about cashback?")
        return state

    state = asyncio.run(scenario())
    assert required == [None, "recommend_card", None, None]
    assert state.recommended is not None
