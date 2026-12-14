"""The agent's own voice coming back through a phone's speaker is not the caller (echo.py)."""

from echo import EchoGuard, echo_split, is_stop_word, words_of
from turns import only_noise

FEE = "The Regalia Gold Credit Card fits you best. It costs ₹2,500 plus GST to join, and the yearly fee is waived if you spend ₹3 lakh a year."
PITCH = "The Millennia Credit Card gives 5% cashback on Amazon, Flipkart, Swiggy, Zomato and Uber."
HINDI = "जी, MoneyBack+ Credit Card आपके लिए सही रहेगा। इसकी सालाना फीस ₹500 है।"


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def guard_after(spoken: str) -> tuple[EchoGuard, Clock]:
    clock = Clock()
    guard = EchoGuard(clock=clock)
    guard.reply_started()
    guard.agent_said(spoken)
    guard.agent_speaking(True)
    return guard, clock


def test_numbers_compare_as_numbers():
    assert words_of("It costs Two Thousand Five Hundred rupees plus.") == ["it", "costs", "#", "plus"]
    assert words_of("It costs ₹2,500 plus GST") == ["it", "costs", "#", "plus", "gst"]
    assert words_of("I'm here") == ["i", "am", "here"]


def test_echo_of_what_the_agent_said_is_recognised():
    for heard in (
        "It costs Two Thousand Five Hundred rupees plus.",
        "The yearly fee is waived.",
        "Regalia Gold.",
    ):
        share, _, rest, _ = echo_split(heard, FEE)
        assert share >= 0.75, heard
        assert rest == ""
    assert echo_split("Millennia.", PITCH)[0] == 1.0
    assert echo_split("five percent cashback on Amazon Flipkart", PITCH)[0] == 1.0
    assert echo_split("MoneyBack+ Credit Card आपके लिए", HINDI)[0] == 1.0


def test_a_caller_cutting_in_is_not_echo():
    share, _, _, _ = echo_split("Sorry, wait. What is the annual fee on that card?", FEE)
    assert share < 0.6
    share, _, _, _ = echo_split("I travel a lot for work and I earn about two lakh a month", FEE)
    assert share < 0.6


def test_the_callers_words_after_the_echo_are_kept():
    _, _, rest, _ = echo_split("the yearly fee is waived I want the Millennia card instead", FEE)
    assert rest == "I want the Millennia card instead"


def test_echo_first_then_the_caller_is_cut_to_the_caller():
    """Seen in a test call: the echo of the agent's question ran straight into the caller's answer."""
    guard, _ = guard_after("Thanks for that. I'm here to help you find a good HDFC Bank credit card. What do you mainly spend on?")
    guard.utterance_started()
    heard = "Thanks for that. I am here to help you find a good HDFC bank. I travel a lot for work and I earn about two lakh a month salaried."
    assert guard.screen(heard) == "I travel a lot for work and I earn about two lakh a month salaried."


def test_while_the_agent_talks_only_a_clear_interruption_counts():
    """Garbled echo, half words and "okay" over the agent paused it mid-sentence in a test call."""
    guard, _ = guard_after(FEE)
    guard.utterance_started()
    for noise in ("For f", "Gallight. Galli.", "Gallight. Gallight. Galli", "Okay sure", "Regalia Gold. HD HD"):
        assert guard.screen(noise) == "", noise
    for meant in ("Sorry wait", "Wait, what about lounge access?", "I travel a lot for work", "रुकिए एक मिनट"):
        assert guard.screen(meant) == meant, meant


def test_garbled_echo_no_louder_than_the_echo_is_dropped():
    guard, clock = guard_after(FEE)
    guard.utterance_started()

    def line_at(dbfs: float, seconds: float = 1.0) -> None:
        for _ in range(int(seconds / 0.02)):
            guard.heard_level(dbfs)
            clock.now += 0.02

    line_at(-40)
    assert guard.screen("It costs two thousand five hundred rupees plus GST") == ""  # recognised echo
    assert guard.echo_level is not None and guard.echo_level < -35  # and its loudness noted
    line_at(-40)
    # New words but only as loud as the echo: they may not cut the agent off...
    assert guard.screen("Tools are simple data", final=False) == ""
    # ...but a finished sentence is never dropped for being quiet.
    assert guard.screen("Tools are simple data") == "Tools are simple data"
    assert guard.screen("Sorry", final=False) == "Sorry"  # a stop word cuts in at any level
    line_at(-20)
    assert guard.screen("And what about lounge access?", final=False) == "And what about lounge access?"


def test_a_breath_written_down_as_a_word_is_dropped():
    guard, clock = guard_after(FEE)
    clock.now += 3
    guard.agent_speaking(False)

    def say(text: str, dbfs: float) -> str:
        clock.now += 4
        guard.utterance_started()
        for _ in range(40):
            guard.heard_level(dbfs)
            clock.now += 0.02
        guard.utterance_ended()
        clock.now += 0.5
        return guard.screen(text)

    assert say("Millennia.", -42) == "Millennia."  # nothing to compare with yet
    assert say("I travel a lot for work", -15) == "I travel a lot for work"  # the caller's voice
    assert say("Millennia.", -42) == ""  # far quieter than that voice: a breath
    assert say("Yes.", -19) == "Yes."  # a short answer at speaking volume


def test_before_the_caller_speaks_the_echo_is_the_yardstick():
    guard, clock = guard_after(FEE)
    guard.utterance_started()
    for _ in range(50):
        guard.heard_level(-20)
        clock.now += 0.02
    assert guard.screen("It costs two thousand five hundred rupees plus GST") == ""  # echo, at -20 dB
    clock.now += 1
    guard.agent_speaking(False)

    def say(text: str, dbfs: float) -> str:
        clock.now += 4
        guard.utterance_started()
        for _ in range(35):
            guard.heard_level(dbfs)
            clock.now += 0.02
        guard.utterance_ended()
        clock.now += 0.5
        return guard.screen(text)

    assert say("Millennia.", -33) == ""  # a breath, quieter than the echo
    assert say("Yes.", -12) == "Yes."  # a voice, louder than it


def test_a_breath_just_after_the_agent_stops_is_checked_too():
    guard, clock = guard_after("Shall I check if you are eligible?")
    guard.voice_level = -12.0
    clock.now += 2
    guard.agent_speaking(False)
    clock.now += 0.5  # within the moment when echo can still start
    guard.utterance_started()
    for _ in range(35):
        guard.heard_level(-35)
        clock.now += 0.02
    guard.utterance_ended()
    assert guard.screen("Millennia.") == ""


def test_only_the_last_two_replies_count():
    guard, _ = guard_after(FEE)
    guard.reply_started()
    guard.agent_said("Shall I check if you are eligible?")
    guard.reply_started()
    guard.agent_said("Great, what is your monthly income?")
    guard.utterance_started()
    assert guard.screen("The yearly fee is waived") == "The yearly fee is waived"  # said three replies ago


def test_echo_while_speaking_is_dropped_and_a_barge_in_passes():
    guard, _ = guard_after(FEE)
    guard.utterance_started()
    assert guard.screen("It costs two thousand five hundred rupees plus") == ""
    assert guard.screen("Sorry, wait. What is the annual fee on that card?") == (
        "Sorry, wait. What is the annual fee on that card?"
    )


def test_a_reply_that_starts_after_the_agent_stopped_is_heard():
    guard, clock = guard_after("Would you like the Millennia or the Regalia Gold?")
    clock.now += 4.0
    guard.agent_speaking(False)
    clock.now += 1.2  # the caller answers after the agent has finished
    guard.utterance_started()
    assert guard.screen("Regalia Gold.") == "Regalia Gold."


def test_the_echo_tail_just_after_the_agent_stopped_is_dropped():
    guard, clock = guard_after(FEE)
    guard.utterance_started()  # the echo began while the agent spoke
    clock.now += 3.0
    guard.agent_speaking(False)
    clock.now += 0.9  # its transcript lands after the agent has stopped
    assert guard.screen("if you spend three lakh a year") == ""


def test_stop_words_and_noise():
    assert is_stop_word("Stop.") and is_stop_word("रुको") and is_stop_word("Wait!")
    assert not is_stop_word("wait a second")
    assert only_noise("I") and only_noise("uh") and only_noise("Um, so")
    assert not only_noise("Yes.") and not only_noise("no") and not only_noise("I want")
