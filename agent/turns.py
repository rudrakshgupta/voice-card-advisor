"""Has the caller finished, or only paused?

The speech pipeline ends a turn after a fixed silence. People thinking aloud pause for longer
than that in the middle of a sentence: "I have a card already and ... I want to upgrade it".
Answering in that gap feels like being cut off. So when the words so far end on a connector
or a filler, which almost never ends a real sentence, the agent holds its reply for a moment
and lets the caller go on (see CardSalesAgent.on_user_turn_completed).

The lists are deliberately short. Prepositions such as "for" or "in" are left out because
English sentences do end with them ("which one should I apply for?").
"""

from __future__ import annotations

import os
import re

# How long to wait for the caller to continue before answering what was said so far.
HOLD_SECONDS = float(os.getenv("HOLD_SECONDS", "2.0"))
# No more than this many holds in a row, so the agent always answers in the end.
MAX_HOLDS = 2

_CONNECTORS = frozenset(
    """
    and but so because or uh um er hmm umm which the a an my if when while although plus
    और लेकिन क्योंकि तो कि या मतलब जो
    aur lekin kyunki ki ya matlab
    """.split()
)
_FILLERS_ONLY = frozenset("uh um er hmm umm so well okay ok actually like अच्छा हाँ".split())
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


# A turn of nothing but these is noise: a breath or a cough that speech-to-text wrote down as a
# word. On a phone call they arrived as "I" or "uh" while the caller was silent.
_NOISE = frozenset("i the a an and but so uh um umm er erm hmm hm mm mhm ah oh eh".split())


def only_noise(text: str) -> bool:
    """True for a turn of one or two words that are all fillers or function words."""
    words = [w.lower() for w in _WORD.findall(text)]
    return 0 < len(words) <= 2 and all(w in _NOISE for w in words)


def looks_unfinished(text: str) -> bool:
    """True when the words so far end on a connector or filler, or trail off."""
    stripped = text.strip()
    if not stripped or stripped.endswith("?"):
        return False
    if stripped.endswith(("...", "…", ",", "-")):
        return True
    words = [w.lower() for w in _WORD.findall(stripped)]
    if not words:
        return False
    if len(words) <= 2 and all(w in _FILLERS_ONLY for w in words):
        return True
    return words[-1] in _CONNECTORS


# ---------------------------------------------------------------- when a recommendation is due
#
# The prompt tells the model to call the card rules as soon as the customer states a need. It
# does not always do so: in spoken and scripted runs it sometimes asked another question
# instead ("what do you use your card for?") after being told "I want to upgrade". So the
# harness decides when a recommendation is due, and requires the tool call for that one step.
# The model still extracts the facts and words the pitch.
#
# The words are English on purpose. Sarvam's speech-to-text keeps product words in Latin
# script inside Indian-language speech ("travel-க்கு ஒரு card", "online shopping করি"), so
# one list serves every language here.
_NEED = re.compile(
    r"\b(upgrad\w*|better card|higher (credit )?limit|cash\s?back\w*|lounge\w*|travel\w*|flights?|"
    r"fuel\w*|petrol\w*|shopping\w*|dining\w*|food delivery|grocer\w*|first (credit )?card|"
    r"no (annual |yearly )?fee|lifetime free)",
    re.IGNORECASE,
)
# Words that mean the customer wants something else first, even if a need word is also there.
_SOMETHING_ELSE = re.compile(
    r"call (me )?back|callback|call (me )?(later|tomorrow)|busy|in a meeting|not interested|"
    r"don'?t call|do not call|stop calling|"
    # An identity number being offered: refusing it comes first, on its own.
    r"\bPAN\b|aad+h?aa?r|\bOTP\b|\bCVV\b|\bPIN\b",
    re.IGNORECASE,
)


def states_a_need(text: str) -> bool:
    """True when the customer has said what they want from a card or what they spend on."""
    return bool(_NEED.search(text)) and not _SOMETHING_ELSE.search(text)
