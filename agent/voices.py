"""Which Sarvam voice speaks each reply language.

Every entry was checked against Sarvam's live API on 13 December 2026:

- the voice exists for that model and answers in the language;
- its pitch measures in the female range (165 Hz and above), so the advisor stays one persona;
- Sarvam's own speech-to-text, on language auto-detect, names the right language and
  transcribes the sentence back correctly.

That is a check that the speech is intelligible. It is not a check that it sounds natural:
only a listener who speaks the language can judge that.

Bulbul v4 Flash voices are tied to a language. It has no female Tamil or Punjabi voice and
no Malayalam or Odia voice at all, so those four use Bulbul v3, whose voices speak every
language that model supports. Changing model mid-call costs one reconnect, about 0.4 s on
the first sentence after the switch.
"""

from __future__ import annotations

import os

from prompts import LANGUAGES

V4 = "bulbul:v4-flash"
V3 = "bulbul:v3"

TTS_MODEL = V4
TTS_SPEAKER = os.getenv("TTS_SPEAKER", "simran_enhi_customer")  # an English+Hindi code-mixed persona
TTS_LANGUAGE = os.getenv("TTS_LANGUAGE", "en-IN")

# reply language -> (model, speaker, language code sent to Sarvam)
VOICES: dict[str, tuple[str, str, str]] = {
    "en": (TTS_MODEL, TTS_SPEAKER, TTS_LANGUAGE),
    "hi": (TTS_MODEL, TTS_SPEAKER, "hi-IN"),
    "bn": (V4, "roopa_bn_conversational", "bn-IN"),
    "gu": (V4, "pooja_gu_customer", "gu-IN"),
    "kn": (V4, "chaitra_kn_conversation", "kn-IN"),
    "mr": (V4, "ishita_mr_conversational", "mr-IN"),
    "te": (V4, "kavitha_te_conversation", "te-IN"),
    "ta": (V3, "simran", "ta-IN"),
    "pa": (V3, "simran", "pa-IN"),
    "ml": (V3, "simran", "ml-IN"),
    "od": (V3, "simran", "od-IN"),
}

assert set(VOICES) == set(LANGUAGES), "every reply language needs a voice, and every voice a language"

# The code the live speech-to-text is pinned to once the customer's language is known. Its
# codes differ from the voice model's in one place: Odia is "or-IN" there and "od-IN" here.
LISTEN_CODES: dict[str, str] = {code: f"{code}-IN" for code in VOICES if code != "en"} | {"od": "or-IN"}


def voice_for(reply_language: str) -> tuple[str, str, str]:
    return VOICES.get(reply_language, VOICES["en"])


def listen_code_for(reply_language: str) -> str:
    """'auto' while the call is in English, so a switch to another language can still be heard."""
    return LISTEN_CODES.get(reply_language, "auto")


def spoken_languages() -> list[str]:
    """Names of the languages the agent can answer in, English and Hindi first."""
    return [LANGUAGES[code][0] for code in VOICES]
