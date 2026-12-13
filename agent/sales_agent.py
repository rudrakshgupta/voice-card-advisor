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
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from livekit.agents import Agent, ChatMessage, RunContext, function_tool

import kb
import rules
from leads import LeadStore, mask_phone, normalize_indian_mobile, resolve_callback_slot, speakable_phone
from prompts import build_instructions, reply_language_for
from rules import Profile
from ui import UiChannel

logger = logging.getLogger("advisor.agent")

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
        self.reply_language = "en"  # language the agent answers in: "en" or "hi" (Hinglish)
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
    ) -> None:
        super().__init__(instructions=build_instructions())
        self._room_name = room_name
        self._store = store
        self._ui = ui
        self._state = state
        self._on_end_call = on_end_call

    # ------------------------------------------------------------------ language

    def llm_node(self, chat_ctx, tools, model_settings):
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
        language = reply_language_for(last_said, self._state.reply_language)
        self._state.reply_language = language
        index = chat_ctx.index_by_id(_INSTRUCTIONS_ITEM_ID)
        if index is not None:
            chat_ctx.items[index] = ChatMessage(
                id=_INSTRUCTIONS_ITEM_ID, role="system", content=[build_instructions(reply_language=language)]
            )
        return Agent.default.llm_node(self, chat_ctx, tools, model_settings)

    # ------------------------------------------------------------------ pitching

    @function_tool()
    async def recommend_card(
        self,
        context: RunContext,
        primary_spend: str,
        monthly_income: int | str | None = None,
        employment: str | None = None,
        fee_preference: str | None = None,
        travels_internationally: bool | str | None = None,
        has_credit_history: bool | str | None = None,
        age: int | str | None = None,
        credit_score: int | str | None = None,
    ) -> dict[str, Any]:
        """Pick the best card for this customer. Call it as soon as you know their
        main spending category, and again whenever you learn something new about them.
        Only primary_spend is required. Leave out every argument you do not know yet.

        Args:
            primary_spend: Where they spend most. One of: online_shopping, fuel, travel,
                dining_entertainment, groceries_bills, everyday.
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
        previous = self._state.recommended
        self._state.recommended = result.get("recommended_card")
        self._ui.emit("profile", profile=profile.known())
        self._ui.emit("recommendation", **result)  # the page shows both benefits and the general fee wording
        # With a shared statement we know the yearly spend, so the model is given the fee for
        # this customer (would the yearly fee be waived or not) rather than the general rule.
        chosen = kb.resolve_card((self._state.recommended or {}).get("id"))
        statement = self._state.statement
        if chosen and statement:
            result["fees"] = rules.fee_for_spender(chosen, statement.get("annual_spend"))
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
                    "say_about_the_fee": result["fees"],
                    "instruction": _STATEMENT_SAME_CARD,
                }
            rest = {k: v for k, v in result.items() if k not in ("recommended_card", "why_it_fits", "fees", "how_to_pitch")}
            return {
                "recommended_card": result["recommended_card"],
                "say_first": say_first,
                "one_reason": result["why_it_fits"][0],
                "say_about_the_fee": result["fees"],
                "how_to_pitch": _STATEMENT_PITCH,
                **rest,
            }
        if same_card:
            # The new facts did not change the answer: stop the model from pitching it all again.
            return {
                "recommended_card": self._state.recommended,
                "unchanged": True,
                "instruction": "Same card as before, and you have already pitched it. Do not repeat "
                "the benefits or the fee. Acknowledge in a few words and move the conversation forward.",
            }
        return result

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

    # ------------------------------------------------------------------ knowledge base

    @function_tool()
    async def search_faq(self, context: RunContext, query: str) -> dict[str, Any]:
        """Look up the bank's credit card FAQ: documents, application steps, charges,
        credit score, UPI, EMI, billing, security, lost cards, closing a card and similar.
        Use it for any question the card details do not answer.

        Args:
            query: The customer's question in English, in a few plain words.
        """
        hits = kb.search_faq(query)
        self._ui.emit("faq", query=query, matches=[h["question"] for h in hits])
        if not hits:
            return {
                "found": False,
                "instruction": "The knowledge base has no answer. Say you do not have that "
                "information and offer a callback from an advisor. Do not guess.",
            }
        return {"found": True, "answers": [{"question": h["question"], "answer": h["answer"]} for h in hits]}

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
