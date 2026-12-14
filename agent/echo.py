"""Telling the caller's words apart from the agent's own voice coming back.

On a phone on loudspeaker the agent's voice leaks from the speaker into the microphone. The
phone's echo canceller removes most of it, not all, and speech-to-text then writes the agent's
own words down as if the caller had said them: "Moneyback.", "It costs two thousand five
hundred rupees plus." In testing on an iPhone each of these cut the agent off mid-sentence and
was then answered as a turn, so the agent talked over itself and replied to things nobody said.

The test here is plain. Words that began while the agent was talking, or within a moment of it
stopping, and that are mostly a run of what it has just said, are its echo. They are dropped
before the framework sees them, so they neither interrupt nor get answered. A caller who cuts
in says something else, so they still get through; if they start talking on the tail of the
echo, their own words are kept. A caller who repeats a card name after the agent has finished
is heard normally, because they start well after it stopped.
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from collections import deque
from collections.abc import Callable
from difflib import SequenceMatcher

# Share of the heard words that must come from runs of the agent's own recent words.
ECHO_SHARE = float(os.getenv("ECHO_SHARE", "0.6"))
# How long after the agent stops its echo can still begin: the audio goes to the phone and back.
ECHO_TAIL_SECONDS = float(os.getenv("ECHO_TAIL_SECONDS", "0.8"))
# Speech-to-text sometimes garbles the echo into new words ("Tools are simple" for "details are
# sample"), which no comparison of words can catch. Loudness can: the caller's mouth is closer to
# the microphone than the phone's speaker is, after its echo canceller. Once some echo has been
# recognised, words that start while the agent talks must be this much louder than it to cut in.
ECHO_MARGIN_DB = float(os.getenv("ECHO_MARGIN_DB", "6"))
# A breath can come out of speech-to-text as a word, often a card name it was told to listen for
# ("Millennia."). Once the caller's own voice has been heard, a reply of one or two words this
# much quieter than it is taken for noise.
NOISE_BELOW_VOICE_DB = float(os.getenv("NOISE_BELOW_VOICE_DB", "10"))

# Speech-to-text writes "₹2,500" back as "two thousand five hundred rupees", so on both sides
# every number becomes one token "#" before the words are compared.
_NUMBER_WORDS = frozenset(
    """
    zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen
    sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety
    hundred thousand lakh lakhs lac crore crores rupee rupees rs inr percent per cent
    एक दो तीन चार पांच पाँच छह छः सात आठ नौ दस बीस तीस चालीस पचास साठ सत्तर अस्सी नब्बे
    सौ हज़ार हजार लाख करोड़ करोड रुपये रुपए रुपया प्रतिशत परसेंट
    """.split()
)
_CONTRACTIONS = (
    (re.compile(r"n't\b"), " not"),
    (re.compile(r"'re\b"), " are"),
    (re.compile(r"'m\b"), " am"),
    (re.compile(r"'ll\b"), " will"),
    (re.compile(r"'ve\b"), " have"),
    (re.compile(r"'d\b"), " would"),
    (re.compile(r"'s\b"), " is"),
)
# One word that should stop the agent at once, even though one word is not enough otherwise.
STOP_WORDS = frozenset("stop wait ruko rukiye rukiyega bas रुको रुकिए रुकिये बस".split())
# While the agent is talking, words heard need to be a clear interruption to count: three words
# of the caller's own, or one of these. Anything less was, in testing, a garbled piece of the
# agent's own echo ("Gallight", "HD HD") or a breath, and each one paused the agent mid-sentence.
_CUES = STOP_WORDS | frozenset(
    "sorry excuse hold hello no nahi nahin suniye sunye एक सुनिए नहीं माफ़".split()
)


def _normal(token: str) -> str:
    """A token reduced to its letters, marks and digits, lower case; numbers become "#"."""
    kept = "".join(ch for ch in token.lower() if unicodedata.category(ch)[0] in "LMN")
    if not kept:
        return ""
    if kept in _NUMBER_WORDS or any(ch.isdigit() for ch in kept):
        return "#"
    return kept


def _tokens(text: str) -> list[tuple[str, str]]:
    """(original, normalised) pairs, one per word; a run of number words collapses into one "#".

    A contraction opens into two words ("it's" -> "it is"); its original text goes on the first.
    """
    pairs: list[tuple[str, str]] = []
    for raw in text.replace("’", "'").split():
        opened = raw.lower()
        for pattern, replacement in _CONTRACTIONS:
            opened = pattern.sub(replacement, opened)
        for n, part in enumerate(opened.split()):
            word = _normal(part)
            if not word:
                continue
            original = raw if n == 0 else ""
            if word == "#" and pairs and pairs[-1][1] == "#":
                pairs[-1] = (f"{pairs[-1][0]} {original}".strip(), "#")
                continue
            pairs.append((original, word))
    return pairs


def words_of(text: str) -> list[str]:
    return [word for _, word in _tokens(text)]


def echo_split(heard: str, spoken: str) -> tuple[float, float, str, set[str]]:
    """How much of `heard` is the agent's own `spoken` words, and what is left once they are removed.

    Returns (share, lead, remainder, fresh). `share` counts heard words that sit in runs of at
    least two words the agent said in the same order (one word is enough when only one or two
    were heard). `lead` is the same share over the words up to the last echoed one: high when
    the echo came first and the caller then talked over its tail. `remainder` is the caller's
    own words after the echo, in their original form. `fresh` is the set of words that are not
    the agent's, leaving out a last word that is only the start of one of its words ("frequ").
    """
    pairs = _tokens(heard)
    said = words_of(spoken)
    if not pairs:
        return 0.0, 0.0, "", set()
    words = [word for _, word in pairs]
    if not said:
        return 0.0, 0.0, heard.strip(), set(words)
    shortest = 1 if len(words) <= 2 else 2
    covered = [False] * len(words)
    for block in SequenceMatcher(None, words, said, autojunk=False).get_matching_blocks():
        if block.size >= shortest:
            for i in range(block.a, block.a + block.size):
                covered[i] = True
    partial_end = not covered[-1] and any(w.startswith(words[-1]) for w in said)
    counted = len(words) - (1 if partial_end else 0)
    hits = sum(covered[:counted])
    share = hits / counted if counted else 1.0
    last = max((i for i, hit in enumerate(covered) if hit), default=-1)
    lead = sum(covered[: last + 1]) / (last + 1) if last >= 0 else 0.0
    fresh = {words[i] for i in range(counted) if not covered[i]}
    return share, lead, " ".join(raw for raw, _ in pairs[last + 1 :] if raw), fresh


def is_stop_word(text: str) -> bool:
    words = words_of(text)
    return len(words) == 1 and words[0] in STOP_WORDS


class EchoGuard:
    """Keeps what the agent has just said and when it was talking, and screens what is heard."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._previous = ""  # the reply before the current one: its echo can still be arriving
        self._current = ""
        self.speaking = False
        self._stopped_at = float("-inf")
        self._utterance_at: float | None = None
        self._utterance_end: float | None = None
        self._levels: deque[tuple[float, float]] = deque()  # (time, dBFS) of the caller's line
        self.echo_level: float | None = None  # how loud the agent's echo is on this line, once heard
        self.voice_level: float | None = None  # how loud the caller's own voice is, once heard

    # how loud the caller's line is
    def heard_level(self, dbfs: float) -> None:
        now = self._clock()
        self._levels.append((now, dbfs))
        while self._levels and self._levels[0][0] < now - 30:
            self._levels.popleft()

    def _loudness(self, start: float, end: float | None = None) -> float | None:
        """The 90th-percentile level of the line between two moments, in dBFS."""
        end = self._clock() if end is None else end
        values = sorted(db for at, db in self._levels if start <= at <= end)
        if len(values) < 5:
            return None
        return values[int(0.9 * (len(values) - 1))]

    def _utterance_loudness(self) -> float | None:
        """How loud the words being heard were, from their start to their end."""
        start = self._utterance_at if self._utterance_at is not None else self._clock() - 1.5
        return self._loudness(start, self._utterance_end)

    @staticmethod
    def _blend(old: float | None, new: float | None) -> float | None:
        if new is None:
            return old
        return new if old is None else 0.8 * old + 0.2 * new

    # what the agent says and when
    def reply_started(self) -> None:
        self._previous, self._current = self._current, ""

    def agent_said(self, text: str) -> None:
        self._current += text

    def agent_speaking(self, speaking: bool) -> None:
        if self.speaking and not speaking:
            self._stopped_at = self._clock()
        self.speaking = speaking

    # what the caller's line carries
    def utterance_started(self) -> None:
        # Kept until the next one starts: Sarvam sends the final transcript after the end of
        # speech, and that transcript is judged by when the speech began.
        self._utterance_at = self._clock()
        self._utterance_end = None

    def utterance_ended(self) -> None:
        self._utterance_end = self._clock()

    def _recent(self) -> str:
        return f"{self._previous} {self._current}"

    def _began(self) -> str:
        """When the words now being heard began: "talking" (while the agent was), "tail" (just
        after it stopped, when its echo can still start) or "after"."""
        if self.speaking:
            return "talking"
        began = self._utterance_at if self._utterance_at is not None else self._clock()
        if began <= self._stopped_at:
            return "talking"
        return "tail" if began <= self._stopped_at + ECHO_TAIL_SECONDS else "after"

    def _under_the_echo(self) -> bool:
        """True if the last second of the line is no louder than the agent's echo on it."""
        if self.echo_level is None:
            return False
        recent = self._loudness(self._clock() - 1.0)
        return recent is not None and recent < self.echo_level + ECHO_MARGIN_DB

    def _sounds_like_noise(self, heard: str) -> bool:
        """One or two words far quieter than the caller's own voice: a breath written down.

        Before the caller has said a full sentence there is no voice to compare with. If the
        agent's echo has been heard by then, it stands in: a voice cuts in over that echo, so
        it is louder, while breaths in a test call came out 5 to 10 dB below it.
        """
        if len(words_of(heard)) > 2:
            return False
        if self.voice_level is not None:
            floor = self.voice_level - NOISE_BELOW_VOICE_DB
        elif self.echo_level is not None:
            floor = self.echo_level
        else:
            return False
        level = self._utterance_loudness()
        return level is not None and level < floor

    def screen(self, heard: str, *, final: bool = True, learn: bool = True) -> str:
        """What to pass on of the words heard: all of them, the caller's part only, or nothing.

        `final` is True for a finished sentence and False for a partial one. Only a partial one
        is held back for being no louder than the echo: it can only cut the agent off, and the
        finished sentence still arrives, so real words are never lost to that test.
        """
        if not heard.strip():
            return heard
        kept = self._keep(heard, final, learn)
        if final and learn and len(words_of(kept)) >= 3:
            # The caller's own words: note how loud their voice is on this line.
            self.voice_level = self._blend(self.voice_level, self._utterance_loudness())
        return kept

    def _keep(self, heard: str, final: bool, learn: bool) -> str:
        began = self._began()
        if final and began != "talking" and self._sounds_like_noise(heard):
            return ""
        if began == "after":
            return heard
        recent = self._recent()
        share, lead, rest, fresh = echo_split(heard, recent)
        echo_first = lead >= 0.8 and len(words_of(heard)) - len(words_of(rest)) >= 4
        mostly_echo = share >= ECHO_SHARE or echo_first
        if mostly_echo and len(words_of(rest)) < 2:
            if learn and final and began == "talking" and share >= 0.8:
                # The agent's own voice: note how loud it comes back on this line.
                self.echo_level = self._blend(self.echo_level, self._utterance_loudness())
            return ""
        kept = rest if mostly_echo else heard
        if began == "talking":
            own = echo_split(kept, recent)[3] if mostly_echo else fresh
            if not (len(own) >= 3 or own & _CUES):
                return ""  # not a clear interruption: echo, a breath, or "okay" over the agent
            if not final and not own & _CUES and self._under_the_echo():
                # Words of its own, but no louder than the echo: garbled echo. "Sorry" or
                # "wait" skip this test: garbled echo almost never comes out as those, and an
                # echo level judged too high once held a caller's "Sorry" for four seconds.
                return ""
        return kept

    def explain(self, heard: str, *, final: bool = True) -> str:
        """The facts behind one decision, for local debugging."""
        now = self._clock()
        began = self._utterance_at
        share, lead, _, fresh = echo_split(heard, self._recent())

        def db(value: float | None) -> str:
            return "-" if value is None else f"{value:.0f}"

        return (
            f"speaking={self.speaking} since_stop={now - self._stopped_at:.1f}s "
            f"began={'-' if began is None else f'{now - began:.1f}s ago'} ({self._began()}) "
            f"share={share:.2f} lead={lead:.2f} fresh={len(fresh)} last_second={db(self._loudness(now - 1.0))}dB "
            f"utterance={db(self._utterance_loudness())}dB echo={db(self.echo_level)}dB voice={db(self.voice_level)}dB "
            f"heard={heard!r} kept={self.screen(heard, final=final, learn=False)!r}"
        )
