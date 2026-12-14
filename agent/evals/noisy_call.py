"""A hard synthetic caller: what a phone on loudspeaker sounds like to the agent.

voice_call.py speaks clean audio into a silent line. Real calls are not like that: the
agent's own voice leaks from the phone's speaker back into its microphone, the caller
breathes near the mic, and callers cut in while the agent is talking. This caller does
all three, and reports what the agent did with it:

- phantom turns: words the agent "heard" that the caller never said;
- unprompted replies: the agent answering something the caller did not say;
- barge-in: whether the agent stops and answers the interruption, rather than carrying on.

    python evals/noisy_call.py                # echo and breathing, then a barge-in
    ECHO_GAIN=0.2 python evals/noisy_call.py  # louder leak

Needs the agent running and the keys in agent/.env.local, like voice_call.py. Each run
costs about Rs 3 to 5 of Sarvam credit.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import voice_call as vc  # noqa: E402
from livekit import api, rtc  # noqa: E402

DIAL_LANGUAGE: str | None = None  # the language picked on the page before the call, if any


def _token_for(room_name: str) -> str:
    """voice_call's token, plus the language the page would send with the dispatch."""
    metadata = json.dumps({"language": DIAL_LANGUAGE}) if DIAL_LANGUAGE else ""
    return (
        api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
        .with_identity(f"synthetic-{room_name}")
        .with_name("Synthetic caller")
        .with_grants(api.VideoGrants(room_join=True, room=room_name, can_publish=True, can_subscribe=True, can_publish_data=True))
        .with_room_config(api.RoomConfiguration(
            agents=[api.RoomAgentDispatch(agent_name=vc.AGENT_NAME, metadata=metadata)],
            max_participants=2, empty_timeout=30, departure_timeout=10,
        ))
        .to_jwt()
    )


vc.token_for = _token_for

ECHO_GAIN = float(os.getenv("ECHO_GAIN", "0.12"))  # about -18 dB: what leaks past a phone's echo canceller is far quieter
ECHO_DELAY = 0.15
BREATH_EVERY = float(os.getenv("BREATH_EVERY", "3.0"))
BREATH_LEVEL = float(os.getenv("BREATH_LEVEL", "2500"))


def breath_clip(seconds: float = 0.7, seed: int = 7) -> np.ndarray:
    """A breath: band-limited noise with a soft swell, like air across a phone's mic."""
    rng = np.random.default_rng(seed)
    n = int(seconds * vc.RATE)
    x = np.diff(rng.standard_normal(n + 1))  # tilt toward the higher frequencies
    x = np.convolve(x, np.ones(6) / 6, mode="same")  # and take the hiss off the top
    envelope = np.sin(np.linspace(0, np.pi, n)) ** 1.5
    x = x / (np.abs(x).max() + 1e-9) * envelope * BREATH_LEVEL
    return x.astype(np.float32)


class NoisyCaller(vc.Caller):
    def __init__(self, echo: bool = True, breathing: bool = True) -> None:
        super().__init__()
        self.echo_on, self.breath_on = echo, breathing
        self.echo = np.zeros(int(ECHO_DELAY * vc.RATE), dtype=np.float32)
        self.breath = breath_clip()
        self.breath_at: int | None = None
        self.next_breath = time.time() + 1.5
        self.spoken: list[tuple[float, float]] = []  # when the caller really spoke
        self.agent_voiced: list[tuple[float, bool]] = []  # per 10 ms of the agent's audio: talking or not

    async def connect(self, room_name: str) -> None:
        @self.room.on("track_subscribed")
        def _on_track(track, publication, participant) -> None:
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                self._spawn(self._collect_echo(track))

        await super().connect(room_name)

    async def _collect_echo(self, track) -> None:
        stream = rtc.AudioStream(track, sample_rate=vc.RATE, num_channels=1)
        async for event in stream:
            if not self._running:
                break
            data = np.frombuffer(event.frame.data, dtype=np.int16).astype(np.float32)
            self.agent_voiced.append((time.time(), float(np.sqrt(np.mean(data**2))) > 300))
            self.echo = np.concatenate([self.echo, data * ECHO_GAIN])[-vc.RATE:]  # keep at most 1 s

    async def _pump(self) -> None:
        while self._running:
            if len(self.pending) >= vc.FRAME:
                chunk = self.pending[: vc.FRAME].astype(np.float32)
                self.pending = self.pending[vc.FRAME:]
                speaking = True
            else:
                chunk = np.zeros(vc.FRAME, dtype=np.float32)
                self.pending = np.zeros(0, dtype=np.int16)
                speaking = False
            if self.echo_on and len(self.echo) >= vc.FRAME:
                chunk += self.echo[: vc.FRAME]
                self.echo = self.echo[vc.FRAME:]
            if self.breath_on and not speaking:
                now = time.time()
                if self.breath_at is None and now >= self.next_breath:
                    self.breath_at = 0
                if self.breath_at is not None:
                    part = self.breath[self.breath_at : self.breath_at + vc.FRAME]
                    chunk[: len(part)] += part
                    self.breath_at += vc.FRAME
                    if self.breath_at >= len(self.breath):
                        self.breath_at, self.next_breath = None, now + BREATH_EVERY
            out = np.clip(chunk, -32768, 32767).astype(np.int16)
            await self.source.capture_frame(rtc.AudioFrame(out.tobytes(), vc.RATE, 1, vc.FRAME))

    async def say_line(self, clip: np.ndarray) -> None:
        start = time.time()
        await self.speak(clip)
        self.spoken.append((start, time.time()))


def mentions_fee(text: str) -> bool:
    return any(word in text.lower() for word in ("fee", "₹", "rupees", "annual", "joining", "फीस", "शुल्क", "रुपये"))


def went_quiet_after(caller: NoisyCaller, mark: float, quiet: float = 0.4) -> float | None:
    """Seconds from `mark` until the agent's audio fell silent for `quiet` seconds, if it did."""
    since = None
    for at, voiced in caller.agent_voiced:
        if at < mark:
            continue
        if voiced:
            since = None
        elif since is None:
            since = at
        elif at - since >= quiet:
            return since - mark
    return None


LINES = {
    "en": (
        "I travel a lot for work, and I earn about two lakh a month, salaried.",
        "Sorry, wait. What is the annual fee on that card?",
        vc.EN_VOICE,
    ),
    "hi": (
        "मुझे travel के लिए एक credit card चाहिए। मेरी salary दो लाख है, salaried.",
        "रुकिए, एक मिनट। इस card की annual fee कितनी है?",
        vc.HI_VOICE,
    ),
}


async def run(echo: bool, breathing: bool, language: str = "en") -> bool:
    label = " + ".join(x for x, on in (("echo", echo), ("breathing", breathing)) if on) or "clean"
    print(f"\n=== noisy {language} call ({label}; echo gain {ECHO_GAIN}, breath {BREATH_LEVEL:.0f} every {BREATH_EVERY}s)", flush=True)
    need_text, barge_text, voice = LINES[language]
    need = vc.Line(language, need_text, voice)
    barge = vc.Line(language, barge_text, voice)
    clips = [await asyncio.to_thread(vc.synthesize, line) for line in (need, barge)]

    caller = NoisyCaller(echo, breathing)
    started = time.time()
    await caller.connect(f"call-{uuid.uuid4().hex[:8]}")
    if not await caller.wait_for("speaking", 60):
        print("  NOT PASSED: the agent never spoke", flush=True)
        await caller.hang_up()
        return False
    print(f"  agent answered {time.time() - started:.1f}s after dialling", flush=True)
    await caller.wait_for("listening", 60)

    print("  6 s of silence, breathing only", flush=True)
    await asyncio.sleep(6)

    await caller.say_line(clips[0])
    print(f"  caller: {need.text}", flush=True)
    await caller.wait_for("speaking", 30)
    answer_started = time.time()
    await asyncio.sleep(2.5)  # cut in while the agent is mid-answer
    barge_mark = time.time()
    talking_at_barge = caller.state == "speaking"
    await caller.say_line(clips[1])
    print(f"  caller cuts in {barge_mark - answer_started:.1f}s into the answer "
          f"(agent {'talking' if talking_at_barge else 'NOT talking'}): {barge.text}", flush=True)
    await caller.wait_for_reply()
    await asyncio.sleep(1)
    print("  6 s of silence, breathing only", flush=True)
    await asyncio.sleep(6)
    await caller.hang_up()

    # What the agent heard that the caller never said.
    def near_real_speech(at: float) -> bool:
        return any(start - 0.3 <= at <= end + 3.5 for start, end in caller.spoken)

    phantoms = [text for at, text in caller.heard if not near_real_speech(at)]
    replies = [(at, text) for at, text in caller.said]
    after_barge = " ".join(text for at, text in replies if at >= barge_mark)
    # A reply starts with "thinking". One that does not follow a line the caller said was
    # answering something nobody said. Speaking again after listening, with no thinking in
    # between, is a pause mid-sentence that the agent then took back.
    first_line = caller.spoken[0][0] if caller.spoken else float("inf")
    unprompted = [
        at for at, state in caller.timeline
        if state == "thinking" and at >= first_line and not any(-0.5 <= at - end <= 8 for _, end in caller.spoken)
    ]
    states = [state for _, state in caller.timeline]
    pauses = sum(1 for a, b, c in zip(states, states[1:], states[2:]) if (a, b, c) == ("speaking", "listening", "speaking"))
    for at, text in caller.heard:
        tag = "" if near_real_speech(at) else "   <- PHANTOM"
        print(f"    heard {at - started:5.1f}s: {text[:90]}{tag}", flush=True)
    for at, text in replies:
        print(f"    agent {at - started:5.1f}s: {text[:110]}", flush=True)
    stop_delay = went_quiet_after(caller, barge_mark)
    print(f"  barge-in: agent went quiet {f'{stop_delay:.1f}s after the caller cut in' if stop_delay is not None else 'NEVER'}; "
          f"answered the fee question: {mentions_fee(after_barge)}", flush=True)
    stopped_in_time = stop_delay is not None and stop_delay <= 2.5
    ok = (not phantoms and not unprompted and pauses <= 1 and mentions_fee(after_barge)
          and talking_at_barge and stopped_in_time)
    print(f"  phantom words heard: {len(phantoms)} | replies to nothing: {len(unprompted)} | "
          f"pauses mid-sentence: {pauses}", flush=True)
    print("  PASS" if ok else "  NOT PASSED", flush=True)
    return ok


async def main() -> int:
    global DIAL_LANGUAGE
    language = "hi" if "--hindi" in sys.argv else "en"
    DIAL_LANGUAGE = language if language != "en" else None
    modes = [(True, True)]
    if "--clean-too" in sys.argv:
        modes.insert(0, (False, False))
    results = [await run(echo, breathing, language) for echo, breathing in modes]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
