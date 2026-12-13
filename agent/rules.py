"""Card recommendation and eligibility: plain rules, no model.

Which card to pitch and whether someone is likely to qualify are decisions a bank
has to be able to explain and reproduce. So the LLM gathers the facts in
conversation and these functions make the decision. Same inputs, same answer.

In a real deployment these two functions are where the bank's product-policy and
credit-policy engines would be called.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from kb import _inr, all_cards, resolve_card

SPEND_CATEGORIES = (
    "online_shopping",
    "fuel",
    "travel",
    "dining_entertainment",
    "groceries_bills",
    "everyday",
)
EMPLOYMENT_TYPES = ("salaried", "self_employed", "student", "homemaker", "retired", "other")
FEE_PREFERENCES = ("no_fee", "ok_if_value", "premium_ok")
# What a customer says they want from a card, when it is not a spending category.
LOOKING_FOR = ("upgrade", "cashback", "rewards", "travel_benefits", "fuel_savings", "low_fee", "first_card")

# No card is named in this file. How well a card fits each spending category (0-4) is data:
# the "fit" block of each card in the bank's cards.json.

_SPEND_ALIASES = {
    "online": "online_shopping", "shopping": "online_shopping", "ecommerce": "online_shopping",
    "e-commerce": "online_shopping", "petrol": "fuel", "diesel": "fuel", "commute": "fuel",
    "flights": "travel", "travelling": "travel", "traveling": "travel", "hotels": "travel",
    "international": "travel", "dining": "dining_entertainment", "food": "dining_entertainment",
    "food_delivery": "dining_entertainment", "entertainment": "dining_entertainment",
    "movies": "dining_entertainment", "ott": "dining_entertainment",
    "groceries": "groceries_bills", "grocery": "groceries_bills", "bills": "groceries_bills",
    "utilities": "groceries_bills", "general": "everyday", "unsure": "everyday",
    "mixed": "everyday", "all": "everyday", "upi": "everyday",
}
_EMPLOYMENT_ALIASES = {
    "salary": "salaried", "employee": "salaried", "job": "salaried", "business": "self_employed",
    "self-employed": "self_employed", "selfemployed": "self_employed", "freelancer": "self_employed",
    "freelance": "self_employed", "housewife": "homemaker", "house_wife": "homemaker",
    "pensioner": "retired", "unemployed": "other",
}
_FEE_ALIASES = {
    "none": "no_fee", "free": "no_fee", "zero": "no_fee", "lifetime_free": "no_fee", "low": "no_fee",
    "ok": "ok_if_value", "fine": "ok_if_value", "flexible": "ok_if_value", "value": "ok_if_value",
    "premium": "premium_ok", "high": "premium_ok", "any": "premium_ok",
}


_LOOKING_ALIASES = {
    "premium": "upgrade", "better": "upgrade", "higher_limit": "upgrade", "step_up": "upgrade",
    "cash_back": "cashback", "points": "rewards", "reward_points": "rewards", "miles": "rewards",
    "lounge": "travel_benefits", "travel": "travel_benefits", "forex": "travel_benefits",
    "fuel": "fuel_savings", "petrol": "fuel_savings",
    "no_fee": "low_fee", "free": "low_fee", "lifetime_free": "low_fee", "low_cost": "low_fee",
    "first": "first_card", "new_to_credit": "first_card", "build_credit": "first_card",
}


def _norm(value: str | None, allowed: tuple[str, ...], aliases: dict[str, str]) -> str | None:
    """Models do not always send the exact enum value. Accept near misses."""
    if not value:
        return None
    v = str(value).strip().lower().replace(" ", "_")
    if v in allowed:
        return v
    if v in aliases:
        return aliases[v]
    for key, target in aliases.items():
        if key in v:
            return target
    for a in allowed:
        if a in v or v in a:
            return a
    return None


@dataclass
class Profile:
    primary_spend: str | None = None
    monthly_income: int | None = None
    employment: str | None = None
    fee_preference: str | None = None
    travels_internationally: bool | None = None
    has_credit_history: bool | None = None
    age: int | None = None
    credit_score: int | None = None
    looking_for: str | None = None  # what they want from a card, one of LOOKING_FOR
    existing_card: str | None = None  # a card they already hold, in their own words
    current_credit_limit: int | None = None  # the limit on that card, in rupees

    @classmethod
    def from_raw(cls, **raw: Any) -> "Profile":
        def to_int(x: Any) -> int | None:
            try:
                return int(float(str(x).replace(",", "").replace("₹", ""))) if x not in (None, "") else None
            except ValueError:
                return None

        def to_bool(x: Any) -> bool | None:
            if isinstance(x, bool) or x is None:
                return x
            text = str(x).strip().lower()
            if text in ("true", "yes", "y", "1", "haan", "ha"):
                return True
            if text in ("false", "no", "n", "0", "nahi", "nahin"):
                return False
            return None

        return cls(
            primary_spend=_norm(raw.get("primary_spend"), SPEND_CATEGORIES, _SPEND_ALIASES),
            monthly_income=to_int(raw.get("monthly_income")),
            employment=_norm(raw.get("employment"), EMPLOYMENT_TYPES, _EMPLOYMENT_ALIASES),
            fee_preference=_norm(raw.get("fee_preference"), FEE_PREFERENCES, _FEE_ALIASES),
            travels_internationally=to_bool(raw.get("travels_internationally")),
            has_credit_history=to_bool(raw.get("has_credit_history")),
            age=to_int(raw.get("age")),
            credit_score=to_int(raw.get("credit_score")),
            looking_for=_norm(raw.get("looking_for"), LOOKING_FOR, _LOOKING_ALIASES),
            existing_card=str(raw["existing_card"]).strip() or None if raw.get("existing_card") else None,
            current_credit_limit=to_int(raw.get("current_credit_limit")),
        )

    def known(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


# The rules read these three through helpers, so that what a customer wants ("an upgrade",
# "my first card") shapes the choice without being recorded as a fact they never stated.
_GOAL_SPEND = {"travel_benefits": "travel", "fuel_savings": "fuel"}


def _category(p: Profile) -> str:
    return p.primary_spend or _GOAL_SPEND.get(p.looking_for or "", "everyday")


def _fee_preference(p: Profile) -> str | None:
    return p.fee_preference or {"low_fee": "no_fee", "upgrade": "premium_ok"}.get(p.looking_for or "")


def _has_history(p: Profile) -> bool | None:
    if p.has_credit_history is not None:
        return p.has_credit_history
    if p.existing_card:
        return True  # someone who holds a card has a credit history
    return False if p.looking_for == "first_card" else None


def has_signal(p: Profile) -> bool:
    """Is anything known about what this customer needs? Age alone is not, and nor is the
    card they hold: that says where they are, not where they want to go."""
    return (
        any(v is not None for v in (p.primary_spend, p.looking_for, p.monthly_income, p.fee_preference, p.credit_score))
        or p.has_credit_history is False
        or p.employment in ("student", "homemaker")
    )


def _blockers(card: dict[str, Any], p: Profile) -> list[str]:
    """Hard reasons this profile cannot hold this card. Unknown facts never block."""
    e = card["eligibility"]
    out: list[str] = []
    if e.get("secured"):
        if p.age is not None and p.age < e["min_age"]:
            out.append(f"minimum age is {e['min_age']}")
        return out
    # A threshold the bank has not published is stored as null and never blocks.
    lo = e.get("min_age")
    hi = e.get("max_age_self_employed", e.get("max_age")) if p.employment == "self_employed" else e.get("max_age")
    if p.age is not None and ((lo is not None and p.age < lo) or (hi is not None and p.age > hi)):
        out.append(f"age must be between {lo} and {hi}")
    if p.employment in ("student", "homemaker"):
        out.append("needs income proof")
    if p.monthly_income is not None:
        itr, salary = e.get("min_annual_itr_self_employed"), e.get("min_monthly_income")
        if p.employment == "self_employed":
            if itr is not None and p.monthly_income * 12 < itr:
                out.append(f"needs annual ITR of {_inr(itr)} or more")
        elif salary is not None and p.monthly_income < salary:
            out.append(f"needs monthly income of {_inr(salary)} or more")
    score = e.get("min_credit_score")
    if p.credit_score is not None and score is not None and p.credit_score < score:
        out.append(f"needs a credit score of {score} or more")
    if _has_history(p) is False and e.get("new_to_credit_ok") is False:
        out.append("needs an existing credit history")
    return out


def _score(card: dict[str, Any], p: Profile) -> float:
    if card["eligibility"].get("secured"):
        # The secured card is a fallback, not a first pitch, unless the person
        # has no income proof or no credit history.
        score = 0.5
        if p.employment in ("student", "homemaker"):
            score += 6
        if _has_history(p) is False:
            score += 1.5
        if p.credit_score is not None and p.credit_score < 700:
            score += 6
        return score
    fee = card["annual_fee"] or 0
    score = float(card.get("fit", {}).get(_category(p), 0.0))
    if p.travels_internationally and card["forex_markup_pct"] is not None and card["forex_markup_pct"] < 3:
        score += 2  # a low forex markup matters to someone who spends abroad
    fee_preference = _fee_preference(p)
    if fee_preference == "no_fee":
        # Reward a free card; penalise the others in step with the size of the fee.
        score += 2.5 if fee == 0 else -0.5 if fee <= 500 else -1.5 if fee <= 1000 else -3
    elif fee_preference == "premium_ok" and fee >= 2000:
        score += 1
    if _has_history(p) is False and card["eligibility"].get("new_to_credit_ok"):
        score += 1.5
    # What they said they want. "tier" (1 entry, 2 mid, 3 premium) and "reward_type" are data
    # on each card, like "fit".
    if p.looking_for == "upgrade":
        score += {3: 2.5, 2: 1.0}.get(card.get("tier", 1), -1.0)  # an upgrade is a step up, not sideways
    elif p.looking_for == "cashback" and card.get("reward_type") == "cashback":
        score += 1.5
    elif p.looking_for == "rewards" and card.get("reward_type") in ("points", "miles"):
        score += 1.5
    return score


def _fee_brief(card: dict[str, Any]) -> str:
    """The fee in one spoken clause. The full wording stays in the catalogue."""
    if not card["annual_fee"]:  # free, or not published for this card
        return card["fee_note"]
    # Worded so it cannot be heard as "both fees are waived": spending waives only the yearly
    # fee. A live call got this wrong when the sentence was looser. Kept short: it is spoken.
    brief = f"{_inr(card['joining_fee'])} plus GST to join, then {_inr(card['annual_fee'])} plus GST a year"
    if card.get("fee_waiver_spend"):
        brief += f"; the yearly fee is waived if you spend {_inr(card['fee_waiver_spend'])} in a year"
    return brief


def fee_sentence(card: dict[str, Any]) -> str:
    """The fee as one sentence the model is told to say as written.

    Left to phrase the fee itself, the model spends about 150 characters on it ("It has a
    joining fee of ... and a yearly renewal fee of ..., though ..."), and a pitch then runs to
    25 seconds or more. A ready sentence keeps both fees and the waiver, in fewer words.
    """
    if not card["annual_fee"]:  # free, or not published for this card
        note = card["fee_note"].strip()
        return note if note.endswith(".") else note + "."
    sentence = f"It costs {_inr(card['joining_fee'])} plus GST to join and {_inr(card['annual_fee'])} plus GST a year"
    if card.get("fee_waiver_spend"):
        sentence += f", and the yearly fee is waived if you spend {_inr(card['fee_waiver_spend'])} in a year"
    return sentence + "."


def fee_for_spender(card: dict[str, Any], annual_spend: int | None) -> str:
    """The fee as one ready-to-say sentence when a shared statement gives the yearly spend.

    Says what the spend threshold means for this customer instead of stating the general rule,
    and still names the joining fee: spending never waives that. It is a whole sentence on
    purpose. Given a loose clause, the model fell back on the general rule from its prompt,
    which is longer and drops the one thing the statement adds. The page keeps the full
    general wording.
    """
    waiver = card.get("fee_waiver_spend")
    if not card["annual_fee"] or not waiver or not annual_spend:
        return fee_sentence(card)
    join = f"It costs {_inr(card['joining_fee'])} plus GST to join"
    if annual_spend >= waiver:
        return f"{join}, and at your current spending the yearly fee would be waived."
    return (
        f"{join} and {_inr(card['annual_fee'])} plus GST a year, because your spending is "
        f"below the {_inr(waiver)} a year that waives the yearly fee."
    )


def _why(card: dict[str, Any], p: Profile) -> list[str]:
    """The two benefits worth saying out loud. Kept short in the catalogue on purpose:
    the model tends to read out everything a tool returns."""
    return list(card["pitch_points"][:2])


def recommend(profile: Profile) -> dict[str, Any]:
    """Pick the best card the profile can actually hold, plus a runner-up."""
    if not has_signal(profile):
        # Nothing to go on. A default card pitched blind is not a recommendation.
        if profile.existing_card or profile.current_credit_limit:
            return {
                "recommended_card": None,
                "ask_first": "They have told you about a card they hold, but not what they want next. "
                "Do not name a card yet. In one sentence show you took in what they said, then ask "
                "which they want: a step up from that card, or a second card for something it does not cover.",
            }
        return {
            "recommended_card": None,
            "ask_first": "You know nothing yet about what this customer needs. Do not name a card and "
            "do not assume anything about them, such as this being their first card. Ask one open "
            "question: what they want from a card, or what they mostly use a card for.",
        }
    # A card they already hold is never the answer, and an upgrade never steps down from it.
    held = resolve_card(profile.existing_card) if profile.existing_card else None
    cards = [c for c in all_cards() if not held or c["id"] != held["id"]]
    if held and profile.looking_for == "upgrade":
        cards = [c for c in cards if c.get("tier", 1) > held.get("tier", 1)]
        if not cards:
            return {
                "recommended_card": None,
                "message": f"They already hold {held['name']}, the highest card here. Say so honestly. "
                "Offer to look at a second card for one specific need, such as fuel or cashback, or a "
                "callback from an advisor.",
            }
    # Best fit first; between equal fits, the cheaper card.
    ranked = sorted(cards, key=lambda c: (_score(c, profile), -(c["annual_fee"] or 0)), reverse=True)
    eligible = [c for c in ranked if not _blockers(c, profile)]
    blocked = [c for c in ranked if _blockers(c, profile)]
    if not eligible:  # e.g. under 18: nothing fits
        return {
            "recommended_card": None,
            "message": "No card fits this profile right now.",
            "blocked": {c["name"]: _blockers(c, profile) for c in blocked},
        }
    top = eligible[0]
    runner = eligible[1] if len(eligible) > 1 else None
    # The one question most worth asking next. Only one, and never a category the customer
    # chose not to lead with if something else is still open: a list here turns the call
    # into a questionnaire.
    missing = next(
        (
            label
            for field, label in (
                ("monthly_income", "their rough monthly income, because it decides eligibility"),
                ("employment", "whether they are salaried or self-employed"),
                ("primary_spend", "what they mostly use a card for"),
            )
            if getattr(profile, field) is None
        ),
        None,
    )
    result: dict[str, Any] = {
        "recommended_card": {"id": top["id"], "name": top["name"], "tagline": top["tagline"]},
        "why_it_fits": _why(top, profile),
        "fees": _fee_brief(top),
        # A tool result shapes what the model says next, so it carries its own brief.
        "how_to_pitch": "Say two short sentences and then one question: the card name with "
        "one_reason, then say_about_the_fee as it is written. Nothing else; keep every other "
        "benefit for when the customer asks.",
        "only_if_asked": {"welcome_benefit": top["welcome_benefit"], "lounge_access": top["lounge_access"]},
        "runner_up": {"id": runner["id"], "name": runner["name"], "tagline": runner["tagline"]} if runner else None,
        "note": "Recommendation only. Approval is subject to verification and the bank's credit policy.",
    }
    # If a better-fitting card was ruled out, say why: it is useful in the pitch
    # ("Voyage needs a higher income, so Spark is the best fit today").
    better_but_blocked = [c for c in blocked if _score(c, profile) > _score(top, profile)]
    if better_but_blocked:
        b = better_but_blocked[0]
        result["ruled_out"] = {"name": b["name"], "because": _blockers(b, profile)}
    if missing:
        result["worth_asking_next"] = missing
    # A premium card has an income bar. Pitching it without saying so, to someone whose income
    # is unknown, sets them up for a rejection.
    need = top["eligibility"].get("min_monthly_income")
    if profile.monthly_income is None and need and need >= 75000:
        result["eligibility_to_confirm"] = (
            f"Their income is not known yet and this card needs {_inr(need)} a month or more for a "
            f"salaried applicant. Make that your closing question, in one sentence: it needs a "
            f"monthly income of {_inr(need)}, what do they earn?"
        )
    if profile.existing_card or profile.looking_for == "upgrade":
        result["how_to_pitch"] = (
            "Say three short sentences and then one question: first, in a few words, link this "
            "to the card they hold now; then the card name with one_reason; then say_about_the_fee "
            "as it is written. Nothing else; keep every other benefit for when the customer asks."
        )
    if profile.fee_preference == "no_fee" and top["annual_fee"]:
        result["about_the_fee"] = (
            "The customer wants no annual fee, but no suitable card is free. This is the lowest-fee fit. "
            "Say that honestly, and mention the spend that waives the fee."
        )
    return result


CARD_TOPICS = ("fees", "eligibility", "rewards", "lounge", "welcome", "overview")
_TOPIC_ALIASES = {
    "fee": "fees", "cost": "fees", "charges": "fees", "price": "fees", "annual_fee": "fees",
    "eligible": "eligibility", "who_can_get_it": "eligibility", "income": "eligibility", "criteria": "eligibility",
    "reward": "rewards", "benefits": "rewards", "features": "rewards", "cashback": "rewards", "points": "rewards",
    "lounges": "lounge", "lounge_access": "lounge", "airport": "lounge",
    "welcome_benefit": "welcome", "joining_benefit": "welcome", "offer": "welcome",
    "about": "overview", "details": "overview", "summary": "overview", "all": "overview",
}


def _sentence(text: str) -> str:
    text = text.strip()
    text = text[0].upper() + text[1:] if text else text
    return text if text.endswith((".", "!", "?")) else text + "."


def _who_can_get_it(card: dict[str, Any], p: Profile) -> str:
    e = card["eligibility"]
    if e.get("secured"):
        return _sentence(
            f"You need to be {e['min_age']} or older and open a fixed deposit of at least "
            f"{_inr(e['min_fixed_deposit'])}; no income proof or credit history is needed"
        )
    self_employed = p.employment == "self_employed"
    lo, hi = e.get("min_age"), (e.get("max_age_self_employed") or e.get("max_age")) if self_employed else e.get("max_age")
    parts = []
    if lo is not None and hi is not None:
        parts.append(f"be {lo} to {hi} years old")
    if self_employed and e.get("min_annual_itr_self_employed"):
        parts.append(f"show an annual ITR of {_inr(e['min_annual_itr_self_employed'])} or more")
    elif e.get("min_monthly_income"):
        parts.append(f"earn {_inr(e['min_monthly_income'])} a month or more if you are salaried")
    if not parts:
        return "The bank checks eligibility when you apply."
    return _sentence("You need to " + " and ".join(parts))


def explain(card_name_or_id: str, about: str | None, profile: Profile) -> dict[str, Any]:
    """Facts about one card as short ready sentences, for the one or two things asked about.

    Left to answer from the card sheet in its prompt, the model recited most of the sheet:
    one answer ran to 566 characters, about 40 seconds of speech.
    """
    card = resolve_card(card_name_or_id)
    if card is None:
        return {
            "status": "unknown_card",
            "message": f"'{card_name_or_id}' is not one of this bank's cards. If it is a card the "
            "customer holds, do not describe it and do not say you lack details about it: carry on "
            "with what they want next. If they misnamed one of the cards below, ask which they meant.",
            "valid_cards": [c["name"] for c in all_cards()],
        }
    asked = [_norm(part, CARD_TOPICS, _TOPIC_ALIASES) for part in str(about or "overview").split(",")]
    topics = list(dict.fromkeys(t for t in asked if t))[:2] or ["overview"]
    points = card.get("pitch_points") or []
    facts = {
        "fees": fee_sentence(card),
        "eligibility": _who_can_get_it(card, profile),
        "rewards": " ".join(_sentence(p) for p in points[:2]) or "Rewards depend on the card variant.",
        "lounge": _sentence(card.get("lounge_access") or "It has no airport lounge access"),
        "welcome": _sentence(card.get("welcome_benefit") or "It has no welcome benefit"),
        "overview": _sentence(f"{card['name']}: {card['tagline']}") + " " + fee_sentence(card),
    }
    return {
        "card": card["name"],
        "say": [facts[t] for t in topics],
        "how_to_answer": "Say these sentences as they are written, in the customer's language, and "
        "nothing more. Then ask one short question, such as whether they want to hear about "
        "something in can_also_explain.",
        "can_also_explain": [t for t in CARD_TOPICS if t not in topics and t != "overview"],
        "note": "Eligibility is indicative. Approval is subject to verification and the bank's credit policy.",
    }


def check_eligibility(card_name_or_id: str, profile: Profile) -> dict[str, Any]:
    """Indicative eligibility for one card. Never a guarantee of approval."""
    card = resolve_card(card_name_or_id)
    if card is None:
        return {
            "status": "unknown_card",
            "message": f"No card called '{card_name_or_id}'.",
            "valid_cards": [c["name"] for c in all_cards()],
        }
    e = card["eligibility"]
    blockers = _blockers(card, profile)
    needed = ["age"] if e.get("secured") else ["age", "monthly_income", "employment"]
    missing = [f for f in needed if getattr(profile, f) is None]
    if blockers:
        status = "not_eligible"
    elif missing:
        status = "need_more_info"
    else:
        status = "likely_eligible"
    result: dict[str, Any] = {
        "card": card["name"],
        "status": status,
        "note": "Indicative only. Final approval is subject to verification and the bank's credit policy.",
    }
    if blockers:
        result["reasons"] = blockers
        alt = recommend(profile).get("recommended_card")
        if alt and alt["id"] != card["id"]:
            result["suggest_instead"] = alt
    if missing:
        result["ask_customer_for"] = [m.replace("_", " ") for m in missing]
    if status == "likely_eligible":
        if e.get("secured"):
            result["requirement"] = f"a fixed deposit of at least {_inr(e['min_fixed_deposit'])}"
        elif profile.credit_score is None:
            result["requirement"] = f"a credit score of {e['min_credit_score']} or more is preferred"
    return result
