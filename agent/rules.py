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
        )

    def known(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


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
    if p.has_credit_history is False and e.get("new_to_credit_ok") is False:
        out.append("needs an existing credit history")
    return out


def _score(card: dict[str, Any], p: Profile) -> float:
    if card["eligibility"].get("secured"):
        # The secured card is a fallback, not a first pitch, unless the person
        # has no income proof or no credit history.
        score = 0.5
        if p.employment in ("student", "homemaker"):
            score += 6
        if p.has_credit_history is False:
            score += 1.5
        if p.credit_score is not None and p.credit_score < 700:
            score += 6
        return score
    fee = card["annual_fee"] or 0
    score = float(card.get("fit", {}).get(p.primary_spend or "everyday", 0.0))
    if p.travels_internationally and card["forex_markup_pct"] is not None and card["forex_markup_pct"] < 3:
        score += 2  # a low forex markup matters to someone who spends abroad
    if p.fee_preference == "no_fee":
        # Reward a free card; penalise the others in step with the size of the fee.
        score += 2.5 if fee == 0 else -0.5 if fee <= 500 else -1.5 if fee <= 1000 else -3
    elif p.fee_preference == "premium_ok" and fee >= 2000:
        score += 1
    if p.has_credit_history is False and card["eligibility"].get("new_to_credit_ok"):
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
        return _fee_brief(card)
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
    # Best fit first; between equal fits, the cheaper card.
    ranked = sorted(all_cards(), key=lambda c: (_score(c, profile), -(c["annual_fee"] or 0)), reverse=True)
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
    missing = [
        label
        for field, label in (
            ("primary_spend", "main spending category"),
            ("monthly_income", "monthly income"),
            ("employment", "employment type"),
        )
        if getattr(profile, field) is None
    ]
    result: dict[str, Any] = {
        "recommended_card": {"id": top["id"], "name": top["name"], "tagline": top["tagline"]},
        "why_it_fits": _why(top, profile),
        "fees": _fee_brief(top),
        # A tool result shapes what the model says next, so it carries its own brief.
        "how_to_pitch": "Speak two sentences and then one question: first the card name with these "
        "two reasons, then the fee. Nothing else; keep other benefits for when the customer asks.",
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
        result["still_unknown"] = missing
    if profile.fee_preference == "no_fee" and top["annual_fee"]:
        result["about_the_fee"] = (
            "The customer wants no annual fee, but no suitable card is free. This is the lowest-fee fit. "
            "Say that honestly, and mention the spend that waives the fee."
        )
    return result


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
