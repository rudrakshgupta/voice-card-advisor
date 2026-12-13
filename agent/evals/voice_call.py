"""A synthetic caller: a spoken end-to-end check that needs no microphone.

It joins a real call on LiveKit, speaks sentences synthesized with Sarvam's voices into it
the way a microphone would, and prints what the agent heard, which language it chose, which
voice it answered in and what it said. Typed checks (run_scenarios.py) cannot show what the
live speech-to-text does with a second language in the same call. This can.

    python evals/voice_call.py                 # every scripted call
    python evals/voice_call.py tamil switch    # only the named ones

It needs SARVAM_API_KEY and the three LIVEKIT_ values in agent/.env.local, and the agent
running: deployed on LiveKit Cloud, or `python agent.py dev` on this machine.

Synthesized speech is cleaner than a person on a phone line, so a pass here shows the
pipeline works, not how well it copes with accents and noise.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import sys
import time
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env.local")

from livekit import api, rtc  # noqa: E402

AGENT_NAME = os.getenv("AGENT_NAME", "card-advisor")
UI_TOPIC = "advisor.ui"
RATE = 16000
FRAME = RATE // 50  # 20 ms

# The Unicode block each language is written in, to check the reply's script.
SCRIPT_BLOCK = {
    "hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "pa": (0x0A00, 0x0A7F),
    "gu": (0x0A80, 0x0AFF), "od": (0x0B00, 0x0B7F), "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F),
    "kn": (0x0C80, 0x0CFF), "ml": (0x0D00, 0x0D7F),
}


@dataclass
class Line:
    language: str  # the language the caller speaks, and so the language the reply should be in
    text: str
    voice: tuple[str, str, str]  # Sarvam model, speaker and language code used to speak the line


@dataclass
class Call:
    name: str
    about: str
    lines: list[Line] = field(default_factory=list)


V4, V3 = "bulbul:v4-flash", "bulbul:v3"
EN_VOICE = (V4, "dev_en_conversational", "en-IN")
HI_VOICE = (V4, "amit_hi_conversational", "hi-IN")

CALLS = [
    Call("english", "An English caller.", [
        Line("en", "I travel a lot for work, and I earn about two lakh a month, salaried.", EN_VOICE),
        Line("en", "What is the annual fee on that card?", EN_VOICE),
    ]),
    Call("hindi", "A Hindi caller from the first word.", [
        Line("hi", "मुझे fuel के लिए एक credit card चाहिए। मेरी salary चालीस हज़ार है, salaried.", HI_VOICE),
        Line("hi", "इस card की annual fee कितनी है?", HI_VOICE),
    ]),
    Call("switch", "Opens in English, then switches to Hindi: the case the live transcriber writes in Roman letters.", [
        Line("en", "Hello, I am looking for a new credit card.", EN_VOICE),
        Line("hi", "मुझे fuel के लिए एक credit card चाहिए। मेरी salary चालीस हज़ार है, salaried.", HI_VOICE),
        Line("hi", "इस card की annual fee कितनी है?", HI_VOICE),
    ]),
    Call("ask_hindi", "Asks in English to be spoken to in Hindi, then speaks Hindi: answered in Hindi from that reply on.", [
        Line("hi", "Can you talk to me in Hindi?", EN_VOICE),
        Line("hi", "मुझे travel के लिए एक credit card चाहिए। मेरी salary दो लाख है, salaried.", HI_VOICE),
    ]),
    Call("pause", "A real caller's words, with the pause they took mid-thought: the agent must not cut in.", [
        Line("en", "Before getting into where I spend each month, I want to talk about what cards I currently have. "
                   "I have a HDFC Paytm card. [pause 0.8] Which I have been using for almost eight years, and the "
                   "current credit limit for that is around one lakh thirty thousand.", EN_VOICE),
        Line("en", "I want to upgrade that.", EN_VOICE),
    ]),
    Call("trail_off", "Trails off on 'and', then finishes: one reply, to the whole sentence.", [
        Line("en", "I already have a credit card and [pause 1.7] I want to upgrade it to something better.", EN_VOICE),
    ]),
    Call("tamil", "A Tamil caller.", [
        Line("ta", "எனக்கு travel-க்கு ஒரு credit card வேண்டும். என் சம்பளம் மாதம் இரண்டு லட்சம், salaried.", (V4, "vijay_ta_narration", "ta-IN")),
        Line("ta", "இந்த card-க்கு annual fee எவ்வளவு?", (V4, "vijay_ta_narration", "ta-IN")),
    ]),
    Call("bengali", "A Bengali caller.", [
        Line("bn", "আমি বেশিরভাগ online shopping করি। আমার মাসিক আয় ষাট হাজার টাকা, salaried।", (V4, "arnab_bn_conversation", "bn-IN")),
    ]),
    Call("marathi", "A Marathi caller: same script as Hindi.", [
        Line("mr", "मला fuel साठी एक credit card हवे आहे. माझा पगार महिन्याला चाळीस हजार आहे, salaried.", (V4, "nilesh_mr_conversation", "mr-IN")),
    ]),
    Call("telugu", "A Telugu caller.", [
        Line("te", "నాకు fuel కోసం ఒక credit card కావాలి. నా జీతం నెలకు నలభై వేలు, salaried.", (V4, "tarun_te_narration", "te-IN")),
    ]),
    Call("malayalam", "A Malayalam caller: answered by the Bulbul v3 voice.", [
        Line("ml", "ഞാൻ കൂടുതലും online shopping ആണ് ചെയ്യുന്നത്. എന്റെ ശമ്പളം മാസം അറുപതിനായിരം രൂപയാണ്, salaried.", (V3, "rahul", "ml-IN")),
    ]),
    Call("kannada", "A Kannada caller.", [
        Line("kn", "ನಾನು ಹೆಚ್ಚಾಗಿ online shopping ಮಾಡುತ್ತೇನೆ. ನನ್ನ ಸಂಬಳ ತಿಂಗಳಿಗೆ ಅರವತ್ತು ಸಾವಿರ, salaried.", (V4, "chetan_kn_conversation", "kn-IN")),
    ]),
    Call("gujarati", "A Gujarati caller.", [
        Line("gu", "હું મોટાભાગે online shopping કરું છું. મારો પગાર મહિને સાઠ હજાર છે, salaried.", (V4, "bhavik_gu_conversation", "gu-IN")),
    ]),
    Call("punjabi", "A Punjabi caller: answered by the Bulbul v3 voice.", [
        Line("pa", "ਮੈਂ ਜ਼ਿਆਦਾਤਰ online shopping ਕਰਦਾ ਹਾਂ। ਮੇਰੀ ਤਨਖਾਹ ਮਹੀਨੇ ਦੀ ਸੱਠ ਹਜ਼ਾਰ ਹੈ, salaried.", (V4, "anand_pa_conversation", "pa-IN")),
    ]),
    Call("odia", "An Odia caller: answered by the Bulbul v3 voice.", [
        Line("od", "ମୁଁ ଅଧିକାଂଶ online shopping କରେ। ମୋର ଦରମା ମାସକୁ ଷାଠିଏ ହଜାର ଟଙ୍କା, salaried.", (V3, "rahul", "od-IN")),
    ]),
]


PAUSE = re.compile(r"\[pause ([\d.]+)\]")


def synthesize(line: Line) -> np.ndarray:
    """The line as audio. "[pause 0.8]" inside the text becomes that many seconds of silence."""
    parts = PAUSE.split(line.text)  # text, seconds, text, seconds, ...
    audio = [_speak(parts[0].strip(), line.voice)]
    for seconds, text in zip(parts[1::2], parts[2::2]):
        audio.append(np.zeros(int(float(seconds) * RATE), dtype=np.int16))
        audio.append(_speak(text.strip(), line.voice))
    return np.concatenate(audio)


def _speak(text: str, voice: tuple[str, str, str]) -> np.ndarray:
    model, speaker, code = voice
    body = {"text": text, "target_language_code": code, "speaker": speaker, "model": model,
            "speech_sample_rate": RATE, "output_audio_codec": "wav"}
    request = urllib.request.Request(
        "https://api.sarvam.ai/text-to-speech",
        data=json.dumps(body).encode("utf-8"),
        headers={"api-subscription-key": os.environ["SARVAM_API_KEY"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        audios = json.loads(response.read())["audios"]
    clips = []
    for b64 in audios:
        with wave.open(io.BytesIO(base64.b64decode(b64))) as w:
            clips.append(np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16))
    return np.concatenate(clips)


def token_for(room_name: str) -> str:
    return (
        api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
        .with_identity(f"synthetic-{room_name}")
        .with_name("Synthetic caller")
        .with_grants(api.VideoGrants(room_join=True, room=room_name, can_publish=True, can_subscribe=True, can_publish_data=True))
        .with_room_config(api.RoomConfiguration(
            agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME)], max_participants=2, empty_timeout=30, departure_timeout=10,
        ))
        .to_jwt()
    )


class Caller:
    """One call: a microphone track fed with synthesized speech, and a record of what came back."""

    def __init__(self) -> None:
        self.room = rtc.Room()
        # A short queue, so audio leaves as it is fed. With the default one-second queue the
        # caller's words reach the call a second after this script thinks they did, and every
        # timing below is off by that much.
        self.source = rtc.AudioSource(RATE, 1, queue_size_ms=60)
        self.pending = np.zeros(0, dtype=np.int16)
        self.events: list[dict] = []  # the agent's own events, as the web console receives them
        self.heard: list[tuple[float, str]] = []  # final transcripts of the caller's speech
        self.said: list[tuple[float, str]] = []  # the agent's replies
        self.state = "connecting"
        self.timeline: list[tuple[float, str]] = []  # when the agent started speaking, thinking, listening
        self.state_changed = asyncio.Event()
        self.agent_identity: str | None = None
        self.microphone_sid: str | None = None
        self._tasks: set[asyncio.Task] = set()
        self._running = True

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _pump(self) -> None:
        """Feed the microphone in real time: queued speech if there is any, silence otherwise."""
        silence = np.zeros(FRAME, dtype=np.int16)
        while self._running:
            if len(self.pending) >= FRAME:
                chunk, self.pending = self.pending[:FRAME], self.pending[FRAME:]
            else:
                chunk, self.pending = silence, np.zeros(0, dtype=np.int16)
            await self.source.capture_frame(rtc.AudioFrame(chunk.tobytes(), RATE, 1, FRAME))

    async def _read_ui(self, reader) -> None:
        try:
            self.events.append(json.loads(await reader.read_all()))
        except Exception:
            pass

    async def _read_transcript(self, reader) -> None:
        attributes = reader.info.attributes or {}
        text = (await reader.read_all()).strip()
        if not text:
            return
        if attributes.get("lk.transcription_final", "true") != "true":
            return
        # Both sides are transcribed. The track the text belongs to says whose words they are.
        if attributes.get("lk.transcribed_track_id") == self.microphone_sid:
            self.heard.append((time.time(), text))  # the caller's speech, as the agent heard it
        else:
            self.said.append((time.time(), text))

    async def connect(self, room_name: str) -> None:
        @self.room.on("participant_attributes_changed")
        def _on_attributes(changed: dict, participant) -> None:
            if "lk.agent.state" in changed:
                self.agent_identity = participant.identity
                self.state = changed["lk.agent.state"]
                self.timeline.append((time.time(), self.state))
                self.state_changed.set()

        self.room.register_text_stream_handler(UI_TOPIC, lambda reader, _: self._spawn(self._read_ui(reader)))
        self.room.register_text_stream_handler("lk.transcription", lambda reader, _: self._spawn(self._read_transcript(reader)))
        await self.room.connect(os.environ["LIVEKIT_URL"], token_for(room_name))
        track = rtc.LocalAudioTrack.create_audio_track("microphone", self.source)
        publication = await self.room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        self.microphone_sid = publication.sid
        self._spawn(self._pump())

    async def wait_for(self, wanted: str, timeout: float) -> bool:
        deadline = time.time() + timeout
        while self.state != wanted:
            self.state_changed.clear()
            try:
                await asyncio.wait_for(self.state_changed.wait(), max(0.1, deadline - time.time()))
            except asyncio.TimeoutError:
                return self.state == wanted
        return True

    async def wait_for_reply(self, timeout: float = 45) -> None:
        """The agent speaks, then goes back to listening."""
        await self.wait_for("speaking", timeout)
        await self.wait_for("listening", timeout)
        await asyncio.sleep(1.0)  # let the last transcript and events arrive

    async def speak(self, pcm: np.ndarray) -> None:
        self.pending = np.concatenate([self.pending, pcm])
        await asyncio.sleep(len(pcm) / RATE + 0.2)

    async def hang_up(self) -> dict:
        summary: dict = {}
        if self.agent_identity:
            try:
                reply = await self.room.local_participant.perform_rpc(
                    destination_identity=self.agent_identity, method="end_call", payload="", response_timeout=20,
                )
                summary = json.loads(reply) if reply else {}
            except Exception as exc:
                summary = {"error": f"{type(exc).__name__}: {exc}"}
        self._running = False
        await asyncio.sleep(0.2)
        await self.room.disconnect()
        return summary


def in_script(text: str, language: str) -> bool:
    letters = [ord(ch) for ch in text if 0x0900 <= ord(ch) <= 0x0D7F and ord(ch) not in (0x0964, 0x0965)]
    if language == "en":
        return not letters
    lo, hi = SCRIPT_BLOCK[language]
    return bool(letters) and all(lo <= point <= hi for point in letters)


async def run_call(call: Call) -> bool:
    print(f"\n=== {call.name}: {call.about}", flush=True)
    clips = [await asyncio.to_thread(synthesize, line) for line in call.lines]
    caller = Caller()
    room_name = f"call-{uuid.uuid4().hex[:8]}"
    started = time.time()
    await caller.connect(room_name)
    if not await caller.wait_for("speaking", 60):
        print("  NOT PASSED: the agent never joined or never spoke", flush=True)
        await caller.hang_up()
        return False
    print(f"  agent answered {time.time() - started:.1f}s after dialling", flush=True)
    await caller.wait_for("listening", 60)  # the greeting has finished
    await asyncio.sleep(0.5)

    ok = True
    for line, clip in zip(call.lines, clips):
        mark = time.time()
        await caller.speak(clip)
        await caller.wait_for_reply()
        heard = " ".join(text for at, text in caller.heard if at >= mark) or "(nothing)"
        reply = " ".join(text for at, text in caller.said if at >= mark) or "(nothing)"
        events = [e for e in caller.events if e.get("ts", 0) >= mark]
        label = next((e["code"] for e in reversed(events) if e.get("type") == "language"), None)
        chosen = next((e for e in reversed(caller.events) if e.get("type") == "reply_language"), None)
        reply_language = chosen["code"] if chosen else "en"
        tools = [e.get("name") for e in events if e.get("type") == "tool"]
        latency = next((e.get("e2e") for e in reversed(events) if e.get("type") == "latency" and e.get("e2e")), None)
        # Turn-taking: did the agent start talking while the caller was still going, and how
        # long after the caller's last word did it begin?
        ended = mark + len(clip) / RATE
        cut_in = any(state == "speaking" and mark + 0.3 < at < ended - 0.1 for at, state in caller.timeline)
        began = next((at for at, state in caller.timeline if state == "speaking" and at >= ended - 0.1), None)
        replies = sum(1 for at, state in caller.timeline if state == "speaking" and at >= mark)
        good = reply_language == line.language and in_script(reply, line.language) and not cut_in
        ok = ok and good
        print(f"  caller ({line.language}): {PAUSE.sub(lambda m: f'<{m.group(1)}s pause>', line.text)}", flush=True)
        print(f"    heard as : {heard[:110]}" + (f"   [transcriber's label: {label}]" if label else ""), flush=True)
        if chosen:
            print(f"    reply in : {chosen.get('name')} | voice {chosen.get('voice')} on {chosen.get('tts')} | listening {chosen.get('listening')}", flush=True)
        else:
            print("    reply in : English (default voice)", flush=True)
        print(f"    agent    : {reply[:200]}", flush=True)
        # Synthesized clips end in a little silence, so the wait is measured from the last
        # sample that is not silent.
        loud = np.nonzero(np.abs(clip) > 500)[0]
        last_word = mark + (int(loud[-1]) if len(loud) else len(clip)) / RATE
        gap = f"{began - last_word:.1f}s after the caller's last word" if began else "never"
        if latency:
            gap += f" (the agent's own measure: {latency:.2f}s after it judged the turn over)"
        verdict = "ok" if good else ("CUT IN WHILE THE CALLER WAS SPEAKING" if cut_in else "WRONG LANGUAGE OR SCRIPT")
        print(f"    tools {tools or 'none'} | began speaking {gap} | spoke {replies} time(s) | {verdict}", flush=True)
    summary = await caller.hang_up()
    if summary:
        print(f"  call summary: {summary.get('disposition', summary.get('error'))} | card {summary.get('recommended_card')}", flush=True)
    print("  PASS" if ok else "  NOT PASSED", flush=True)
    return ok


async def main() -> int:
    missing = [k for k in ("SARVAM_API_KEY", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET") if not os.getenv(k)]
    if missing:
        print(f"Missing in agent/.env.local: {', '.join(missing)}")
        return 2
    wanted = set(sys.argv[1:])
    calls = [c for c in CALLS if not wanted or c.name in wanted]
    passed = 0
    for call in calls:
        try:
            passed += await run_call(call)
        except Exception as exc:
            print(f"  ERROR (not a behaviour failure): {type(exc).__name__}: {exc}", flush=True)
    print(f"\n{passed}/{len(calls)} spoken calls passed against agent '{AGENT_NAME}'")
    return 0 if passed == len(calls) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
