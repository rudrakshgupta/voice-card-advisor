'use client';

import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { useAgent, useSession, useSessionMessages } from '@livekit/components-react';
import { RoomEvent, TokenSource } from 'livekit-client';
import { UI_TOPIC, emptyCall, reduce, type Summary } from '@/lib/events';
import { ENGLISH } from '@/lib/languages';

const AGENT_NAME = process.env.NEXT_PUBLIC_AGENT_NAME ?? 'card-advisor';

// The browser never sees an API key. It asks our own server for a short-lived
// room token (see app/api/token/route.ts).
const tokenSource = TokenSource.endpoint('/api/token');

export type Phase = 'idle' | 'connecting' | 'live' | 'ending' | 'ended';
export type Stage = 'stt' | 'llm' | 'tts' | null;

/**
 * Everything about one voice call: connecting, the transcript, the events the
 * agent sends, and the controls. Both pages use it: the customer page shows a
 * little of this state, the console page shows all of it.
 */
export function useVoiceCall() {
  // The language picked on the page before the call. It reaches the agent as a
  // participant attribute the token route checks and forwards (app/api/token/route.ts),
  // so the first thing the customer hears is already in it.
  const [language, setLanguage] = useState(ENGLISH.code);

  const session = useSession(tokenSource, {
    agentName: AGENT_NAME,
    participantAttributes: { language },
    agentConnectTimeoutMilliseconds: 45_000, // a sleeping agent can take 10-20 s to wake
  });
  const agent = useAgent(session);
  const { messages, send } = useSessionMessages(session);
  const [call, dispatch] = useReducer(reduce, emptyCall);
  const [phase, setPhase] = useState<Phase>('idle');
  const [startError, setStartError] = useState<string | null>(null);
  const [micOn, setMicOn] = useState(true);
  const [micBlocked, setMicBlocked] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const room = session.room;

  // The session clears its messages when the room closes; keep a copy so the transcript stays readable.
  const [kept, setKept] = useState<typeof messages>([]);
  const latest = useRef(messages);
  useEffect(() => {
    latest.current = messages;
  }, [messages]);

  // Structured events from the agent: profile, recommendation, lead, tool calls, latency, errors.
  useEffect(() => {
    room.registerTextStreamHandler(UI_TOPIC, async (reader) => {
      try {
        dispatch({ kind: 'event', event: JSON.parse(await reader.readAll()) });
      } catch {
        // a malformed event must not break the call
      }
    });
    return () => room.unregisterTextStreamHandler(UI_TOPIC);
  }, [room]);

  // The agent can end the call itself (goodbye, time limit, silence): the room then closes.
  useEffect(() => {
    const onDisconnected = () => {
      if (latest.current.length > 0) setKept(latest.current);
      setPhase((p) => (p === 'live' || p === 'ending' ? 'ended' : p));
    };
    room.on(RoomEvent.Disconnected, onDisconnected);
    return () => {
      room.off(RoomEvent.Disconnected, onDisconnected);
    };
  }, [room]);

  useEffect(() => {
    if (phase !== 'live') return;
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [phase]);

  const start = useCallback(async () => {
    dispatch({ kind: 'reset' });
    setKept([]);
    setStartError(null);
    setSeconds(0);
    setPhase('connecting');

    // Ask for the microphone up front so a refusal is handled cleanly: the
    // call still starts and the visitor can type instead.
    let micOk = true;
    try {
      const probe = await navigator.mediaDevices.getUserMedia({ audio: true });
      probe.getTracks().forEach((t) => t.stop());
    } catch {
      micOk = false;
    }
    setMicBlocked(!micOk);
    setMicOn(micOk);

    try {
      await session.start({ tracks: { microphone: { enabled: micOk } } });
      setPhase('live');
    } catch (err) {
      setPhase('idle');
      // The token route answers with { error: "..." }; keep that sentence rather than the raw exception.
      const raw = err instanceof Error ? err.message : String(err);
      setStartError(raw.match(/"error":"([^"]+)"/)?.[1] ?? raw);
    }
  }, [session]);

  const end = useCallback(async () => {
    setPhase('ending');
    if (latest.current.length > 0) setKept(latest.current);
    try {
      if (agent.isConnected) {
        // Ask the agent to wrap up; it answers with the call summary.
        const raw = await room.localParticipant.performRpc({
          destinationIdentity: agent.identity,
          method: 'end_call',
          payload: '',
          responseTimeout: 14_000,
        });
        dispatch({ kind: 'summary', summary: JSON.parse(raw) as Summary });
      }
    } catch {
      // the summary is a bonus; never block hanging up on it
    }
    await session.end().catch(() => {});
    setPhase('ended');
  }, [agent, room, session]);

  const toggleMic = useCallback(async () => {
    const next = !micOn;
    try {
      await room.localParticipant.setMicrophoneEnabled(next);
      setMicOn(next);
    } catch {
      setMicBlocked(true);
    }
  }, [micOn, room]);

  /**
   * Send a statement to the agent over the call's own connection. It goes straight to the
   * agent process; it is not uploaded to this web server or stored anywhere.
   */
  const shareStatement = useCallback(
    async (file: File) => {
      if (phase !== 'live') return;
      dispatch({ kind: 'event', event: { type: 'statement', status: 'reading' } });
      try {
        await room.localParticipant.sendFile(file, { topic: 'statement' });
      } catch {
        dispatch({
          kind: 'event',
          event: { type: 'statement', status: 'failed', reason: 'The file could not be sent.' },
        });
      }
    },
    [phase, room],
  );

  /** Send a typed line to the agent, as if the customer had said it. */
  const say = useCallback(
    (text: string) => {
      if (phase === 'live' && text.trim()) void send(text.trim());
    },
    [phase, send],
  );

  // A ringing tone while the call connects, so the wait sounds like a phone call
  // rather than a page that has stopped responding. It starts from the visitor's
  // own click on Talk, which is what lets a browser play it at all.
  const ring = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    if (phase !== 'connecting') {
      ring.current?.pause();
      return;
    }
    const tone = (ring.current ??= new Audio('/ring.wav'));
    tone.loop = true;
    tone.volume = 0.35;
    tone.currentTime = 0;
    tone.play().catch(() => {
      // a browser that will not play it is no reason to hold up the call
    });
    return () => tone.pause();
  }, [phase]);

  /**
   * Switch the language mid-call, from the page's language button.
   *
   * Someone who cannot follow the language being spoken cannot ask for another one
   * out loud, so this does it for them: the agent pins the new language, switches
   * its voice, and answers in it from its next sentence.
   */
  const changeLanguage = useCallback(
    async (code: string) => {
      setLanguage(code);
      if (phase !== 'live' || !agent.isConnected) return;
      try {
        await room.localParticipant.performRpc({
          destinationIdentity: agent.identity,
          method: 'set_language',
          payload: JSON.stringify({ language: code }),
          responseTimeout: 8_000,
        });
      } catch {
        // the agent also switches when the customer simply speaks the language
      }
    },
    [agent.isConnected, agent.identity, phase, room],
  );

  const live = phase === 'live';
  const stage: Stage = !live
    ? null
    : agent.state === 'thinking'
      ? 'llm'
      : agent.state === 'speaking'
        ? 'tts'
        : agent.state === 'listening'
          ? 'stt'
          : null;

  return {
    session,
    agentState: agent.state,
    agentTrack: agent.microphoneTrack,
    call,
    phase,
    live,
    joining: live && agent.isPending,
    failed: live && agent.state === 'failed',
    stage,
    startError,
    micOn,
    micBlocked,
    seconds,
    language,
    messages: messages.length > 0 ? messages : kept,
    changeLanguage,
    start,
    end,
    toggleMic,
    say,
    shareStatement,
  };
}

export type VoiceCall = ReturnType<typeof useVoiceCall>;

export const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
