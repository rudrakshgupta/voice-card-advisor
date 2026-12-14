"""Credit card voice agent: the entry point and the voice pipeline.

One call flows through three Sarvam models, orchestrated by LiveKit Agents:

    customer audio --> Saaras v4 (speech to text, also detects end of turn)
                   --> Sarvam 105B conversations (decides what to say, calls tools)
                   --> Bulbul v4 Flash (text to speech) --> agent audio

LiveKit Agents is the harness: it moves audio over WebRTC, streams between the
three models, handles interruptions (barge-in), runs the tool calls the LLM
asks for, and keeps the conversation history.

Run locally:   python agent.py dev        (connects to LiveKit Cloud, serves browser calls)
               python agent.py console    (talk to it in this terminal, no browser)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    AgentServer,
    AgentSession,
    APIConnectOptions,
    JobContext,
    JobProcess,
    SessionConnectOptions,
    TurnHandlingOptions,
    cli,
    metrics,
)
from livekit.plugins import sarvam

import kb
import language_id
import statement
from leads import LeadStore
from prompts import AGENT_NAME as ADVISOR, BANK_NAME, GREETING, LANGUAGES
from sales_agent import CallState, CardSalesAgent
from summary import build_summary
from ui import UiChannel, redact
from voices import TTS_LANGUAGE, TTS_MODEL, TTS_SPEAKER, listen_code_for, spoken_languages, voice_for

load_dotenv(Path(__file__).parent / ".env.local")
load_dotenv(Path(__file__).parent / ".env")

logger = logging.getLogger("advisor")
logger.setLevel(logging.INFO)

# The web app asks LiveKit to dispatch an agent with this exact name into each new room.
AGENT_NAME = os.getenv("AGENT_NAME", "card-advisor")

STT_MODEL = "saaras:v4"
STT_LANGUAGE = os.getenv("STT_LANGUAGE", "auto")  # auto-detect across Indian languages; or a code such as hi-IN
STT_MODE = os.getenv("STT_MODE", "codemix")  # keeps English words in Latin script inside Indian-language speech
# The voices, one per reply language, are in voices.py. The call opens in the default one.
TTS_PACE = float(os.getenv("TTS_PACE", "1.0"))
# Silence after the caller's last word before the agent may answer. At 0.25 s she cut in on people
# who paused to think; a first spoken test by a person said so plainly.
ENDPOINT_SECONDS = float(os.getenv("ENDPOINT_SECONDS", "1.0"))
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "sarvam").lower()
LLM_MODEL = os.getenv("LLM_MODEL", "sarvam-105b-conversations")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.4"))
SUMMARY_MODEL = os.getenv("SUMMARY_MODEL", "sarvam-105b")
MAX_CALL_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "480"))  # hard cap per call: cost control on a public link
MAX_CALLS_PER_DAY = int(os.getenv("MAX_CALLS_PER_DAY", "150"))  # daily budget; needs the shared store

# Card and banking words the recogniser should favour, built from the selected bank's
# catalogue. Sarvam suggests about ten.
KEYTERMS = kb.stt_keyterms()


def build_llm():
    """The conversation model. Sarvam by default; one env var swaps it for comparison."""
    if LLM_PROVIDER == "openai":
        from livekit.plugins import openai

        if not os.getenv("LLM_MODEL"):
            raise RuntimeError("Set LLM_MODEL when LLM_PROVIDER=openai")
        return openai.LLM(model=LLM_MODEL, temperature=LLM_TEMPERATURE)
    return sarvam.LLM(model=LLM_MODEL, temperature=LLM_TEMPERATURE)


def setup(proc: JobProcess) -> None:
    """Runs once per worker process, before any call.

    The speech models are built here so a bad setting (unknown voice, wrong
    language code) stops the worker at start-up instead of failing a caller.
    """
    proc.userdata["stt"] = sarvam.STTRealtime(
        model=STT_MODEL,
        language=STT_LANGUAGE,
        mode=STT_MODE,
        stream_type="fast",  # partial transcripts every 500 ms; these drive barge-in
        endpointing="vad",  # Sarvam's server decides when the customer started and stopped
        sample_rate=16000,
        vad_min_silence_ms=400,  # silence that ends a turn: 300 is snappier but cuts people off
        keyterms=KEYTERMS,
    )
    proc.userdata["tts"] = sarvam.TTS(
        model=TTS_MODEL,
        speaker=TTS_SPEAKER,
        target_language_code=TTS_LANGUAGE,
        speech_sample_rate=24000,
        output_audio_codec="linear16",  # raw audio, skips an mp3 decode on every chunk
        min_buffer_size=30,  # start speaking after 30 characters instead of 50
        pace=TTS_PACE,
    )
    proc.userdata["stt"].on("metrics_collected", metrics.log_metrics)
    proc.userdata["tts"].on("metrics_collected", metrics.log_metrics)


server = AgentServer(setup_fnc=setup)


def explain_error(stage: str, exc: BaseException) -> str:
    """Turn a provider failure into something a person can act on.

    These are API errors: the request to a model failed. They are different from
    model errors (a wrong answer or a wrong tool call), which raise nothing and
    show up only in the transcript and the tool log.
    """
    status = getattr(exc, "status_code", None)
    text = str(exc).lower()
    if status in (401, 403) or "api key" in text or "unauthor" in text:
        return "The provider rejected the API key. Check SARVAM_API_KEY."
    if status == 402 or "insufficient_quota" in text or "credit" in text:
        return "The Sarvam account is out of credits. Top it up."
    if status in (429, 1003) or "rate limit" in text:
        return "Rate limit or quota reached at the provider."
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "timeout" in text or "timed out" in text:
        return f"The {stage} request timed out. Check the network path to the provider."
    if status and int(status) >= 500 or status in (1011, 1013):
        return "The provider had a temporary server problem."
    return f"The {stage} request failed."


def chosen_language(ctx: JobContext) -> str | None:
    """The language picked on the page before the call, or None for English.

    It arrives as the agent dispatch metadata the token route wrote, which only
    ever contains a code the route itself matched against LANGUAGES. Anything
    else here is ignored rather than trusted.
    """
    raw = getattr(ctx.job, "metadata", "") or ""
    if not raw:
        return None
    try:
        code = json.loads(raw).get("language")
    except (ValueError, AttributeError):
        logger.warning("ignoring unreadable job metadata")
        return None
    if code in LANGUAGES and code != "en":
        return code
    return None


def open_in(language: str) -> str:
    """What to tell the model when the call is to open in a language other than English.

    The fixed English greeting carries the concept-demo disclosure word for word.
    When the customer has asked for another language, that disclosure has to be
    made in their language instead, so it is spelled out here rather than left to
    the model to remember.
    """
    name = LANGUAGES[language][0]
    # Each part is listed on its own: given them as one clause, the model once dropped
    # "not a bank service" from the Hindi greeting.
    return (
        f"Greet the customer in {name}, in its own script; product words may stay in English. "
        "Say all five of these, in this order, and nothing else: "
        f"1. you are {ADVISOR}, an AI assistant; "
        f"2. this is an independent concept demo for {BANK_NAME} credit cards; "
        f"3. it is not a {BANK_NAME} service; "
        "4. the card details are sample data; "
        "5. ask what they need today: a new card, an upgrade, or a question about the cards."
    )


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext) -> None:
    ctx.log_context_fields = {"room": ctx.room.name}
    ctx.proc.userdata["tts"].prewarm()  # open the TTS socket now, not on the first sentence

    session = AgentSession(
        stt=ctx.proc.userdata["stt"],
        llm=build_llm(),
        tts=ctx.proc.userdata["tts"],
        vad=None,  # Sarvam's speech-to-text runs voice detection server-side; a second one would disagree with it
        turn_handling=TurnHandlingOptions(
            turn_detection="stt",
            endpointing={"mode": "fixed", "min_delay": ENDPOINT_SECONDS, "max_delay": 3.0},
            interruption={
                "enabled": True,
                "mode": "vad",
                # One word can stop the agent, because echo.py has already screened what is heard
                # while it talks: only three words of the caller's own, or "sorry", "wait" or
                # "ruko", louder than the agent's echo, get this far. Without that screen, a breath
                # written down as "Yes." cut the agent off mid-sentence on a phone.
                "min_words": 1,
                "false_interruption_timeout": 1.0,  # if a pause was a false alarm, carry on sooner
                "resume_false_interruption": True,
            },
            preemptive_generation={"enabled": True},  # start the LLM before the turn is fully committed
        ),
        aec_warmup_duration=3.0,  # open mic plus speakers: let echo cancellation settle
        user_away_timeout=20.0,
        max_tool_steps=3,
        conn_options=SessionConnectOptions(
            stt_conn_options=APIConnectOptions(timeout=5.0),
            llm_conn_options=APIConnectOptions(max_retry=1, timeout=8.0),
            tts_conn_options=APIConnectOptions(max_retry=1, timeout=5.0),
            max_unrecoverable_errors=3,
        ),
    )

    ui = UiChannel(ctx.room)
    store = LeadStore()
    state = CallState()
    summary_llm = sarvam.LLM(model=SUMMARY_MODEL) if os.getenv("SARVAM_API_KEY") else None
    ending = {"started": False, "summary_task": None, "nudges": 0}

    # ------------------------------------------------------------------ ending a call

    async def finalize(reason: str) -> dict:
        """Write the call summary once, however the call ended."""
        if ending["summary_task"] is None:

            async def _run() -> dict:
                result = await build_summary(session.history, state, summary_llm, reason=reason)
                try:
                    await store.save("call_summary", ctx.room.name, **result)
                except Exception:
                    pass  # already logged by the store
                ui.emit("summary", **result)
                await ui.flush()
                return result

            ending["summary_task"] = asyncio.create_task(_run())
        return await asyncio.shield(ending["summary_task"])

    async def hang_up(reason: str, *, drain: bool = True) -> None:
        """The agent ends the call: finish speaking, summarise, then drop the room."""
        if ending["started"]:
            return
        ending["started"] = True
        ui.emit("ending", reason=reason)
        session.shutdown(drain=drain)
        await finalize(reason)
        await asyncio.sleep(0.8)  # let the summary reach the browser before the room goes away
        try:
            await ctx.delete_room()  # disconnects the customer's browser
        except Exception as exc:
            logger.warning("could not delete room: %s", exc)
        ctx.shutdown(reason)

    # ------------------------------------------------------------------ what the page shows

    @session.on("conversation_item_added")
    def _on_item(ev) -> None:
        item = ev.item
        m = getattr(item, "metrics", None)
        if not m or getattr(item, "type", None) != "message":
            return
        if item.role == "assistant" and (m.get("e2e_latency") is not None or m.get("llm_node_ttft") is not None):
            ui.emit(
                "latency",
                e2e=m.get("e2e_latency"),  # customer stopped speaking -> agent started speaking (voice turns only)
                llm_ttft=m.get("llm_node_ttft"),  # LLM time to first token
                tts_ttfb=m.get("tts_node_ttfb"),  # first text -> first audio
            )
        elif item.role == "user" and m.get("end_of_turn_delay") is not None:
            ui.emit(
                "latency_user",
                transcription_delay=m.get("transcription_delay"),
                end_of_turn_delay=m.get("end_of_turn_delay"),
            )

    @session.on("function_tools_executed")
    def _on_tools(ev) -> None:
        for call, output in zip(ev.function_calls, ev.function_call_outputs):
            ui.emit(
                "tool",
                name=call.name,
                args=redact(call.arguments or ""),
                ok=not (output and output.is_error),
            )

    @session.on("user_input_transcribed")
    def _on_transcript(ev) -> None:
        if ev.is_final and ev.language and str(ev.language) != state.language:
            state.language = str(ev.language)
            ui.emit("language", code=state.language)

    @session.on("error")
    def _on_error(ev) -> None:
        err = ev.error
        stage = {"stt_error": "speech-to-text", "llm_error": "LLM", "tts_error": "text-to-speech"}.get(
            getattr(err, "type", ""), "pipeline"
        )
        cause = getattr(err, "error", err)
        logger.error("%s error (recoverable=%s): %r", stage, getattr(err, "recoverable", None), cause)
        ui.emit(
            "error",
            stage=stage,
            hint=explain_error(stage, cause),
            detail=redact(str(cause))[:300],
            recoverable=bool(getattr(err, "recoverable", False)),
        )

    @session.on("agent_false_interruption")
    def _on_false_interruption(ev) -> None:
        logger.info("false interruption (resumed=%s)", ev.resumed)

    @session.on("user_state_changed")
    def _on_user_state(ev) -> None:
        # Silence for user_away_timeout seconds: check in once, then end the call.
        if ev.new_state != "away" or ending["started"]:
            return
        ending["nudges"] += 1
        if ending["nudges"] == 1:
            session.generate_reply(
                instructions="The customer has been silent for a while. Ask in one short "
                "sentence, in the language they were using, whether they are still there."
            )
        else:
            asyncio.create_task(hang_up("customer_silent"))

    @session.on("close")
    def _on_close(ev) -> None:
        # Covers the customer closing the tab: still write the summary, then stop the job.
        async def _after_close() -> None:
            await finalize(getattr(ev.reason, "value", str(ev.reason)))
            if not ending["started"]:
                ctx.shutdown("session closed")

        asyncio.create_task(_after_close())

    # ------------------------------------------------------------------ start

    # ------------------------------------------------------------------ voice and hearing follow the reply language

    tts = ctx.proc.userdata["tts"]
    stt_engine = ctx.proc.userdata["stt"]
    voice = {"now": (TTS_MODEL, TTS_SPEAKER, TTS_LANGUAGE)}
    listening = {"now": STT_LANGUAGE}
    tts.update_options(model=TTS_MODEL, speaker=TTS_SPEAKER, target_language_code=TTS_LANGUAGE)

    def speak_in(language: str) -> None:
        """Called before each reply with the language chosen for it.

        Switches the voice to match. It also pins the live speech-to-text to that language:
        left on auto-detect, the stream settles on one language and then writes every other
        one in Roman letters. Back in English it returns to auto-detect, so that a later
        switch can be heard.
        """
        changed = False
        wanted = voice_for(language)
        if wanted != voice["now"]:
            model, speaker, code = wanted
            try:
                tts.update_options(model=model, speaker=speaker, target_language_code=code)
                voice["now"] = wanted
                changed = True
            except Exception:
                # Keep the current voice rather than drop the call: the reply is still spoken.
                logger.exception("could not switch the voice for %s", language)
        listen = listen_code_for(language)
        if STT_LANGUAGE == "auto" and listen != listening["now"]:  # an operator-fixed language is left alone
            try:
                stt_engine.update_options(language=listen)
                listening["now"] = listen
                changed = True
            except Exception:
                logger.exception("could not set the listening language for %s", language)
        if changed:
            logger.info("reply language %s: voice %s on %s, listening %s", language, voice["now"][1], voice["now"][0], listening["now"])
            ui.emit(
                "reply_language",
                code=language,
                name=LANGUAGES[language][0],
                voice=voice["now"][1],
                tts=voice["now"][0],
                listening=listening["now"],
            )

    agent = CardSalesAgent(
        room_name=ctx.room.name,
        store=store,
        ui=ui,
        state=state,
        on_end_call=lambda: hang_up("agent_ended"),
        on_reply_language=speak_in,
        identify_language=language_id.identify,
    )
    ctx.add_shutdown_callback(language_id.aclose)
    await session.start(agent=agent, room=ctx.room)

    async def rpc_end_call(data: rtc.RpcInvocationData) -> str:
        """The page's End button calls this, and gets the call summary back to display."""
        ending["started"] = True
        session.shutdown(drain=False)
        result = await finalize("customer_ended")

        async def _leave() -> None:
            await asyncio.sleep(1.0)  # let this RPC response reach the browser first
            try:
                await ctx.delete_room()
            except Exception:
                pass
            ctx.shutdown("customer ended the call")

        asyncio.create_task(_leave())
        return json.dumps(result, ensure_ascii=False)

    try:
        ctx.room.local_participant.register_rpc_method("end_call", rpc_end_call)
    except Exception as exc:  # console mode has no real room
        logger.debug("rpc not registered: %s", exc)

    # ------------------------------------------------------------------ a statement the customer shares

    async def read_statement(reader: rtc.ByteStreamReader) -> None:
        """The customer pressed "Share a statement" and agreed to it being read.

        The file comes over the call's own connection, is held in memory only, and is
        reduced to totals by category. Nothing from it is logged or stored.
        """
        ui.emit("statement", status="reading")
        data = bytearray()
        try:
            async for chunk in reader:
                data.extend(chunk)
                if len(data) > statement.MAX_BYTES:
                    raise statement.StatementError("too_large")
            totals = await asyncio.to_thread(statement.summarise, reader.info.name or "", bytes(data))
        except statement.StatementError as err:
            logger.info("statement not usable: %s", err.code)
            ui.emit("statement", status="failed", reason=str(err))
            session.generate_reply(
                instructions=f"The customer tried to share a statement, but it could not be used: {err} "
                "Apologise in one sentence, suggest a CSV export or a text-based PDF, and carry on by "
                "asking where they spend the most."
            )
            return
        except Exception:
            logger.exception("statement handling failed")
            ui.emit("statement", status="failed", reason="The file could not be read.")
            return
        finally:
            data.clear()

        logger.info("statement read: %s transactions over %s month(s)", totals["transactions"], totals["months"])
        state.statement = totals
        ui.emit("statement", status="done", **totals)
        ui.emit(
            "tool",
            name="read_statement",
            args=json.dumps({"transactions": totals["transactions"], "months": totals["months"], "top": totals["top"]}),
            ok=True,
        )
        # The card is picked in code from the totals; the model only says it.
        reply = session.generate_reply(instructions=agent.after_statement())
        reply.add_done_callback(lambda _: agent.statement_heard())

    def on_statement(reader: rtc.ByteStreamReader, participant_identity: str) -> None:
        asyncio.create_task(read_statement(reader))

    try:
        ctx.room.register_byte_stream_handler("statement", on_statement)
    except Exception as exc:
        logger.debug("statement handler not registered: %s", exc)

    # Daily budget for a public link: past it, say so and hang up before any model is used.
    calls_today = await store.count_call_today()
    if calls_today is not None and calls_today > MAX_CALLS_PER_DAY:
        logger.warning("daily call budget reached (%s calls)", calls_today)
        await session.say(
            "This demo has reached its call limit for today. Please try again tomorrow. Thank you.",
            allow_interruptions=False,
        )
        await hang_up("daily_budget")
        return

    ui.emit(
        "config",
        stt=STT_MODEL,
        llm=LLM_MODEL,
        tts=TTS_MODEL,
        voice=TTS_SPEAKER,
        languages=spoken_languages(),
        summary_model=SUMMARY_MODEL,
        lead_store=store.backend,
        max_call_seconds=MAX_CALL_SECONDS,
    )
    opening = chosen_language(ctx)
    if opening is None:
        session.say(GREETING)  # English: fixed wording, spoken the moment the call connects
    else:
        # The page asked for another language, so answer in it from the first word.
        state.reply_language = opening
        state.asked_language = opening  # holds even when the transcript comes back in Roman letters
        speak_in(opening)
        session.generate_reply(instructions=open_in(opening))

    async def rpc_set_language(data: rtc.RpcInvocationData) -> str:
        """The page's language button calls this mid-call.

        Someone who cannot follow the language being spoken cannot ask for another
        one out loud, so the page gives them a button instead. It does the same as
        the customer saying "Hindi mein baat karo": pins the language, switches the
        voice and what the agent listens for, and answers in it from the next word.
        """
        try:
            code = json.loads(data.payload or "{}").get("language")
        except ValueError:
            code = None
        if code not in LANGUAGES:
            return json.dumps({"ok": False})
        state.reply_language = code
        state.asked_language = code
        speak_in(code)
        name = LANGUAGES[code][0]
        session.interrupt()
        session.generate_reply(
            instructions=(
                f"The customer has just switched the call to {name} using a button on the page. "
                f"Reply only in {name} from now on, in its own script. Say one short sentence in "
                f"{name} confirming you will continue in {name}, then ask how you can help."
            )
        )
        return json.dumps({"ok": True, "language": code, "name": name})

    try:
        ctx.room.local_participant.register_rpc_method("set_language", rpc_set_language)
    except Exception as exc:  # console mode has no real room
        logger.debug("set_language rpc not registered: %s", exc)

    async def enforce_time_limit() -> None:
        await asyncio.sleep(max(MAX_CALL_SECONDS - 40, 30))
        if ending["started"]:
            return
        session.generate_reply(
            instructions="The call has reached its time limit. In one sentence, tell the customer "
            "you have to wrap up and state the next step, or offer a callback if nothing was agreed."
        )
        await asyncio.sleep(40)
        await hang_up("time_limit")

    limit_task = asyncio.create_task(enforce_time_limit())

    async def stop_timer() -> None:
        limit_task.cancel()

    ctx.add_shutdown_callback(stop_timer)


if __name__ == "__main__":
    cli.run_app(server)
