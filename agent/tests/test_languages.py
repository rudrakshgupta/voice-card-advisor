"""Tests for the reply-language choice and the voice table. No model, no network."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SARVAM_API_KEY", "not-a-real-key")

import prompts  # noqa: E402
import voices  # noqa: E402
from prompts import LANGUAGES, reply_language_for  # noqa: E402


@pytest.mark.parametrize(
    "said, expected",
    [
        ("मुझे fuel के लिए card चाहिए", "hi"),
        ("আমার একটা cashback card চাই", "bn"),
        ("મારે travel માટે card જોઈએ છે", "gu"),
        ("ನನಗೆ ಒಂದು credit card ಬೇಕು", "kn"),
        ("എനിക്ക് ഒരു credit card വേണം", "ml"),
        ("मला travel साठी credit card हवे आहे", "mr"),
        ("ମୋର ଗୋଟିଏ credit card ଦରକାର", "od"),
        ("ਮੈਨੂੰ ਇੱਕ credit card ਚਾਹੀਦਾ ਹੈ", "pa"),
        ("எனக்கு travel card வேண்டும்", "ta"),
        ("నాకు fuel card కావాలి", "te"),
    ],
)
def test_the_script_of_what_the_customer_said_picks_the_language(said, expected):
    # Sarvam's speech-to-text writes each language in its own script and leaves English
    # words in Latin, so a sentence that is mostly English words still counts.
    assert reply_language_for(said, "en") == expected


def test_every_supported_language_has_a_case_above():
    assert set(LANGUAGES) - {"en"} == {"hi", "bn", "gu", "kn", "ml", "mr", "od", "pa", "ta", "te"}


def test_hindi_and_marathi_share_a_script_and_are_told_apart():
    hindi, marathi = "मुझे card चाहिए", "मला card हवे आहे"
    # Typed text: a few very common Marathi words decide it.
    assert reply_language_for(hindi) == "hi" and reply_language_for(marathi) == "mr"
    # Voice: the speech-to-text model's label settles a sentence that has no such word.
    assert reply_language_for("एक card", "en", heard="mr-IN") == "mr"
    assert reply_language_for("एक card", "en", heard="hi-IN") == "hi"
    # A label left over from an earlier sentence does not overrule the words themselves.
    assert reply_language_for(marathi, "hi", heard="hi-IN") == "mr"
    # A short answer inside a Marathi call stays Marathi.
    assert reply_language_for("हो", "mr") == "mr" and reply_language_for("हो", "hi") == "hi"


def test_short_english_answers_do_not_flip_the_language():
    for current in ("hi", "ta", "bn"):
        assert reply_language_for("okay", current) == current
        assert reply_language_for("98765 43210", current) == current
        assert reply_language_for("Please explain all of that in English.", current) == "en"
    assert reply_language_for("okay", "en") == "en"


def test_labels_from_speech_to_text_are_read_tolerantly():
    assert reply_language_for("ମୋର card ଦରକାର", "en", heard="or-IN") == "od"  # Sarvam's other code for Odia
    assert reply_language_for("நன்றி", "en", heard="hi-IN") == "ta"  # the script wins over a wrong label
    # No Urdu voice: spoken Urdu is answered in Hindi rather than English.
    assert reply_language_for("mujhe card chahiye", "en", heard="ur-IN") == "hi"
    assert reply_language_for("anything at all", "en", heard=None) == "en"


def test_the_prompt_states_the_language_as_a_fact():
    tamil = prompts.build_instructions(reply_language="ta")
    assert "The customer is speaking Tamil" in tamil and "written in Tamil script" in tamil
    assert "do not answer in Hindi or English" in tamil
    marathi = prompts.build_instructions(reply_language="mr")
    assert "spoken Marathi" in marathi and "Devanagari script" in marathi
    assert "Reply only in English" in prompts.build_instructions(reply_language="en")
    assert "Hinglish" in prompts.build_instructions(reply_language="hi")
    # An unknown code falls back to English rather than leaving the rule blank.
    assert "Reply only in English" in prompts.build_instructions(reply_language="xx")


def test_every_language_has_a_voice_the_sarvam_plugin_recognises():
    from livekit.plugins.sarvam.models import MODEL_SPEAKER_COMPATIBILITY

    assert set(voices.VOICES) == set(LANGUAGES)
    for language, (model, speaker, code) in voices.VOICES.items():
        assert speaker in MODEL_SPEAKER_COMPATIBILITY[model]["all"], (language, speaker)
        assert code.endswith("-IN") and code.split("-")[0] in (language, "en"), (language, code)
        if model == voices.V4 and language not in ("en", "hi"):
            # A Bulbul v4 voice is tied to one language, named in the voice itself.
            assert f"_{language}_" in speaker, (language, speaker)
    assert voices.voice_for("xx") == voices.VOICES["en"]
    assert voices.spoken_languages()[:2] == ["English", "Hindi"] and len(voices.spoken_languages()) == 11


@pytest.mark.parametrize(
    "said, ask",
    [
        # What Sarvam's live speech-to-text returned for Hindi and Tamil speech once the stream
        # had settled on English, and how people type.
        ("Mujhe fuel ke liye ek credit card chahiye.", True),
        ("Enakku travel-ku oru credit card vendum.", True),
        ("is card ka annual fee kya hai", True),
        ("haan theek hai", True),
        # Plain English never triggers the extra call.
        ("I travel a lot for work, mostly flights and hotels.", False),
        ("What is the annual fee?", False),
        ("My name is Asha Rao and my number is 98765 43210.", False),
        ("Yes, that number is correct.", False),
        ("Call me back tomorrow evening", False),
        # Too short to judge, or already in an Indian script.
        ("okay", False),
        ("Asha Rao", False),
        ("எனக்கு card வேண்டும்", False),
    ],
)
def test_only_roman_text_that_does_not_read_as_english_is_sent_for_identification(said, ask):
    assert prompts.needs_identification(said) is ask


def test_an_identified_language_decides_roman_letter_text():
    tamil = "Enakku travel-ku oru credit card vendum."
    assert reply_language_for(tamil, "en", "en-IN", identified="ta-IN") == "ta"
    assert reply_language_for(tamil, "en", "en-IN", identified=None) == "en"  # no answer: no change
    assert reply_language_for("Mostly online shopping.", "en", None, identified="en-IN") == "en"
    assert reply_language_for("Mostly online shopping.", "ta", None, identified="en-IN") == "ta"  # too short to switch back
    assert reply_language_for("Dhanyabad", "en", None, identified="as-IN") == "en"  # a language with no voice here
    assert reply_language_for("ମୋର card ଦରକାର", "en", None, identified="hi-IN") == "od"  # the script still wins


def test_listening_is_pinned_to_the_language_and_released_in_english():
    from livekit.plugins.sarvam.stt_streaming import SUPPORTED_LANGUAGES

    assert voices.listen_code_for("en") == "auto" and voices.listen_code_for("xx") == "auto"
    assert voices.listen_code_for("ta") == "ta-IN"
    assert voices.listen_code_for("od") == "or-IN"  # the speech-to-text code for Odia, not the voice model's
    for language in LANGUAGES:
        assert voices.listen_code_for(language) in SUPPORTED_LANGUAGES, language


def test_roman_letter_input_adds_an_instruction_not_to_copy_it():
    # Given Roman-letter Hindi, the model answered in Roman-letter Hindi until told this plainly.
    plain = prompts.build_instructions(reply_language="hi")
    roman = prompts.build_instructions(reply_language="hi", roman_input=True)
    assert "Do not copy that" not in plain
    assert "Do not copy that" in roman and "Hindi word of your reply in Devanagari script" in roman
    assert "Tamil word of your reply in Tamil script" in prompts.build_instructions(reply_language="ta", roman_input=True)
    # English replies are never affected.
    assert "Do not copy that" not in prompts.build_instructions(reply_language="en", roman_input=True)


@pytest.mark.parametrize(
    "said, wanted",
    [
        ("Can you talk in Hindi?", "hi"),
        ("Hindi mein baat karo", "hi"),
        ("हिंदी में बात करो", "hi"),
        ("नहीं आप हिंदी में बात कीजिए", "hi"),
        ("Please speak Tamil", "ta"),
        ("தமிழ் please", "ta"),
        ("bangla te bolun", "bn"),
        ("English nahi, Hindi mein", "hi"),  # the last one named is the one asked for
        ("Switch back to English please", "en"),
        ("I travel a lot for work", None),
        ("What is the annual fee?", None),
        # A long sentence that happens to mention a language is about something else.
        ("My Hindi is not great but I earn two lakh a month and mostly spend on travel and hotels abroad", None),
    ],
)
def test_a_language_named_in_a_short_message_is_a_request_for_it(said, wanted):
    assert prompts.requested_language(said) == wanted
    if wanted:
        assert reply_language_for(said, "en") == wanted  # acted on at once, whatever the script


def test_a_language_asked_for_holds_until_the_customer_changes_it():
    # After "Hindi please", the transcriber may still write their Hindi in Roman letters, and
    # short English answers should not undo the request.
    assert reply_language_for("I want a card for my trips abroad", "hi", asked="hi") == "hi"
    assert reply_language_for("okay", "hi", asked="hi") == "hi"
    assert reply_language_for("Yes that is right, go ahead with that one", "hi", asked="hi") == "hi"
    # Asking for another language, or speaking one, moves on.
    assert reply_language_for("English please", "hi", asked="hi") == "en"
    assert reply_language_for("எனக்கு card வேண்டும்", "hi", asked="hi") == "ta"
    # Without a request, the old rule stands: a real English sentence switches back.
    assert reply_language_for("Yes that is right, go ahead with that one", "hi") == "en"


def test_roman_letter_hindi_is_recognised_without_asking_anyone():
    assert prompts.looks_like_roman_hindi("Mujhe fuel ke liye ek credit card chahiye.")
    assert prompts.looks_like_roman_hindi("Nahi aap Hindi mein baat kijiye")
    assert reply_language_for("Mujhe travel ke liye card chahiye", "en") == "hi"
    for english in ("I travel a lot for work", "What is the annual fee?", "Call me back tomorrow evening", "okay"):
        assert not prompts.looks_like_roman_hindi(english)
    assert not prompts.looks_like_roman_hindi("Enakku travel-ku oru credit card vendum.")  # Tamil: left to the identifier


def test_the_prompt_lists_the_languages_and_never_claims_english_only():
    english = prompts.build_instructions(reply_language="en")
    assert "You can hold this call in English, Hindi, Bengali" in english
    assert "Never say you can only speak English" in english
    asked = prompts.build_instructions(reply_language="ta", just_asked=True)
    assert "has just asked you to speak Tamil" in asked
