"""The sales agent: instructions plus the tools the LLM can call.

"Agent" here means: the model (which only reads text and writes text or a tool
request) plus everything around it that lets it do a job: these tools, the
knowledge they read, the rules they apply, the state kept across turns, and the
guardrails inside each tool. The LLM decides *when* to call a tool and with
what arguments; the tool decides *what is true*.

Each tool maps to a system a bank would already have:

    recommend_card       -> product / next-best-offer engine
    check_eligibility    -> credit policy rules
    search_faq           -> product knowledge base
    save_lead            -> CRM lead creation
    schedule_callback    -> advisor calendar / dialler queue
    register_do_not_call -> consent and do-not-call registry
    end_call             -> telephony hang-up
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import math
import os
from collections.abc import Awaitable, Callable
from typing import Any

import numpy as np
from livekit.agents import Agent, ChatMessage, ModelSettings, RunContext, StopResponse, function_tool, stt

import kb
import rules
from echo import EchoGuard, is_stop_word
from leads import LeadStore, mask_phone, normalize_indian_mobile, resolve_callback_slot, speakable_phone
from prompts import (
    build_instructions,
    has_indian_script,
    looks_like_roman_hindi,
    needs_identification,
    reply_language_for,
    requested_language,
)
from rules import Profile
from turns import HOLD_SECONDS, MAX_HOLDS, looks_unfinished, only_noise, states_a_need
from ui import UiChannel

logger = logging.getLogger("advisor.agent")

# Logs every echo decision with the words heard. For local testing only: it writes transcripts.
_ECHO_DEBUG = os.getenv("ECHO_DEBUG") == "1"

# Where LiveKit Agents (1.9) keeps the agent's instructions inside the chat context.
_INSTRUCTIONS_ITEM_ID = "lk.agent_task.instructions"

# Models differ in how they fill arguments they do not know. Sarvam 105B sends the
# string "null" (and numbers and booleans as strings) rather than leaving them out.
# So optional numbers and yes/no values accept text as well, and are cleaned here before use.
_EMPTY = {"", "null", "none", "unknown", "n/a", "na", "nil", "undefined", "not provided"}


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return None if value.lower() in _EMPTY else value
    return value


_STATEMENT_PITCH = (
    "Say exactly three sentences, in the customer's language: first say_first; then the card "
    "name with one_reason, keeping its figures but naming at most three examples from any "
    "list in it; then say_about_the_fee. Finish with a question of at most six words. Nothing "
    "else: the page already shows the full breakdown and the card's other benefits."
)
_STATEMENT_SAME_CARD = (
    "Same card as before, and their statement supports it. Say exactly two sentences, in the "
    "customer's language: say_first, adding that this is why the card suits them; then "
    "say_about_the_fee. Finish with a question of at most six words. Do not repeat the benefits."
)


def _statement_headline(statement: dict[str, Any]) -> str:
    """The one statement fact worth saying aloud: the biggest named category and its monthly amount."""
    categories = statement["categories"]
    top = next((c for c in categories if c["key"] == statement.get("top")), categories[0])
    return f"Your biggest spend is {top['label'].lower()}, about {kb._inr(top['monthly'])} a month."


class CallState:
    """What this call has established so far. Read by the tools and by the call summary."""

    def __init__(self) -> None:
        self.profile: dict[str, Any] = {}
        self.recommended: dict[str, Any] | None = None
        self.lead: dict[str, Any] | None = None
        self.callback: dict[str, Any] | None = None
        self.do_not_call = False
        self.language: str | None = None  # language code reported by speech-to-text
        self.reply_language = "en"  # language the agent answers in: a code from prompts.LANGUAGES
        self.asked_language: str | None = None  # a language the customer asked for by name, until they change it
        self.statement: dict[str, Any] | None = None  # spending totals from a statement the customer shared
        self.statement_spoken = False  # whether the agent has told the customer what that statement showed

    def merge_profile(self, **fields: Any) -> Profile:
        """Remember every fact the customer gives, so later tools need not be told again."""
        self.profile.update({k: _clean(v) for k, v in fields.items() if _clean(v) is not None})
        return Profile.from_raw(**self.profile)


class CardSalesAgent(Agent):
    def __init__(
        self,
        *,
        room_name: str,
        store: LeadStore,
        ui: UiChannel,
        state: CallState,
        on_end_call: Callable[[], Awaitable[None]],
        on_reply_language: Callable[[str], None] | None = None,
        identify_language: Callable[[str], Awaitable[str | None]] | None = None,
    ) -> None:
        super().__init__(instructions=build_instructions())
        self._room_name = room_name
        self._store = store
        self._ui = ui
        self._state = state
        self._on_end_call = on_end_call
        self._on_reply_language = on_reply_language  # lets the harness switch the voice to match
        self._identify_language = identify_language  # Sarvam's language identifier, for Roman-letter text
        self._identified: dict[str, str | None] = {}  # its answers in this call, so no text is asked twice
        self._held = ""  # words the caller said before trailing off, kept until they finish
        self._holds = 0
        self._hold_timer: asyncio.Task[None] | None = None
        self._echo = EchoGuard()  # the agent's own voice coming back through a phone's speaker

    # ------------------------------------------------------------------ hearing the caller, not the agent's echo

    async def on_enter(self) -> None:
        self.session.on("agent_state_changed", self._on_agent_state)

    def _on_agent_state(self, ev) -> None:
        if _ECHO_DEBUG:
            logger.info("echo check: agent %s -> %s", ev.old_state, ev.new_state)
        self._echo.agent_speaking(ev.new_state == "speaking")

    async def tts_node(self, text, model_settings):
        """Voice only: keeps a copy of what the agent says, to recognise it if it comes back."""
        self._echo.reply_started()

        async def spoken():
            async for chunk in text:
                if isinstance(chunk, str):
                    self._echo.agent_said(chunk)
                yield chunk

        async for frame in Agent.default.tts_node(self, spoken(), model_settings):
            yield frame

    async def stt_node(self, audio, model_settings):
        """Voice only: what speech-to-text heard, with the agent's own echo taken out (see echo.py)."""

        async def measured():
            async for frame in audio:
                samples = np.frombuffer(frame.data, dtype=np.int16)
                if samples.size:
                    rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
                    self._echo.heard_level(20 * math.log10(rms / 32768 + 1e-9))
                yield frame

        async for ev in Agent.default.stt_node(self, measured(), model_settings):
            if isinstance(ev, stt.SpeechEvent):
                ev = self._screen(ev)
                if ev is None:
                    continue
            yield ev

    def _screen(self, ev: stt.SpeechEvent) -> stt.SpeechEvent | None:
        kind = ev.type
        if kind == stt.SpeechEventType.START_OF_SPEECH:
            self._echo.utterance_started()
            return ev
        if kind == stt.SpeechEventType.END_OF_SPEECH:
            self._echo.utterance_ended()
            return ev
        if not ev.alternatives or kind not in (
            stt.SpeechEventType.INTERIM_TRANSCRIPT,
            stt.SpeechEventType.PREFLIGHT_TRANSCRIPT,
            stt.SpeechEventType.FINAL_TRANSCRIPT,
        ):
            return ev
        heard = ev.alternatives[0].text or ""
        final = kind == stt.SpeechEventType.FINAL_TRANSCRIPT
        if _ECHO_DEBUG and (final or self._echo.speaking):
            logger.info("echo check %s: %s", kind.value, self._echo.explain(heard, final=final))
        kept = self._echo.screen(heard, final=final)
        if self._echo.speaking and kept and is_stop_word(kept):
            # "Stop" or "ruko" on its own: one word is not enough to interrupt otherwise.
            try:
                self.session.interrupt()
            except Exception:
                pass
        if kept == heard:
            return ev
        if kind == stt.SpeechEventType.FINAL_TRANSCRIPT:
            logger.info(
                "ignored the agent's own voice coming back (%d words heard, %d kept)",
                len(heard.split()), len(kept.split()),
            )
        if not kept:
            return None
        first = dataclasses.replace(ev.alternatives[0], text=kept)
        return dataclasses.replace(ev, alternatives=[first, *ev.alternatives[1:]])

    # ------------------------------------------------------------------ letting the caller finish

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        """Voice only: LiveKit runs this when it thinks the caller has finished a turn.

        If the words so far end on "and", "uh" or the like, the caller has paused, not finished.
        The reply is held back and the words are kept. When the caller goes on, both parts are
        answered as one message; if they say nothing more, what they said is answered anyway.
        """
        text = (new_message.text_content or "").strip()
        if self._hold_timer is not None:
            self._hold_timer.cancel()
            self._hold_timer = None
        if self._held:
            text = f"{self._held} {text}".strip()
            new_message.content = [text]
            self._held = ""
        if only_noise(text):
            # "I", "uh", "the": a breath or a cough written down as a word. Answering these made
            # the agent carry on with a script of its own, so they are not answered at all.
            logger.info("ignored a turn of only filler words")
            raise StopResponse()
        if looks_unfinished(text) and self._holds < MAX_HOLDS:
            self._holds += 1
            self._held = text
            self._hold_timer = asyncio.create_task(self._answer_after_hold())
            raise StopResponse()
        self._holds = 0

    async def _answer_after_hold(self) -> None:
        await asyncio.sleep(HOLD_SECONDS)
        text, self._held, self._holds, self._hold_timer = self._held, "", 0, None
        if text:
            logger.info("caller did not continue; answering what was said")
            self.session.generate_reply(user_input=text)

    # ------------------------------------------------------------------ language

    async def llm_node(self, chat_ctx, tools, model_settings):
        """LiveKit runs this before every LLM request, in voice and in text mode.

        The reply language is chosen here, in code, from the customer's last message, and the
        system prompt for this one request is rewritten to state it as a fact. The framework
        keeps the prompt as the chat item with the id below.
        """
        last_said = next(
            (i.text_content or "" for i in reversed(chat_ctx.items)
             if getattr(i, "type", None) == "message" and i.role == "user"),
            "",
        )
        asked_now = requested_language(last_said)  # "Hindi mein baat karo": switch on this very reply
        if asked_now:
            self._state.asked_language = asked_now
        identified = None
        if (
            self._identify_language is not None
            and not asked_now
            and needs_identification(last_said)
            and not looks_like_roman_hindi(last_said)  # Hindi is settled locally, without the wait
        ):
            # Roman letters that do not read as English: ask what language it is. Asked once
            # per sentence; the framework can run this step twice for the same one.
            if last_said not in self._identified:
                self._identified[last_said] = await self._identify_language(last_said)
            identified = self._identified[last_said]
        language = reply_language_for(
            last_said, self._state.reply_language, self._state.language, identified, self._state.asked_language
        )
        if self._state.asked_language and language != self._state.asked_language and has_indian_script(last_said):
            self._state.asked_language = language  # they have moved to another language themselves
        self._state.reply_language = language
        if self._on_reply_language is not None:
            self._on_reply_language(language)  # before the reply is generated, so it is spoken in this voice
        index = chat_ctx.index_by_id(_INSTRUCTIONS_ITEM_ID)
        if index is not None:
            chat_ctx.items[index] = ChatMessage(
                id=_INSTRUCTIONS_ITEM_ID,
                role="system",
                content=[
                    build_instructions(
                        reply_language=language,
                        # their words came in Roman letters though the reply must not
                        roman_input=language != "en" and not has_indian_script(last_said),
                        just_asked=asked_now is not None,
                    )
                ],
            )
        # When a recommendation is due is decided here, not left to the model: the customer has
        # just stated a need, no card has been suggested yet, and they are not asking about a
        # card by name. For this one step the model must call the card rules.
        newest = chat_ctx.items[-1] if chat_ctx.items else None
        answering_the_customer = getattr(newest, "type", None) == "message" and getattr(newest, "role", None) == "user"
        if (
            answering_the_customer
            and self._state.recommended is None
            and states_a_need(last_said)
            and not kb.names_a_card(last_said)
        ):
            model_settings = ModelSettings(tool_choice={"type": "function", "function": {"name": "recommend_card"}})
        async for chunk in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
            yield chunk

    # ------------------------------------------------------------------ pitching

    @function_tool()
    async def recommend_card(
        self,
        context: RunContext,
        primary_spend: str | None = None,
        looking_for: str | None = None,
        existing_card: str | None = None,
        current_credit_limit: int | str | None = None,
        monthly_income: int | str | None = None,
        employment: str | None = None,
        fee_preference: str | None = None,
        travels_internationally: bool | str | None = None,
        has_credit_history: bool | str | None = None,
        age: int | str | None = None,
        credit_score: int | str | None = None,
    ) -> dict[str, Any]:
        """Pick the best card for this customer from whatever you know about them. No single
        fact is required. Call it as soon as you know anything useful: what they spend on, what
        they want from a card, a card they already hold, or their income. Call it again
        whenever you learn something new. Leave out every argument you do not know.

        Args:
            primary_spend: Where they spend most, if they said. One of: online_shopping, fuel,
                travel, dining_entertainment, groceries_bills, everyday.
            looking_for: What they want from a card, if they said. One of: upgrade (a better
                card than the one they hold, or a higher limit), cashback, rewards (points or
                miles), travel_benefits (lounges, low forex), fuel_savings, low_fee, first_card.
            existing_card: A credit card they already hold, in their own words.
            current_credit_limit: The limit on that card in rupees, as a plain number.
            monthly_income: Monthly income in rupees as a plain number, for example 60000.
            employment: One of: salaried, self_employed, student, homemaker, retired, other.
            fee_preference: no_fee if they want no annual fee, ok_if_value if a fee is fine
                when the benefits cover it, premium_ok if they want premium benefits.
            travels_internationally: "true" if they travel or spend abroad, "false" if not.
            has_credit_history: "false" if they have never had a loan or credit card.
            age: Age in years, as a plain number.
            credit_score: CIBIL or credit score as a plain number, if they mention it.
        """
        return self._recommend(
            primary_spend=primary_spend,
            looking_for=looking_for,
            existing_card=existing_card,
            current_credit_limit=current_credit_limit,
            monthly_income=monthly_income,
            employment=employment,
            fee_preference=fee_preference,
            travels_internationally=travels_internationally,
            has_credit_history=has_credit_history,
            age=age,
            credit_score=credit_score,
        )

    def _recommend(self, *, statement_reply_starts_here: bool = True, **facts: Any) -> dict[str, Any]:
        """Run the card rules and return the result the way the model should hear it.

        Used by the recommend_card tool, and by after_statement() when the harness picks the
        card itself. statement_reply_starts_here is False only for the latter, which marks the
        statement as spoken once the reply has actually been said.
        """
        profile = self._state.merge_profile(**facts)
        result = rules.recommend(profile)
        if result.get("ask_first"):
            # Nothing is known yet, so there is nothing to pitch and nothing to show on the page.
            self._ui.emit("profile", profile=profile.known())
            return result
        previous = self._state.recommended
        self._state.recommended = result.get("recommended_card")
        self._ui.emit("profile", profile=profile.known())
        self._ui.emit("recommendation", **result)  # the page shows both benefits and the general fee wording
        chosen = kb.resolve_card((self._state.recommended or {}).get("id"))
        if not chosen:
            return result  # no card fits, or they already hold the top one: the result says what to tell them
        # The model gets less than the page. It reads out most of what a tool returns, so it is
        # handed one reason and the fee as a finished sentence. With a shared statement the yearly
        # spend is known, and the fee sentence says whether this customer would have it waived.
        statement = self._state.statement
        fee = rules.fee_for_spender(chosen, statement.get("annual_spend")) if statement else rules.fee_sentence(chosen)
        reasons = result["why_it_fits"]
        held_back = dict(result.get("only_if_asked") or {})
        if len(reasons) > 1:
            held_back["another_benefit"] = reasons[1]
        brief = {
            "recommended_card": result["recommended_card"],
            "one_reason": reasons[0],
            "say_about_the_fee": fee,
            "how_to_pitch": result["how_to_pitch"],
            **{k: v for k, v in result.items()
               if k not in ("recommended_card", "why_it_fits", "fees", "how_to_pitch", "only_if_asked")},
            "only_if_asked": held_back,
        }
        same_card = bool(previous and self._state.recommended and previous["id"] == self._state.recommended["id"])
        if chosen and statement and not self._state.statement_spoken:
            # First reply after a statement. The page already shows the breakdown and the card,
            # so the spoken reply is cut to three facts, two of them as ready sentences. The
            # model reads out most of what a tool returns: the first live call on this path
            # ran to about 80 words.
            if statement_reply_starts_here:
                self._state.statement_spoken = True
            say_first = _statement_headline(statement)
            if same_card:
                return {
                    "recommended_card": self._state.recommended,
                    "unchanged": True,
                    "say_first": say_first,
                    "say_about_the_fee": fee,
                    "instruction": _STATEMENT_SAME_CARD,
                }
            return {"recommended_card": brief["recommended_card"], "say_first": say_first, **brief, "how_to_pitch": _STATEMENT_PITCH}
        if same_card:
            # The new facts did not change the answer: stop the model from pitching it all again.
            return {
                "recommended_card": self._state.recommended,
                "unchanged": True,
                "instruction": "Same card as before, and you have already pitched it. Do not repeat "
                "the benefits or the fee. Acknowledge in a few words and move the conversation forward.",
            }
        return brief

    # ------------------------------------------------------------------ a shared statement

    def after_statement(self) -> str:
        """The instruction for the one reply that follows a statement being read.

        Called by the harness once state.statement is set. The card is picked here, in code,
        and the model is only asked to say it. Asking the model to call recommend_card itself
        was not reliable: in a scripted run, mid-way through its questions, it asked for the
        customer's income again and never mentioned the statement.
        """
        statement = self._state.statement or {}
        self._state.statement_spoken = False
        brief = self._recommend(statement_reply_starts_here=False, primary_spend=statement.get("top"))
        opening = "The customer has just shared a statement on the page and agreed that you may read it. "
        if not brief.get("recommended_card"):
            return opening + (
                "No card fits their profile right now. Say that in one sentence and offer a "
                "callback from an advisor."
            )
        return opening + (
            "The bank's rules have already picked the card from it, so do not call recommend_card "
            "for this reply and do not ask for anything first. Speak now, exactly as how_to_pitch "
            "or instruction in this result says: " + json.dumps(brief, ensure_ascii=False)
        )

    def statement_heard(self) -> None:
        """The reply about the statement has been said; later recommendations go back to normal."""
        self._state.statement_spoken = True

    @function_tool()
    async def check_eligibility(
        self,
        context: RunContext,
        card: str,
        age: int | str | None = None,
        monthly_income: int | str | None = None,
        employment: str | None = None,
        credit_score: int | str | None = None,
        has_credit_history: bool | str | None = None,
    ) -> dict[str, Any]:
        """Check whether the customer is likely to qualify for a specific card. Use it when
        they ask if they are eligible or will be approved. The result is indicative only.
        Only card is required. Leave out every argument you do not know yet.

        Args:
            card: The card's name, as given by recommend_card or as the customer said it.
            age: Age in years, as a plain number.
            monthly_income: Monthly income in rupees as a plain number.
            employment: One of: salaried, self_employed, student, homemaker, retired, other.
            credit_score: CIBIL or credit score as a plain number, if known.
            has_credit_history: "false" if they have never had a loan or credit card.
        """
        profile = self._state.merge_profile(
            age=age,
            monthly_income=monthly_income,
            employment=employment,
            credit_score=credit_score,
            has_credit_history=has_credit_history,
        )
        result = rules.check_eligibility(card, profile)
        self._ui.emit("profile", profile=profile.known())
        self._ui.emit("eligibility", **result)
        return result

    @function_tool()
    async def explain_card(self, context: RunContext, card: str, about: str | None = None) -> dict[str, Any]:
        """Get the facts about one of this bank's cards as short sentences ready to say. Call it
        whenever the customer asks about one of these cards by name, or asks what a card costs,
        who can get it, or what it gives. Say what it returns instead of reading from the card
        details yourself. Never call it for a card the customer holds from elsewhere.

        Args:
            card: The card's name, as the customer said it or as recommend_card gave it.
            about: What they asked about. One or two of: fees, eligibility, rewards, lounge,
                welcome, overview. Separate two with a comma, for example "fees, eligibility".
        """
        result = rules.explain(card, about, Profile.from_raw(**self._state.profile))
        return result

    # ------------------------------------------------------------------ knowledge base

    @function_tool()
    async def search_faq(self, context: RunContext, query: str) -> dict[str, Any]:
        """Look up the bank's credit card FAQ: documents, application steps, charges,
        credit score, UPI, EMI, billing, security, lost cards, closing a card and similar.
        Use it for any question the card details do not answer.

        Args:
            query: The customer's question in a few plain English words. Translate it to
                English first if they asked in another language: the knowledge base is in English.
        """
        hits = kb.search_faq(query)
        self._ui.emit("faq", query=query, matches=[h["question"] for h in hits])
        if not hits:
            return {
                "found": False,
                "instruction": "The knowledge base has no answer. Say you do not have that "
                "information and offer a callback from an advisor. Do not guess.",
            }
        return {
            "found": True,
            "answers": [{"question": h["question"], "answer": h["answer"]} for h in hits],
            # Without a brief the model reads the whole entry aloud, which runs long, and longer
            # still in Indian scripts.
            "how_to_answer": "Answer only what the customer asked, in at most two short sentences. "
            "Leave out the rest of the entry unless they ask for more.",
        }

    # ------------------------------------------------------------------ closing

    @function_tool()
    async def save_lead(
        self,
        context: RunContext,
        full_name: str,
        mobile_number: str,
        consent_to_contact: bool,
        card: str | None = None,
        city: str | None = None,
    ) -> dict[str, Any]:
        """Start a credit card application for the customer. Call it only after you have read
        the mobile number back and the customer has clearly agreed to be contacted.

        Args:
            full_name: The customer's full name.
            mobile_number: Their 10-digit Indian mobile number, digits only.
            consent_to_contact: True only if the customer said yes to being contacted on this
                number about this application.
            card: The card they want. Leave empty to use the recommended card.
            city: Their city, if they mentioned it.
        """
        phone = normalize_indian_mobile(mobile_number)
        if phone is None:
            return {
                "saved": False,
                "error": "That is not a valid 10-digit Indian mobile number. Ask the customer "
                "to say it again slowly, then read it back before saving.",
            }
        if not consent_to_contact:
            return {
                "saved": False,
                "error": "Consent is missing. Ask: may we contact you on this number "
                "about this application? Save only after a clear yes.",
            }
        card, city = _clean(card), _clean(city)
        chosen = kb.resolve_card(card) or kb.resolve_card((self._state.recommended or {}).get("id"))
        try:
            record = await self._store.save(
                "lead",
                self._room_name,
                name=full_name.strip(),
                phone=phone,
                card_id=chosen["id"] if chosen else None,
                card_name=chosen["name"] if chosen else None,
                city=city,
                consent_to_contact=True,
                profile=dict(self._state.profile),
                language=self._state.language,
                statement_shared=self._state.statement is not None,
            )
        except Exception:
            return {
                "saved": False,
                "error": "The details could not be saved because of a system problem. "
                "Apologise and offer to try once more or to arrange a callback.",
            }
        self._state.lead = record
        self._ui.emit(
            "lead",
            reference=record["id"],
            name=record["name"],
            phone_masked=mask_phone(phone),
            card=record["card_name"],
        )
        return {
            "saved": True,
            "reference": record["id"],
            "card": record["card_name"],
            "number_on_file": speakable_phone(phone),
            "next_step": kb.bank()["lead_next_step"],
        }

    @function_tool()
    async def schedule_callback(
        self,
        context: RunContext,
        full_name: str,
        mobile_number: str,
        day: str,
        time_window: str,
        topic: str | None = None,
    ) -> dict[str, Any]:
        """Book a callback from a human advisor. Use it when the customer is busy, wants to
        think it over, or asks to speak to a person.

        Args:
            full_name: The customer's name.
            mobile_number: Their 10-digit Indian mobile number, digits only.
            day: today, tomorrow, a weekday name such as saturday, or a date as YYYY-MM-DD.
            time_window: morning, afternoon or evening.
            topic: What the advisor should cover, in a few English words.
        """
        phone = normalize_indian_mobile(mobile_number)
        if phone is None:
            return {
                "scheduled": False,
                "error": "That is not a valid 10-digit Indian mobile number. Ask the customer "
                "to say it again slowly.",
            }
        topic = _clean(topic)
        slot = resolve_callback_slot(day, time_window)
        if not slot["ok"]:
            return {"scheduled": False, "error": slot["error"]}
        try:
            record = await self._store.save(
                "callback",
                self._room_name,
                name=full_name.strip(),
                phone=phone,
                date=slot["date"],
                window=slot["window"],
                slot_label=slot["slot_label"],
                topic=topic,
                card_name=(self._state.recommended or {}).get("name"),
                profile=dict(self._state.profile),
                language=self._state.language,
            )
        except Exception:
            return {
                "scheduled": False,
                "error": "The callback could not be saved because of a system problem. "
                "Apologise and offer to try once more.",
            }
        self._state.callback = record
        self._ui.emit(
            "callback",
            reference=record["id"],
            name=record["name"],
            phone_masked=mask_phone(phone),
            slot=slot["slot_label"],
        )
        result: dict[str, Any] = {
            "scheduled": True,
            "reference": record["id"],
            "slot": slot["slot_label"],
            "number_on_file": speakable_phone(phone),
        }
        if kb.bank().get("callback_note"):
            result["note"] = kb.bank()["callback_note"]
        if slot["moved_because"]:
            # The customer asked for a different day, so the change must be said out loud.
            result["must_tell_customer"] = (
                "The requested time was not available because "
                + " and ".join(slot["moved_because"])
                + f". The callback is booked for {slot['slot_label']} instead. Say this new day clearly."
            )
        return result

    @function_tool()
    async def register_do_not_call(
        self, context: RunContext, mobile_number: str | None = None
    ) -> dict[str, Any]:
        """Put the customer on the do-not-call list. Use it when they ask not to be called
        or contacted again.

        Args:
            mobile_number: Their mobile number if they gave one. Leave empty otherwise.
        """
        phone = normalize_indian_mobile(mobile_number)
        self._state.do_not_call = True
        try:
            await self._store.save("do_not_call", self._room_name, phone=phone)
        except Exception:
            pass  # still honour the request in this call; the failure is already logged
        self._ui.emit("dnc")
        return {
            "registered": True,
            "instruction": "Confirm they will not be contacted again, apologise for the "
            "interruption, and end the call. Do not pitch anything further.",
        }

    @function_tool()
    async def end_call(self, context: RunContext) -> str:
        """Hang up. Use it only when the customer has said goodbye or clearly has nothing
        more to ask. This is final: nothing can be said after it."""
        # Hang up once the goodbye that follows this tool call has finished playing.
        context.speech_handle.add_done_callback(lambda _: self._schedule_end())
        return "Say a warm one-sentence goodbye in the customer's language. Say nothing else."

    def _schedule_end(self) -> None:
        self._end_task = asyncio.create_task(self._on_end_call())
