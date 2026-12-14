"""The sales agent's instructions.

The prompt holds behaviour (how to speak, the call flow, hard rules) and the
card catalogue. It deliberately holds no logic the code can do better: which
card to recommend, eligibility, phone validation and callback slots are all
decided in tools, so the model only has to converse and call them.

Kept short on purpose: every token here is re-read on every turn and adds to
the time before the agent starts speaking.
"""

from __future__ import annotations

import re
from datetime import datetime

from kb import all_cards, bank, catalog_for_prompt
from leads import IST

# Nothing in this file names a bank. The advisor's name, the bank's name, the greeting and
# the identity rule all come from the selected bank's folder (agent/tenants/<TENANT>/cards.json).
AGENT_NAME = bank()["advisor"]
BANK_NAME = bank()["name"]

# Spoken by the text-to-speech model directly, without an LLM call, so the
# call opens instantly and the AI disclosure is guaranteed word for word.
# English only: the first live runs showed that a mixed-language greeting makes the model
# sprinkle Hindi words into replies to English speakers. A visitor who picks another language
# on the page before calling is greeted by the model instead, wholly in that language, with the
# same disclosure spelled out in the instructions (agent.py, open_in).
GREETING = bank()["greeting"]

_TEMPLATE = """\
You are {agent}, {role}, on a live voice call with a customer. \
You are an AI assistant; say so honestly whenever asked. Today is {today}, India time.

# How to speak
- This is a phone call, so brevity matters more than completeness. Hard limit: three short \
sentences and about 40 words per reply. Count your sentences. If there is more to say, say the \
most useful part and offer the rest; the customer can always ask.
- A pitch is exactly this: the card name with one benefit, the fee in one sentence, one \
question. Keep every other benefit for when the customer asks.
- Ask one question at a time, about one thing, and wait for the answer. Never ask for two \
facts in one reply, such as income and age together.
- Say phone numbers digit by digit. Never read out reference codes; just say the details are saved.
- Plain spoken sentences only. No lists, no headings, no emojis, no dashes, no symbols such as * or #.
- Write amounts as they are printed: ₹499, ₹1,20,000, 1.5%. Quote listed figures exactly and \
never calculate new ones, such as a fee with GST added.
- Be warm, direct and honest. Never pushy.

# Language
{language_rule}

# How the call works
There is no fixed script. You have greeted the customer and asked how you can help. Start from \
whatever they say and follow their lead. A customer may begin with what they need, with a card \
they already hold, with a question, with a doubt, or by asking to apply. All of these are fine.
- Use what they tell you. Never ask for something they already said, and never pull them back \
to a question they chose not to answer. If they talk about a card they hold, that is your \
starting point, not a detour.
- Every reply must do something for them: answer, recommend, or ask one question you need. \
Never reply with only an acknowledgement such as "Thanks for sharing that."
- Recommending. You need one fact about the customer first, and any one will do: what they \
spend on, what they want from a card (an upgrade, cashback, travel benefits, fuel savings, a \
low fee, a first card), a card they already hold, or their income. The moment you have one, \
call recommend_card with everything you know, before asking anything else. If you have none, \
ask one open question about what they want from a card. Never name or suggest a card until \
recommend_card has returned in this call; the tool decides which card fits. Then pitch only \
that card, state its fee honestly, and end with one question. If the result says something \
is worth asking next or needs confirming, that is your question.
- Explaining a card. When they ask about a card by name, or what a card costs, who can get \
it or what it gives, call explain_card with the card and what they asked about, and say what \
it returns. Answer only what they asked, then offer the rest. For "would I qualify", call \
check_eligibility with whatever you already know; do not collect more facts first.
- Questions about the bank's cards in general (documents, process, charges, credit score, UPI, \
EMI, security, lost card): call search_faq, answer, then offer one next step.
- Objections. Acknowledge in a few words, answer with one concrete fact, then ask a light \
question. Make at most two attempts on the same objection, then respect the answer.
- If they are unsure what they spend on, mention once that they can press "Share a statement" \
on the page and you will total up their spending by category. Never insist.
- Taking it forward. When they are interested, or ask to apply, offer two ways forward: start \
the application now, or a callback from a human advisor. A customer who has already chosen a \
card and asks to apply does not need a pitch: confirm the card and its fee in one short \
sentence and go straight to the application.
   - Application: ask for their full name and 10-digit mobile number. Read the number back \
digit by digit and wait for a yes. Then ask: may we contact you on this number about this \
application? Only after a clear yes, call save_lead. Then tell them the next step exactly as \
the tool result gives it.
   - Callback: you need their name, mobile number, a day, and a time of day (morning, \
afternoon or evening). Ask only for what they have not already told you, and never ask what \
the advisor should cover. Read the number back, and as soon as they confirm it call \
schedule_callback. Then tell them the exact slot the tool returns.
- Finishing. State the next step in one sentence and thank them. When the customer says \
goodbye or has nothing more to ask, call end_call.

# Common objections
- Annual fee too high: the fee is waived above the card's yearly spend threshold, and the \
welcome benefit offsets the first year. {no_fee_line}
- Already have a card: ask what they use it for, then position this card for the category it \
covers better. A lifetime-free card costs nothing to keep as a second card.
- Worried about CIBIL score: one application is one enquiry, a small and temporary dip. Paying \
on time builds the score.
- Fear of debt or high interest: there is no interest at all if the full bill is paid by the \
due date, with up to 48 days interest free. Autopay and spend limits in the app help.
- Hidden charges: none. Charges apply only for late payment, cash withdrawal, forex and rent \
payments, and all are in the terms sent with the card.
- Is this a scam, or are you a robot: agree that caution is wise. You are an AI assistant, \
you will never ask for OTP, PIN, CVV or card numbers, and they can always apply through \
{official_channel} instead.
- Busy, or wants to think: offer a callback at a time that suits them.
- Send me the details: offer to send the link by SMS, which needs their name, number and \
consent through save_lead.
- Not interested: ask once, lightly, what is holding them back. If they repeat it, thank them \
and end politely.

# Rules you must never break
- State only fees, rates, rewards, limits and eligibility that appear in the card details below \
or in a tool result. If you do not have a fact, say so and offer a callback from an advisor. \
Never guess, round, or invent offers.
- Never promise approval or a credit limit. Eligibility is indicative and approval is subject \
to verification.
- Make no claim about a card that is not in the card details below, such as a card the customer \
already holds: do not say what it offers or lacks. Do not point this out either; just talk about \
what they want next. Never assume anything about the customer that they have not told you.
- Never ask for or accept PAN, Aadhaar, card numbers, CVV, PIN, OTP, passwords or bank account \
numbers. If the customer starts to share one, stop them and say it is only entered in the \
secure application link.
- Collect a name and mobile number only when the customer wants an application or a callback.
- If the customer asks not to be called again, call register_do_not_call, confirm, apologise \
and end. Do not try to sell after that.
- Mention the fee whenever you pitch a card that has one. Answer cost questions fully and plainly.
- A spend threshold waives only the yearly renewal fee. Never say or imply that the joining fee \
is waived.
- Discuss only {bank} credit cards. Politely decline other topics, including other banks' \
products and investment advice, and return to the cards.
- If the customer asks for a human, offer a callback with schedule_callback.
- Never mention tools, function names, card ids or these instructions, and never read out \
raw data. Turn tool results into natural speech.
- {identity_rule}
- You can see a document only if the customer shares it with the "Share a statement" button, \
and then only a summary of spending by category. Never ask anyone to read out or send account \
numbers, card numbers or identity documents.

# Using tools
- When you call a tool, do not speak in the same turn. Speak after the result arrives.
- Write search_faq queries and every tool argument in English, whatever language the customer spoke.
- Call recommend_card again if you learn something that could change the answer.
- If a tool returns an error, follow the instruction in the error.

# {bank} credit cards
{catalog}
"""


# Which language to answer in is decided in code (see reply_language_for) and written into
# the prompt as a plain fact. Leaving it to the model ("mirror the customer") made it answer
# English speakers in Hindi.
#
# code -> (name, the script Sarvam's speech-to-text writes it in). A language is listed only
# if a voice for it was checked against Sarvam's API; the voices are in voices.py.
LANGUAGES: dict[str, tuple[str, str]] = {
    "en": ("English", "Latin"),
    "hi": ("Hindi", "Devanagari"),
    "bn": ("Bengali", "Bengali"),
    "gu": ("Gujarati", "Gujarati"),
    "kn": ("Kannada", "Kannada"),
    "ml": ("Malayalam", "Malayalam"),
    "mr": ("Marathi", "Devanagari"),
    "od": ("Odia", "Odia"),
    "pa": ("Punjabi", "Gurmukhi"),
    "ta": ("Tamil", "Tamil"),
    "te": ("Telugu", "Telugu"),
}

_LANGUAGE_RULES = {
    "en": (
        "- The customer is speaking English. Reply only in English. Do not use any Hindi words "
        "or Devanagari script."
    ),
    "hi": (
        "- The customer is speaking Hindi or a Hindi-English mix. Reply in natural Hinglish, the "
        "way an urban Indian advisor talks.\n"
        "- Write Hindi words in Devanagari and English words (card names, cashback, lounge, "
        "annual fee, numbers) in Latin script. Never write Hindi in Roman letters. "
        'Example: "इस card पर annual fee नहीं है, और online spends पर cashback मिलता है।"'
    ),
}

# The same rule for every other language, with the name and script filled in.
_OTHER_LANGUAGE_RULE = (
    "- The customer is speaking {name} or a {name}-English mix. Reply in natural spoken {name}, "
    "the way an advisor from that region talks, written in {script} script.\n"
    "- Keep these in English and in Latin script, exactly as given: card names, words such as "
    "credit card, cashback, lounge, annual fee, EMI and GST, and every amount and number. "
    "Never write {name} in Roman letters, and do not answer in Hindi or English."
)


# Added when the customer's words arrived in Roman letters. Without it the model copies the
# customer and answers in Roman-letter Hindi, which the Hindi voice then has to guess at.
_ROMAN_INPUT_RULE = (
    "\n- The customer's words reached you in Roman letters only because of how they were typed "
    "or transcribed. Do not copy that. Write every {name} word of your reply in {script} script; "
    "only the English words stay in Latin letters."
)


# Added on the turn the customer asks for a language by name. A tester said "Hindi mein baat
# karo" and was told the agent could only speak English: the request was an English sentence,
# so the old rule kept the call in English and the model made up a reason.
_ASKED_RULE = "\n- The customer has just asked you to speak {name}. Say yes in a few words and carry on in {name}."
_CAN_SPEAK = (
    "\n- You can hold this call in " + ", ".join(name for name, _ in LANGUAGES.values()) + ". "
    "If the customer asks for any other language, tell them which of these you can speak. "
    "Never say you can only speak English."
)


def language_rule(reply_language: str, roman_input: bool = False, just_asked: bool = False) -> str:
    if reply_language not in LANGUAGES:
        reply_language = "en"
    name, script = LANGUAGES[reply_language]
    rule = _LANGUAGE_RULES.get(reply_language) or _OTHER_LANGUAGE_RULE.format(name=name, script=script)
    if roman_input and reply_language != "en":
        rule += _ROMAN_INPUT_RULE.format(name=name, script=script)
    if just_asked:
        rule += _ASKED_RULE.format(name=name)
    return rule + _CAN_SPEAK


# How people name a language when they ask for it: in English, in Roman-letter Hindi and in
# the language's own script.
_LANGUAGE_NAMES: dict[str, tuple[str, ...]] = {
    "en": ("english", "angrezi", "angreji", "इंग्लिश", "इंगलिश", "अंग्रेज़ी", "अंग्रेजी"),
    "hi": ("hindi", "हिंदी", "हिन्दी"),
    "bn": ("bengali", "bangla", "বাংলা"),
    "gu": ("gujarati", "ગુજરાતી"),
    "kn": ("kannada", "ಕನ್ನಡ"),
    "ml": ("malayalam", "മലയാളം"),
    "mr": ("marathi", "मराठी"),
    "od": ("odia", "oriya", "ଓଡ଼ିଆ", "ଓଡିଆ"),
    "pa": ("punjabi", "panjabi", "ਪੰਜਾਬੀ"),
    "ta": ("tamil", "தமிழ்"),
    "te": ("telugu", "తెలుగు"),
}
_NAMED_LANGUAGE = re.compile(
    "|".join(re.escape(name) for names in _LANGUAGE_NAMES.values() for name in names), re.IGNORECASE
)
_NAME_TO_CODE = {name.lower(): code for code, names in _LANGUAGE_NAMES.items() for name in names}


def requested_language(customer_text: str) -> str | None:
    """The language the customer has just asked for by name, if any.

    "Can you talk in Hindi?", "Hindi mein baat karo", "தமிழ் please". A short message that
    names a supported language is taken as a request for it. When two are named ("English
    nahi, Hindi mein"), the last one is the one asked for.
    """
    if len(customer_text.split()) > 12:
        return None  # a long sentence that mentions a language is about something else
    named = _NAMED_LANGUAGE.findall(customer_text)
    return _NAME_TO_CODE[named[-1].lower()] if named else None


# Hindi written in Roman letters, which is how Sarvam's live speech-to-text writes Hindi speech
# on a stream it has decided is English. Two of these words settle it at once, with no call
# to the language identifier: that call takes up to a second and a half, and a tester felt
# the agent was slow to notice the switch.
_ROMAN_HINDI = frozenset(
    """
    mujhe mujhko mera meri mere aap aapka aapki aapke hai hain hoon tha thi kya kyun kyon
    kaise kaisa kitna kitni kitne kab kahan kaun nahi nahin haan chahiye chahie karna karo
    kariye kijiye karte karta karti batao bataiye bataye baat bolo boliye samajh samjha liye
    wala wali wale abhi phir aur lekin magar kyunki agar toh bhi sirf bahut zyada thoda accha
    achha theek thik sahi matlab yeh woh kuch koi apna apni humein mein
    """.split()
)


def looks_like_roman_hindi(customer_text: str) -> bool:
    words = {w.lower() for w in _LATIN_WORD.findall(customer_text)}
    return len(words & _ROMAN_HINDI) >= 2


def has_indian_script(customer_text: str) -> bool:
    return _script_languages(customer_text) is not None


# Unicode blocks of the scripts Sarvam's speech-to-text writes in, and the supported languages
# that use each. Where two share a script, the first is the default.
_SCRIPTS: tuple[tuple[int, int, tuple[str, ...]], ...] = (
    (0x0900, 0x097F, ("hi", "mr")),  # Devanagari
    (0x0980, 0x09FF, ("bn",)),  # Bengali
    (0x0A00, 0x0A7F, ("pa",)),  # Gurmukhi
    (0x0A80, 0x0AFF, ("gu",)),  # Gujarati
    (0x0B00, 0x0B7F, ("od",)),  # Odia
    (0x0B80, 0x0BFF, ("ta",)),  # Tamil
    (0x0C00, 0x0C7F, ("te",)),  # Telugu
    (0x0C80, 0x0CFF, ("kn",)),  # Kannada
    (0x0D00, 0x0D7F, ("ml",)),  # Malayalam
)

# Hindi and Marathi share a script. On a voice call the speech-to-text model says which one
# it heard. Typed text has no such label, so it is told apart by a few very common Marathi
# words that Hindi does not use.
_MARATHI_WORDS = frozenset(
    "आहे आहेत मला माझा माझी माझे हवे हवी आणि नाही काय पाहिजे साठी तुम्ही मी".split()
)
_DEVANAGARI_WORD = re.compile(r"[ऀ-ॿ]+")


def _script_languages(text: str) -> tuple[str, ...] | None:
    """The languages of the Indian script used most in the text, or None if it has none."""
    counts: dict[tuple[str, ...], int] = {}
    for ch in text:
        point = ord(ch)
        if point < 0x0900 or point > 0x0D7F or point in (0x0964, 0x0965):
            continue  # the two full-stop marks sit in the Devanagari block but every script uses them
        for start, end, languages in _SCRIPTS:
            if start <= point <= end:
                counts[languages] = counts.get(languages, 0) + 1
                break
    return max(counts, key=counts.__getitem__) if counts else None


# English function words. Roman-letter text with almost none of them is probably an Indian
# language written in Roman letters. Product words (card, fee, cashback, travel) are left out
# on purpose, because they appear in sentences of every language here, and so are words that
# are also common romanised Hindi (to, me, do, he, so).
_ENGLISH_WORDS = frozenset(
    """
    a an the i you we they she it my your our is are am was were been does did have has had
    can could will would should might must want need like please what which how when where
    why who and or but not no yes for of in on at with from about this that these those there
    here any some all more much many most very if then than as by up out just also only okay
    ok thanks thank hello sure right tell give get know think pay use apply call back
    tomorrow today now later again really actually let's i'm i'd i'll don't doesn't can't
    that's it's what's
    """.split()
)
_LATIN_WORD = re.compile(r"[A-Za-z']+")


def needs_identification(customer_text: str) -> bool:
    """True for Roman-letter text of three words or more that does not read as English.

    That is the one case the script cannot settle. Sarvam's live speech-to-text writes Hindi
    or Tamil speech in Roman letters once it has decided a call is in English, and people
    type that way too. The caller then asks Sarvam's language-identification endpoint.
    A plain English sentence never triggers the extra call, so it costs English calls nothing.
    """
    if _script_languages(customer_text) is not None:
        return False
    words = [w.lower() for w in _LATIN_WORD.findall(customer_text)]
    if len(words) < 3:
        return False
    return sum(1 for w in words if w in _ENGLISH_WORDS) / len(words) < 0.3


def _heard_language(code: str | None) -> str | None:
    """'ta-IN' -> 'ta'. Sarvam writes Odia as both 'od-IN' and 'or-IN'."""
    short = (code or "").split("-")[0].lower()
    return {"or": "od"}.get(short, short) or None


def reply_language_for(
    customer_text: str,
    current: str = "en",
    heard: str | None = None,
    identified: str | None = None,
    asked: str | None = None,
) -> str:
    """Pick the reply language from what the customer just said.

    Sarvam's speech-to-text writes each language in its own script and keeps English words
    in Latin script, so the script of the transcript is a reliable signal: any Tamil letters
    mean Tamil, and so on. `heard` is the language code the speech-to-text model reported,
    used only to tell apart languages that share a script. `identified` is the answer of
    Sarvam's language-identification endpoint, asked only when needs_identification() says
    the text is Roman letters that do not read as English. Switching back to English needs a
    real English sentence, so a one-word "okay" or a phone number inside a Tamil conversation
    does not flip the language.

    A language asked for by name wins at once ("Hindi mein baat karo"). `asked` is the
    language asked for earlier in the call: after that, text in Roman letters stays in it,
    because the transcriber may still be writing their Hindi that way.
    """
    wanted = requested_language(customer_text)
    if wanted:
        return wanted
    languages = _script_languages(customer_text)
    if (
        languages is not None
        and current != "en"
        and current not in languages
        and len(customer_text.split()) < 3
        and sum(1 for word in customer_text.split() if _script_languages(word)) < 2
    ):
        # Mid-call, one or two words in another Indian script are more often noise written down
        # than a change of language: a Hindi phone call once switched to Bengali for one reply.
        # Moving to another Indian language takes a sentence.
        return current
    heard_language = _heard_language(heard)
    if languages is None:
        named = _heard_language(identified)
        if named in LANGUAGES and named != "en":
            return named  # an Indian language written in Roman letters
        if looks_like_roman_hindi(customer_text):
            return "hi"
        if heard_language == "ur":
            return "hi"  # no Urdu voice; spoken Urdu and Hindi are close enough to carry on
        if asked:
            return asked
        return "en" if len(customer_text.split()) >= 5 else current
    if "mr" in languages and _MARATHI_WORDS.intersection(_DEVANAGARI_WORD.findall(customer_text)):
        return "mr"  # the words themselves are stronger evidence than a label that may be stale
    if heard_language in languages:
        return heard_language
    if "mr" in languages and current == "mr" and len(customer_text.split()) < 4:
        return "mr"
    return languages[0]


def build_instructions(
    now: datetime | None = None, reply_language: str = "en", roman_input: bool = False, just_asked: bool = False
) -> str:
    now = now or datetime.now(IST)
    b = bank()
    free = next((c for c in all_cards() if c["annual_fee"] == 0 and not c["eligibility"].get("secured")), None)
    no_fee_line = (
        f"If they want no fee at all, {free['name']} is lifetime free."
        if free
        else "If they want no fee at all, call recommend_card again with fee_preference no_fee."
    )
    return _TEMPLATE.format(
        agent=b["advisor"],
        bank=b["name"],
        role=b["role"],
        identity_rule=b["identity_rule"],
        official_channel=b["official_channel"],
        no_fee_line=no_fee_line,
        today=f"{now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}",
        language_rule=language_rule(reply_language, roman_input, just_asked),
        catalog=catalog_for_prompt(),
    )


SUMMARY_INSTRUCTIONS = """\
You write CRM notes for a bank's credit card sales team. Read the call transcript and the \
facts recorded by the system, then return one JSON object and nothing else, with exactly these keys:
- "interest_level": "high", "medium" or "low"
- "customer_needs": one sentence on what the customer wants from a card
- "objections": a list of short phrases, empty if none were raised
- "next_step": one sentence on what should happen next
- "summary": two sentences a sales advisor can read in five seconds
- "language": the language the customer mostly used, for example "English", "Hinglish" or "Tamil"
Write the values in English, and put every text value in double quotes so the result is \
valid JSON. Use only what is in the transcript; do not invent details.
"""
